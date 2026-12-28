package main

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"log"
	"regexp"
	"time"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/service/sqs"
	"github.com/aws/aws-sdk-go-v2/service/sqs/types"
)

var (
	shortCodePattern = regexp.MustCompile("^[A-Za-z0-9]{1,16}$")
	eventIDPattern   = regexp.MustCompile("^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
)

type clickEvent struct {
	key       string
	shortCode string
	clickedAt time.Time
}

// queueClient lets tests exercise processing and acknowledgement without a live queue.
type queueClient interface {
	ReceiveMessage(context.Context, *sqs.ReceiveMessageInput, ...func(*sqs.Options)) (*sqs.ReceiveMessageOutput, error)
	DeleteMessage(context.Context, *sqs.DeleteMessageInput, ...func(*sqs.Options)) (*sqs.DeleteMessageOutput, error)
}

// pollQueue waits for messages and backs off after a receive error.
func pollQueue(ctx context.Context, queue queueClient, queueURL string, process func(context.Context, clickEvent) error, onPoll func()) {
	for ctx.Err() == nil {
		pollCtx, cancel := context.WithTimeout(ctx, pollTimeout)
		result, err := queue.ReceiveMessage(pollCtx, &sqs.ReceiveMessageInput{
			QueueUrl: aws.String(queueURL), WaitTimeSeconds: 20,
			MaxNumberOfMessages: 5, VisibilityTimeout: 60,
		})
		cancel()
		if err != nil {
			if ctx.Err() != nil {
				return
			}
			log.Print("Queue polling failed")
			timer := time.NewTimer(time.Second)
			select {
			case <-timer.C:
			case <-ctx.Done():
				timer.Stop()
				return
			}
			continue
		}

		onPoll()
		for _, message := range result.Messages {
			if ctx.Err() != nil {
				return
			}
			handleMessage(ctx, queue, queueURL, message, process)
		}
	}
}

// parseMessage validates required fields and assigns older events a stable key.
func parseMessage(message types.Message) (clickEvent, error) {
	var body struct {
		EventID   string `json:"event_id"`
		ShortCode string `json:"short_code"`
		Timestamp string `json:"timestamp"`
	}
	if err := json.Unmarshal([]byte(aws.ToString(message.Body)), &body); err != nil {
		return clickEvent{}, errors.New("invalid event JSON")
	}
	if !shortCodePattern.MatchString(body.ShortCode) || aws.ToString(message.ReceiptHandle) == "" {
		return clickEvent{}, errors.New("invalid short code or receipt")
	}
	clickedAt, err := time.Parse(time.RFC3339, body.Timestamp)
	if err != nil {
		return clickEvent{}, errors.New("invalid timestamp")
	}
	key := "event:" + body.EventID
	if body.EventID == "" {
		// Older publishers omitted an event ID, so use SQS's message ID for redelivery.
		id := aws.ToString(message.MessageId)
		if len(id) == 0 || len(id) > 128 {
			return clickEvent{}, errors.New("invalid message identifier")
		}
		key = "sqs:" + id
	} else if !eventIDPattern.MatchString(body.EventID) {
		return clickEvent{}, errors.New("invalid event identifier")
	}
	return clickEvent{key: key, shortCode: body.ShortCode, clickedAt: clickedAt.UTC()}, nil
}

// handleMessage acknowledges a message only after its database work succeeds.
func handleMessage(ctx context.Context, queue queueClient, queueURL string, message types.Message, process func(context.Context, clickEvent) error) {
	event, err := parseMessage(message)
	if err != nil {
		log.Print("Malformed click event left for queue redrive")
		return
	}

	processCtx, cancel := context.WithTimeout(ctx, 4*time.Second)
	err = process(processCtx, event)
	cancel()
	if err != nil {
		log.Print("Click event processing failed")
		return
	}

	deleteCtx, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()
	if _, err := queue.DeleteMessage(deleteCtx, &sqs.DeleteMessageInput{
		QueueUrl: aws.String(queueURL), ReceiptHandle: message.ReceiptHandle,
	}); err != nil {
		log.Print("Processed click event acknowledgement failed")
	}
}

// processClickEvent commits the deduplication key, the detail row and the hourly count together.
func processClickEvent(ctx context.Context, db *sql.DB, event clickEvent) error {
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()

	insert, err := tx.ExecContext(ctx,
		"INSERT INTO processed_click_events (event_key) VALUES ($1) ON CONFLICT DO NOTHING", event.key,
	)
	if err != nil {
		return err
	}
	inserted, err := insert.RowsAffected()
	if err != nil {
		return err
	}
	if inserted == 0 {
		// The earlier transaction committed this event. Acknowledge without counting again.
		return tx.Commit()
	}

	_, err = tx.ExecContext(ctx,
		"INSERT INTO click_events (short_code, clicked_at) VALUES ($1, $2)",
		event.shortCode, event.clickedAt,
	)
	if err != nil {
		return err
	}
	// Round the click time down to the start of its UTC hourly bucket.
	_, err = tx.ExecContext(ctx, `
		INSERT INTO click_stats_hourly (short_code, hour, clicks)
		VALUES ($1, $2, 1)
		ON CONFLICT (short_code, hour)
		DO UPDATE SET clicks = click_stats_hourly.clicks + 1`,
		event.shortCode, event.clickedAt.Truncate(time.Hour),
	)
	if err != nil {
		return err
	}
	return tx.Commit()
}
