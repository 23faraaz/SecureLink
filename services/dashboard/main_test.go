package main

import (
	"net/http"
	"net/http/httptest"
	"testing"
)

// A database outage should affect readiness without restarting a healthy process.
func TestLivenessDoesNotRequireDatabase(t *testing.T) {
	response := httptest.NewRecorder()
	handleHealth(response, httptest.NewRequest(http.MethodGet, "/healthz", nil))
	if response.Code != http.StatusOK || response.Body.String() != "{\"service\":\"dashboard\",\"status\":\"ok\"}\n" {
		t.Fatalf("unexpected liveness response: %d %s", response.Code, response.Body)
	}
}
