// The dashboard serves read-only analytics from PostgreSQL.
package main

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"log"
	"net/http"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"

	_ "github.com/lib/pq"
)

var db *sql.DB

func main() {
	dbURL := os.Getenv("DATABASE_URL")
	if dbURL == "" {
		log.Fatal("DATABASE_URL is required")
	}

	var err error
	db, err = sql.Open("postgres", dbURL)
	if err != nil {
		log.Fatal("Invalid database configuration")
	}
	defer db.Close()
	db.SetMaxOpenConns(10)
	db.SetMaxIdleConns(3)

	mux := http.NewServeMux()
	mux.HandleFunc("/healthz", handleHealth)
	mux.HandleFunc("/readyz", handleReady)
	mux.HandleFunc("/summary", withQueryTimeout(handleSummary))
	mux.HandleFunc("/url/", withQueryTimeout(handleURLStats))
	mux.HandleFunc("/recent", withQueryTimeout(handleRecent))
	mux.HandleFunc("/top", withQueryTimeout(handleTop))

	port := os.Getenv("PORT")
	if port == "" {
		port = "8081"
	}
	server := &http.Server{
		Addr: ":" + port, Handler: mux,
		ReadHeaderTimeout: 3 * time.Second, WriteTimeout: 5 * time.Second,
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	shutdown := make(chan error, 1)
	go func() {
		<-ctx.Done()
		shutdownCtx, cancel := context.WithTimeout(context.Background(), 6*time.Second)
		defer cancel()
		shutdown <- server.Shutdown(shutdownCtx)
	}()
	if err := server.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
		log.Fatal("Dashboard server failed")
	}
	if err := <-shutdown; err != nil {
		log.Fatal("Dashboard shutdown timed out")
	}
}

// withQueryTimeout shares one query deadline across all database work in a request.
func withQueryTimeout(handler http.HandlerFunc) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		ctx, cancel := context.WithTimeout(r.Context(), 3*time.Second)
		defer cancel()
		handler(w, r.WithContext(ctx))
	}
}

// handleHealth reports process liveness during database outages.
func handleHealth(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, map[string]string{"status": "ok", "service": "dashboard"})
}

// handleReady uses a lightweight query to decide whether to accept traffic.
func handleReady(w http.ResponseWriter, r *http.Request) {
	ctx, cancel := context.WithTimeout(r.Context(), time.Second)
	defer cancel()
	var available int
	if err := db.QueryRowContext(ctx, "SELECT 1").Scan(&available); err != nil {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"status": "unready", "service": "dashboard"})
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"status": "ready", "service": "dashboard"})
}

// handleSummary combines lifetime URL totals with the worker's totals for today.
func handleSummary(w http.ResponseWriter, r *http.Request) {
	today := time.Now().UTC().Truncate(24 * time.Hour)
	var totalURLs, totalClicks, clicksToday int64
	err := db.QueryRowContext(r.Context(), `
		SELECT COUNT(*), COALESCE(SUM(clicks), 0),
		       (SELECT COALESCE(SUM(clicks), 0) FROM click_stats_hourly WHERE hour >= $1)
		FROM urls`, today,
	).Scan(&totalURLs, &totalClicks, &clicksToday)
	if err != nil {
		queryError(w)
		return
	}
	writeJSON(w, http.StatusOK, map[string]int64{
		"total_urls": totalURLs, "total_clicks": totalClicks, "clicks_today": clicksToday,
	})
}

// handleURLStats returns the stored destination, lifetime clicks and the last 24 hours of analytics.
func handleURLStats(w http.ResponseWriter, r *http.Request) {
	code := strings.TrimPrefix(r.URL.Path, "/url/")
	if code == "" {
		httpError(w, "provide a short code", http.StatusBadRequest)
		return
	}

	ctx := r.Context()
	var destination string
	var clicks int
	var createdAt sql.NullString
	err := db.QueryRowContext(ctx,
		"SELECT url, clicks, created_at FROM urls WHERE id = $1", code,
	).Scan(&destination, &clicks, &createdAt)
	if errors.Is(err, sql.ErrNoRows) {
		httpError(w, "not found", http.StatusNotFound)
		return
	}
	if err != nil {
		queryError(w)
		return
	}

	rows, err := db.QueryContext(ctx, `
		SELECT hour, clicks FROM click_stats_hourly
		WHERE short_code = $1 AND hour >= NOW() - INTERVAL '24 hours'
		ORDER BY hour DESC`, code,
	)
	if err != nil {
		queryError(w)
		return
	}
	defer rows.Close()

	type hourlyStat struct {
		Hour   string `json:"hour"`
		Clicks int    `json:"clicks"`
	}
	hourly := []hourlyStat{}
	for rows.Next() {
		var stat hourlyStat
		if err := rows.Scan(&stat.Hour, &stat.Clicks); err != nil {
			queryError(w)
			return
		}
		hourly = append(hourly, stat)
	}
	if rows.Err() != nil {
		queryError(w)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"short_code": code, "url": destination, "total_clicks": clicks,
		"created_at": createdAt.String, "hourly": hourly,
	})
}

// handleRecent keeps the legacy ip and user_agent keys empty and reads no personal fields.
func handleRecent(w http.ResponseWriter, r *http.Request) {
	rows, err := db.QueryContext(r.Context(),
		"SELECT short_code, clicked_at FROM click_events ORDER BY clicked_at DESC LIMIT 50",
	)
	if err != nil {
		queryError(w)
		return
	}
	defer rows.Close()

	type click struct {
		ShortCode string `json:"short_code"`
		IP        string `json:"ip"`
		UserAgent string `json:"user_agent"`
		ClickedAt string `json:"clicked_at"`
	}
	var clicks []click
	for rows.Next() {
		var event click
		if err := rows.Scan(&event.ShortCode, &event.ClickedAt); err != nil {
			queryError(w)
			return
		}
		clicks = append(clicks, event)
	}
	if rows.Err() != nil {
		queryError(w)
		return
	}
	writeJSON(w, http.StatusOK, clicks)
}

// handleTop ranks URLs by the click count maintained by the API.
func handleTop(w http.ResponseWriter, r *http.Request) {
	rows, err := db.QueryContext(r.Context(), "SELECT id, url, clicks FROM urls ORDER BY clicks DESC LIMIT 10")
	if err != nil {
		queryError(w)
		return
	}
	defer rows.Close()

	type topURL struct {
		ShortCode string `json:"short_code"`
		URL       string `json:"url"`
		Clicks    int    `json:"clicks"`
	}
	var top []topURL
	for rows.Next() {
		var mapping topURL
		if err := rows.Scan(&mapping.ShortCode, &mapping.URL, &mapping.Clicks); err != nil {
			queryError(w)
			return
		}
		top = append(top, mapping)
	}
	if rows.Err() != nil {
		queryError(w)
		return
	}
	writeJSON(w, http.StatusOK, top)
}

// queryError keeps driver diagnostics out of client responses.
func queryError(w http.ResponseWriter) {
	httpError(w, "query failed", http.StatusServiceUnavailable)
}

func httpError(w http.ResponseWriter, msg string, code int) {
	writeJSON(w, code, map[string]string{"error": msg})
}

func writeJSON(w http.ResponseWriter, code int, body any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(body)
}
