"""Verify that redirect caching can fail independently of authoritative statistics."""

from unittest.mock import Mock

import pytest
from redis.exceptions import ConnectionError

from app.src import cache, main
from fastapi.testclient import TestClient


@pytest.fixture
def redirect_dependencies(monkeypatch):
    lookup = Mock(return_value={"url": "https://example.com/new", "clicks": 99})
    increment = Mock()
    monkeypatch.setattr(main, "get_mapping", lookup)
    monkeypatch.setattr(main, "increment_clicks", increment)
    monkeypatch.setattr(main, "publish_click_event", Mock())
    return lookup, increment


def test_redirect_cache_hit_and_stats_source(monkeypatch, redirect_dependencies):
    lookup, increment = redirect_dependencies
    redis = Mock()
    redis.get.return_value = "https://example.com/cached"
    monkeypatch.setattr(cache, "cache_client", lambda: redis)
    client = TestClient(main.app)
    response = client.get("/code", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == redis.get.return_value
    lookup.assert_not_called()
    increment.assert_called_once_with("code")
    assert client.get("/stats/code").json()["clicks"] == 99


@pytest.mark.parametrize("error", [None, ConnectionError()])
def test_redis_miss_and_failure_fall_back(monkeypatch, redirect_dependencies, error):
    lookup, increment = redirect_dependencies
    redis = Mock()
    redis.get.return_value = None
    redis.get.side_effect = error
    redis.set.side_effect = error
    monkeypatch.setattr(cache, "cache_client", lambda: redis)
    monkeypatch.setenv("REDIS_TTL_SECONDS", "42")
    response = TestClient(main.app).get("/code", follow_redirects=False)
    assert response.headers["location"] == "https://example.com/new"
    lookup.assert_called_once_with("code")
    increment.assert_called_once_with("code")
    redis.set.assert_called_once_with("securelink:destination:code", "https://example.com/new", ex=42)
