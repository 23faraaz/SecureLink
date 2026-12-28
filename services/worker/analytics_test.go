package main

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/service/sqs"
	"github.com/aws/aws-sdk-go-v2/service/sqs/types"
)

// fakeQueue records acknowledgements without connecting to an SQS endpoint.
type fakeQueue struct {
	deleted string
}

func (*fakeQueue) ReceiveMessage(context.Context, *sqs.ReceiveMessageInput, ...func(*sqs.Options)) (*sqs.ReceiveMessageOutput, error) {
	return nil, errors.New("unexpected receive")
}

func (q *fakeQueue) DeleteMessage(_ context.Context, input *sqs.DeleteMessageInput, _ ...func(*sqs.Options)) (*sqs.DeleteMessageOutput, error) {
	q.deleted = aws.ToString(input.ReceiptHandle)
	return &sqs.DeleteMessageOutput{}, nil
}

func TestAcknowledgementFollowsSuccessfulProcessing(t *testing.T) {
	valid := `{"event_id":"4f60d6ca-48a5-4a5d-9275-dd80622fa859","short_code":"Ab1","timestamp":"2026-12-26T10:00:00Z"}`
	for _, test := range []struct {
		name, payload string
		failProcess   bool
		wantProcessed bool
		wantDeleted   bool
	}{
		{"committed", valid, false, true, true},
		{"failed transaction", valid, true, true, false},
		{"malformed", `{"secret":"do not log"}`, false, false, false},
	} {
		t.Run(test.name, func(t *testing.T) {
			queue := &fakeQueue{}
			processed := false
			handleMessage(context.Background(), queue, "test-queue",
				types.Message{Body: aws.String(test.payload), ReceiptHandle: aws.String("receipt")},
				func(_ context.Context, event clickEvent) error {
					if queue.deleted != "" {
						t.Fatal("acknowledged before commit")
					}
					processed = true
					if event.shortCode != "Ab1" {
						t.Fatalf("unexpected short code: %q", event.shortCode)
					}
					if test.failProcess {
						return errors.New("database unavailable")
					}
					return nil
				},
			)
			if processed != test.wantProcessed || (queue.deleted == "receipt") != test.wantDeleted {
				t.Fatalf("processed=%t deleted=%q", processed, queue.deleted)
			}
		})
	}
}

func TestLegacyMessageUsesSQSIdentifier(t *testing.T) {
	event, err := parseMessage(types.Message{
		Body:      aws.String(`{"short_code":"abcd0123","timestamp":"2026-12-26T10:00:00Z","ip":"192.0.2.1"}`),
		MessageId: aws.String("legacy-id"), ReceiptHandle: aws.String("receipt"),
	})
	if err != nil || event.key != "sqs:legacy-id" {
		t.Fatalf("unexpected event: %+v, %v", event, err)
	}
}

type blockingQueue struct {
	fakeQueue
	started chan struct{}
}

func (q *blockingQueue) ReceiveMessage(ctx context.Context, _ *sqs.ReceiveMessageInput, _ ...func(*sqs.Options)) (*sqs.ReceiveMessageOutput, error) {
	close(q.started)
	<-ctx.Done()
	return nil, ctx.Err()
}

func TestPollingStopsWhenCancelled(t *testing.T) {
	queue := &blockingQueue{started: make(chan struct{})}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	done := make(chan struct{})
	go func() {
		pollQueue(ctx, queue, "test-queue", nil, func() {})
		close(done)
	}()
	select {
	case <-queue.started:
	case <-time.After(time.Second):
		t.Fatal("worker did not begin polling")
	}
	cancel()
	select {
	case <-done:
	case <-time.After(time.Second):
		t.Fatal("worker did not stop after cancellation")
	}
}

// Use real PostgreSQL to prove that a failed write rolls back the deduplication key.
func TestPostgresDeduplicationAndRollback(t *testing.T) {
	workerURL := os.Getenv("SECURELINK_TEST_WORKER_DATABASE_URL")
	checkURL := os.Getenv("SECURELINK_TEST_MIGRATION_DATABASE_URL")
	if workerURL == "" || checkURL == "" {
		t.Skip("disposable worker and migration DSNs are required")
	}
	worker, err := sql.Open("postgres", workerURL)
	if err != nil {
		t.Fatal(err)
	}
	defer worker.Close()
	check, err := sql.Open("postgres", checkURL)
	if err != nil {
		t.Fatal(err)
	}
	defer check.Close()

	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	now := time.Now().UTC()
	event := clickEvent{
		key: "test:" + now.Format(time.RFC3339Nano), shortCode: fmt.Sprintf("%016x", now.UnixNano()),
		clickedAt: now,
	}
	failed := event
	failed.shortCode = strings.Repeat("x", 17)
	if err := processClickEvent(ctx, worker, failed); err == nil {
		t.Fatal("invalid event unexpectedly committed")
	}
	for attempt := 0; attempt < 2; attempt++ {
		if err := processClickEvent(ctx, worker, event); err != nil {
			t.Fatal(err)
		}
	}
	var count int
	err = check.QueryRowContext(ctx,
		"SELECT count(*) FROM click_events WHERE short_code = $1", event.shortCode,
	).Scan(&count)
	if err != nil || count != 1 {
		t.Fatalf("raw event count=%d, err=%v", count, err)
	}
	err = check.QueryRowContext(ctx,
		"SELECT clicks FROM click_stats_hourly WHERE short_code = $1 AND hour = $2",
		event.shortCode, now.Truncate(time.Hour),
	).Scan(&count)
	if err != nil || count != 1 {
		t.Fatalf("hourly count=%d, err=%v", count, err)
	}
	if err := worker.QueryRowContext(ctx, "SELECT ip_address FROM click_events LIMIT 1").Scan(new(sql.NullString)); err == nil {
		t.Fatal("worker can read historical IP data")
	}
}
