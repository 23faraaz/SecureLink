"""Check the analytics payload and the redirect behavior when publishing fails."""

import json

from botocore.exceptions import EndpointConnectionError
from fastapi.testclient import TestClient

from app.src import events, main


def test_publisher_uses_minimal_event(monkeypatch):
    sent = []

    class Queue:
        def send_message(self, **kwargs):
            sent.append(kwargs)

    monkeypatch.setenv("SQS_QUEUE_URL", "test-queue")
    monkeypatch.setattr(events, "_get_sqs", Queue)
    events.publish_click_event("code")
    event = json.loads(sent[0]["MessageBody"])
    assert event.keys() == {"short_code", "event_id", "timestamp"}
    assert event["short_code"] == "code"


def test_publishing_failure_keeps_redirect_available(monkeypatch, caplog):
    def fail():
        raise EndpointConnectionError(endpoint_url="https://host.example?secret=private")

    monkeypatch.setenv("SQS_QUEUE_URL", "test-queue")
    monkeypatch.setattr(events, "_get_sqs", fail)
    monkeypatch.setattr(main, "get_destination", lambda _: None)
    monkeypatch.setattr(main, "cache_destination", lambda *_: None)
    monkeypatch.setattr(main, "get_mapping", lambda _: {"url": "https://public.example/?private=secret"})
    increments = []
    monkeypatch.setattr(main, "increment_clicks", increments.append)
    response = TestClient(main.app).get(
        "/code?access_token=secret", headers={"referer": "https://ref.example/?token=secret"},
        follow_redirects=False,
    )
    assert response.status_code == 307
    assert increments == ["code"]
    assert "Click event publication failed" in caplog.text
    assert "secret" not in caplog.text
