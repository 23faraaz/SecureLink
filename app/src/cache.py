"""Optional cache of redirect destinations, never click counts."""
from contextlib import suppress
from functools import lru_cache
import os
from urllib.parse import urlsplit

from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

CACHE_ERRORS = (RedisError, ValueError)


@lru_cache(maxsize=1)
def cache_client():
    """Create the optional Redis client with short deadlines and TLS verification."""
    url = os.getenv("REDIS_URL")
    if not url:
        return None
    parts = urlsplit(url)
    if parts.scheme not in {"redis", "rediss"} or parts.query or parts.fragment:
        raise ValueError("invalid Redis URL")
    tls = {"ssl_cert_reqs": "required", "ssl_check_hostname": True} if parts.scheme == "rediss" else {}
    return Redis.from_url(
        url, decode_responses=True, socket_connect_timeout=0.25, socket_timeout=0.25,
        max_connections=16, retry=Retry(NoBackoff(), 0), **tls,
    )


def get_destination(short_id):
    """Treat an unavailable optional cache as a cache miss."""
    with suppress(*CACHE_ERRORS):
        client = cache_client()
        if client is not None:
            return client.get(f"securelink:destination:{short_id}")
    return None


def cache_destination(short_id, url):
    """Store only the destination, with an expiration from the environment."""
    with suppress(*CACHE_ERRORS):
        client = cache_client()
        ttl = int(os.getenv("REDIS_TTL_SECONDS", "300"))
        if client is not None and ttl > 0:
            client.set(f"securelink:destination:{short_id}", url, ex=ttl)


def close_cache():
    """Close a client created earlier during this application lifecycle."""
    if cache_client.cache_info().currsize:
        with suppress(*CACHE_ERRORS):
            client = cache_client()
            if client is not None:
                client.close()
    cache_client.cache_clear()
