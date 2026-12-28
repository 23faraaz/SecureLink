// The worker consumes click events from SQS and writes analytics to PostgreSQL.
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
	"sync/atomic"
	"syscall"
	"time"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/aws/retry"
	"github.com/aws/aws-sdk-go-v2/config"
	"github.com/aws/aws-sdk-go-v2/service/sqs"
	_ "github.com/lib/pq"
)

const (
	pollTimeout = 25 * time.Second
	maxPollAge  = 90 * time.Second
)

func main() {
	// A stop signal cancels long polling and any in-flight database work.
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	if err := run(ctx); err != nil {
		log.Fatal(err)
	}
}

func run(ctx context.Context) error {
	dbURL, queueURL := os.Getenv("DATABASE_URL"), os.Getenv("SQS_QUEUE_URL")
	if dbURL == "" || queueURL == "" {
		return errors.New("DATABASE_URL and SQS_QUEUE_URL are required")
	}

	db, err := sql.Open("postgres", dbURL)
	if err != nil {
		return errors.New("invalid database configuration")
	}
	defer db.Close()
	db.SetMaxOpenConns(10)
	db.SetMaxIdleConns(3)
	db.SetConnMaxLifetime(5 * time.Minute)

	configCtx, cancel := context.WithTimeout(ctx, 5*time.Second)
	cfg, err := config.LoadDefaultConfig(configCtx, config.WithRetryer(func() aws.Retryer {
		return retry.NewStandard(func(options *retry.StandardOptions) {
			options.MaxAttempts = 2
			options.MaxBackoff = time.Second
		})
	}))
	cancel()
	if err != nil {
		return errors.New("unable to load queue configuration")
	}
	client := sqs.NewFromConfig(cfg, func(options *sqs.Options) {
		if endpoint := os.Getenv("SQS_ENDPOINT_URL"); endpoint != "" {
			options.BaseEndpoint = aws.String(endpoint)
		}
	})

	// A recent successful poll indicates that the queue is reachable, even when empty.
	var lastPoll atomic.Int64
	isPolling := func() bool {
		lastSuccess := lastPoll.Load()
		return lastSuccess != 0 && time.Since(time.Unix(0, lastSuccess)) <= maxPollAge
	}
	heartbeatPath := os.Getenv("WORKER_HEARTBEAT_PATH")
	mux := http.NewServeMux()
	mux.HandleFunc("/healthz", func(w http.ResponseWriter, _ *http.Request) {
		writeHealth(w, http.StatusOK, "ok")
	})
	// The container probe detects stalled polling without querying PostgreSQL.
	mux.HandleFunc("/pollz", func(w http.ResponseWriter, _ *http.Request) {
		if !isPolling() {
			writeHealth(w, http.StatusServiceUnavailable, "unhealthy")
			return
		}
		writeHealth(w, http.StatusOK, "ok")
	})
	mux.HandleFunc("/readyz", func(w http.ResponseWriter, r *http.Request) {
		if !isPolling() {
			writeHealth(w, http.StatusServiceUnavailable, "unready")
			return
		}
		probeCtx, cancel := context.WithTimeout(r.Context(), time.Second)
		defer cancel()
		var available int
		if err := db.QueryRowContext(probeCtx, "SELECT 1").Scan(&available); err != nil {
			writeHealth(w, http.StatusServiceUnavailable, "unready")
			return
		}
		writeHealth(w, http.StatusOK, "ready")
	})

	port := os.Getenv("HEALTH_PORT")
	if port == "" {
		port = "8090"
	}
	server := &http.Server{
		Addr: ":" + port, Handler: mux,
		ReadHeaderTimeout: 3 * time.Second, WriteTimeout: 5 * time.Second,
	}
	ctx, stopPolling := context.WithCancel(ctx)
	defer stopPolling()
	// Run the health listener alongside polling and stop both if the listener fails.
	serverError := make(chan error, 1)
	go func() {
		err := server.ListenAndServe()
		serverError <- err
		stopPolling()
	}()

	pollQueue(ctx, client, queueURL, func(ctx context.Context, event clickEvent) error {
		return processClickEvent(ctx, db, event)
	}, func() {
		now := time.Now()
		lastPoll.Store(now.UnixNano())
		// The optional file mirrors poll activity for local diagnostics.
		if heartbeatPath != "" {
			if err := os.WriteFile(heartbeatPath, []byte(now.UTC().Format(time.RFC3339Nano)+"\n"), 0600); err != nil {
				log.Print("Worker heartbeat file unavailable")
			}
		}
	})

	// Use a fresh context to give HTTP requests time to finish after polling stops.
	shutdownCtx, stopServer := context.WithTimeout(context.Background(), 3*time.Second)
	defer stopServer()
	if err := server.Shutdown(shutdownCtx); err != nil {
		return errors.New("worker health server shutdown timed out")
	}
	if err := <-serverError; err != nil && !errors.Is(err, http.ErrServerClosed) {
		return errors.New("worker health server failed")
	}
	return nil
}

func writeHealth(w http.ResponseWriter, statusCode int, status string) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(statusCode)
	_ = json.NewEncoder(w).Encode(map[string]string{"status": status, "service": "worker"})
}
