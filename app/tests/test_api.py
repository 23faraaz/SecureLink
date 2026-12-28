"""Exercise request validation, destination policy and probe responses."""

from fastapi.testclient import TestClient
import pytest

from app.src import main, url_validation


client = TestClient(main.app)


@pytest.fixture
def writes(monkeypatch):
    writes = []

    def create(url):
        writes.append(url)
        return "test-code"

    monkeypatch.setattr(main, "create_mapping", create)
    return writes


@pytest.mark.parametrize("url", [
    "ftp://example.com", "https:///missing", "https://user:secret@example.com",
    "https://example.com:bad", "http://127.0.0.1", "http://[::1]",
    "http://[::ffff:192.168.1.2]", "http://169.254.1.1", "http://224.1.1.1",
    "http://[64:ff9b::a00:1]", "http://192.0.0.8", "https://invalid_host.example/",
    "https://example.com/%ZZ",
    "http://100.64.0.1", "http://example.com/" + "a" * 2048,
    "https://example.com/contains a space", 12,
])
def test_invalid_destination_returns_400(url, writes):
    response = client.post("/shorten", json={"url": url})
    assert response.status_code == 400
    assert response.json() == {"detail": "invalid destination URL"}
    assert writes == []


def test_malformed_json_returns_400(writes):
    assert client.post("/shorten", content="{").status_code == 400
    assert writes == []


@pytest.mark.parametrize("url", ["http://8.8.8.8/", "https://[2606:4700:4700::1111]/"])
def test_public_ip_is_stored_verbatim(url, writes):
    response = client.post("/shorten", json={"url": url})
    assert response.status_code == 200
    assert response.json()["url"] == url
    assert writes == [url]


@pytest.mark.parametrize("answers", [["8.8.8.8", "::1"], [], TimeoutError()])
def test_dns_failures_and_mixed_answers_are_rejected(monkeypatch, writes, answers):
    async def resolve(_):
        if isinstance(answers, Exception):
            raise answers
        return answers
    monkeypatch.setattr(url_validation, "resolve_addresses", resolve)
    assert client.post("/shorten", json={"url": "https://example.com"}).status_code == 400
    assert writes == []


def test_public_dns_answers_are_accepted(monkeypatch, writes):
    async def resolve(host):
        assert host == "example.com"
        return ["8.8.8.8", "2606:4700:4700::1111"]
    monkeypatch.setattr(url_validation, "resolve_addresses", resolve)
    assert client.post("/shorten", json={"url": "https://example.com"}).status_code == 200
    assert writes == ["https://example.com"]


def test_liveness_survives_database_failure(monkeypatch):
    def fail():
        raise main.StorageUnavailable("internal database details")

    monkeypatch.setattr(main, "probe_backend", fail)
    assert client.get("/healthz").status_code == 200
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json() == {"status": "unready"}

    monkeypatch.setattr(main, "probe_backend", lambda: None)
    assert client.get("/readyz").json() == {"status": "ready"}


def test_storage_failure_returns_sanitized_error(monkeypatch):
    def fail(_short_id):
        raise main.StorageUnavailable("internal database details")

    monkeypatch.setattr(main, "get_mapping", fail)
    response = client.get("/stats/code")
    assert response.status_code == 503
    assert response.json() == {"detail": "storage unavailable"}
