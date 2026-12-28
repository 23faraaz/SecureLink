"""Opt-in checks against disposable service instances and test credentials."""

from concurrent.futures import ThreadPoolExecutor
import os
from time import monotonic, sleep
from uuid import uuid4

import httpx
import psycopg
import pytest
from redis import Redis

from app.src import db


@pytest.fixture
def database(monkeypatch):
    dsn = os.getenv("SECURELINK_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("SECURELINK_TEST_DATABASE_URL is unset")
    monkeypatch.setenv("DATABASE_URL", dsn)
    db.close_backend()
    yield dsn
    db.close_backend()


def test_concurrent_creation_and_permissions(database):
    url = f"https://example.com/{uuid4()}"
    with ThreadPoolExecutor(max_workers=8) as workers:
        codes = list(workers.map(db.create_mapping, [url] * 24))
    assert len(set(codes)) == 1
    db.increment_clicks(codes[0])
    assert db.create_mapping(url) == codes[0]
    assert db.get_mapping(codes[0])["clicks"] == 1
    with psycopg.connect(database, autocommit=True) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("CREATE TABLE forbidden_table (id integer)")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE urls SET url = 'https://example.org' WHERE id = %s", (codes[0],))


def test_legacy_mappings_keep_counts(database):
    if os.getenv("SECURELINK_TEST_LEGACY_FIXTURE") != "1":
        pytest.skip("legacy fixture was not provisioned")
    assert db.get_mapping("aabbcc00")["clicks"] == 4
    assert db.get_mapping("aabbcc01")["clicks"] == 9
    assert db.create_mapping("https://legacy.example/") == "aabbcc00"
    assert db.create_mapping(f"https://example.com/{uuid4()}") != "1"
    assert db.get_mapping("1")["url"] == "https://collision.example/"


def test_dashboard_cannot_read_sensitive_fields_or_write():
    dsn = os.getenv("SECURELINK_TEST_DASHBOARD_DATABASE_URL")
    if not dsn:
        pytest.skip("SECURELINK_TEST_DASHBOARD_DATABASE_URL is unset")
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("SELECT short_code, clicked_at FROM click_events LIMIT 1")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT ip_address FROM click_events")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("DELETE FROM click_events WHERE false")


def test_pool_recovers_after_connections_are_terminated(database):
    admin = os.getenv("SECURELINK_TEST_MIGRATION_DATABASE_URL")
    if not admin:
        pytest.skip("admin DSN for a dedicated disposable database is unset")
    url = f"https://example.com/{uuid4()}"
    short = db.create_mapping(url)
    with psycopg.connect(database) as conn:
        runtime_user = conn.info.user
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = current_database() AND usename = %s", (runtime_user,)
        )
    assert db.get_mapping(short)["url"] == url


def test_cache_key_expires(monkeypatch):
    redis_url = os.getenv("SECURELINK_TEST_REDIS_URL")
    if not redis_url:
        pytest.skip("SECURELINK_TEST_REDIS_URL is unset")
    from app.src import cache

    monkeypatch.setenv("REDIS_URL", redis_url)
    monkeypatch.setenv("REDIS_TTL_SECONDS", "1")
    key = uuid4().hex
    cache.close_cache()
    try:
        cache.cache_destination(key, "https://example.com")
        assert cache.get_destination(key) == "https://example.com"
        with Redis.from_url(redis_url) as redis:
            assert 0 <= redis.ttl(f"securelink:destination:{key}") <= 1
        deadline = monotonic() + 3
        while cache.get_destination(key) and monotonic() < deadline:
            sleep(0.05)
        assert cache.get_destination(key) is None
    finally:
        cache.close_cache()


def test_shorten_redirect_and_analytics():
    api, dashboard = os.getenv("SECURELINK_TEST_API_URL"), os.getenv("SECURELINK_TEST_DASHBOARD_URL")
    if not api or not dashboard:
        pytest.skip("integration service URLs are unset")
    destination = f"http://8.8.8.8/{uuid4()}"
    with httpx.Client(timeout=5) as client:
        response = client.post(f"{api}/shorten", json={"url": destination})
        response.raise_for_status()
        short = response.json()["short"]
        response = client.get(f"{api}/{short}", headers={"User-Agent": "private-agent"})
        assert response.status_code == 307
        assert response.headers["location"] == destination
        assert client.get(f"{api}/stats/{short}").json()["clicks"] == 1

        deadline = monotonic() + 20
        while monotonic() < deadline:
            response = client.get(f"{dashboard}/url/{short}")
            response.raise_for_status()
            if response.json()["hourly"]:
                break
            sleep(0.2)
        assert sum(bucket["clicks"] for bucket in response.json()["hourly"]) == 1
        recent = client.get(f"{dashboard}/recent")
        recent.raise_for_status()
        event = next(event for event in recent.json() if event["short_code"] == short)
        assert event["ip"] == event["user_agent"] == ""
        summary = client.get(f"{dashboard}/summary")
        summary.raise_for_status()
        assert summary.json()["total_clicks"] >= 1
        top = client.get(f"{dashboard}/top")
        top.raise_for_status()
        assert isinstance(top.json(), list)
