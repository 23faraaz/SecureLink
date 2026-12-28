"""Storage backends selected by DATABASE_URL (preferred) or TABLE_NAME."""

import hashlib
import logging
import os
from threading import Lock, local

from botocore.exceptions import BotoCoreError, ClientError
from psycopg import Error as PostgresError
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

from .short_codes import encode_base62

_backend = None
_backend_lock = Lock()
MAX_ALLOCATION_ATTEMPTS = 8
RESERVED_CODES = {"healthz", "readyz", "docs", "redoc"}
# Pool diagnostics can contain connection details. The API logs sanitized failures.
logging.getLogger("psycopg.pool").disabled = True


class AllocationError(RuntimeError):
    pass


class StorageUnavailable(RuntimeError):
    pass


def get_backend_type():
    """Read backend selection without opening a connection."""
    if os.getenv("DATABASE_URL"):
        return "postgres"
    if os.getenv("TABLE_NAME"):
        return "dynamodb"
    return "unconfigured"


def _get_backend():
    """Initialize the selected backend once, even on concurrent first requests."""
    global _backend
    with _backend_lock:
        if _backend is None:
            backend_type = get_backend_type()
            if backend_type == "postgres":
                _backend = _init_postgres()
            elif backend_type == "dynamodb":
                _backend = _init_dynamodb()
            else:
                raise StorageUnavailable
        return _backend


def close_backend():
    """Detach the backend before closing resources that need explicit cleanup."""
    global _backend
    with _backend_lock:
        backend, _backend = _backend, None
    if backend and "close" in backend:
        backend["close"]()


def _init_dynamodb():
    import boto3
    from botocore.config import Config

    thread = local()

    def table():
        # Boto3 resources are kept per thread because they hold mutable state.
        if not hasattr(thread, "table"):
            thread.table = boto3.session.Session().resource(
                "dynamodb",
                config=Config(connect_timeout=1, read_timeout=1, retries={"total_max_attempts": 1}),
            ).Table(os.environ["TABLE_NAME"])
        return thread.table

    def get(short_id):
        return table().get_item(Key={"id": short_id}, ConsistentRead=True).get("Item")

    def create(url):
        for attempt in range(MAX_ALLOCATION_ATTEMPTS):
            # The first candidate uses the starter project's existing code format.
            key = url if attempt == 0 else f"{attempt}:{url}"
            short_id = hashlib.sha256(key.encode()).hexdigest()[:8]
            try:
                table().put_item(
                    Item={"id": short_id, "url": url, "clicks": 0},
                    ConditionExpression="attribute_not_exists(id)",
                )
                return short_id
            except ClientError as exc:
                if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
                    raise
                item = get(short_id)
                # An identical destination can reuse this code and keep its clicks.
                if item and item["url"] == url:
                    return short_id
        raise AllocationError

    def incr(short_id):
        table().update_item(
            Key={"id": short_id},
            UpdateExpression="SET clicks = if_not_exists(clicks, :zero) + :one",
            ConditionExpression="attribute_exists(id)",
            ExpressionAttributeValues={":one": 1, ":zero": 0},
        )

    return {"create": create, "get": get, "incr": incr, "probe": lambda: get("readyz")}


def _init_postgres():
    """Build a pool that can accept traffic as soon as connections recover."""
    timeout = float(os.getenv("DB_POOL_TIMEOUT_SECONDS", "2"))
    statement_timeout = int(os.getenv("DB_STATEMENT_TIMEOUT_MS", "2000"))
    connect_timeout = int(os.getenv("DB_CONNECT_TIMEOUT_SECONDS", "2"))
    if not (0 < timeout <= 60 and 0 < statement_timeout <= 60000 and 2 <= connect_timeout <= 60):
        raise ValueError("invalid database timeout")

    def configure(conn):
        conn.execute("SELECT set_config('statement_timeout', %s, false)", (str(statement_timeout),))

    pool = ConnectionPool(
        os.environ["DATABASE_URL"],
        kwargs={
            "autocommit": True,
            "connect_timeout": connect_timeout,
            "keepalives_idle": 5,
            "keepalives_interval": 2,
            "keepalives_count": 2,
        },
        min_size=int(os.getenv("DB_POOL_MIN_SIZE", "1")),
        max_size=int(os.getenv("DB_POOL_MAX_SIZE", "10")),
        timeout=timeout,
        max_waiting=32,
        configure=configure,
        check=ConnectionPool.check_connection,
        open=False,
    )
    pool.open()

    def create(url):
        # The digest makes the unique index small. Confirm the full URL on a match.
        digest = hashlib.sha256(url.encode()).digest()
        with pool.connection() as conn, conn.cursor() as cur:
            for _ in range(MAX_ALLOCATION_ATTEMPTS):
                cur.execute("SELECT id, url FROM urls WHERE url_key = %s", (digest,))
                existing = cur.fetchone()
                if existing:
                    if existing[1] != url:
                        raise AllocationError
                    return existing[0]

                # PostgreSQL allocates the ID atomically across processes.
                cur.execute("SELECT nextval('url_code_id_seq')")
                short_id = encode_base62(cur.fetchone()[0])
                if short_id in RESERVED_CODES:
                    continue
                # A competing writer can win on either the URL key or the short code.
                cur.execute(
                    """INSERT INTO urls (id, url, url_key) VALUES (%s, %s, %s)
                       ON CONFLICT DO NOTHING RETURNING id""",
                    (short_id, url, digest),
                )
                if cur.fetchone():
                    return short_id
            # A competing insert can win on the final attempt.
            cur.execute("SELECT id, url FROM urls WHERE url_key = %s", (digest,))
            existing = cur.fetchone()
            if existing and existing[1] == url:
                return existing[0]
        raise AllocationError

    def get(short_id):
        with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT id, url, clicks FROM urls WHERE id = %s", (short_id,))
            return cur.fetchone()

    def incr(short_id):
        with pool.connection() as conn:
            conn.execute("UPDATE urls SET clicks = clicks + 1 WHERE id = %s", (short_id,))

    def probe():
        # The shorter checkout and statement limits are specific to readiness probes.
        with pool.connection(timeout=min(timeout, 1)) as conn, conn.transaction():
            conn.execute("SET LOCAL statement_timeout = '1s'")
            conn.execute("SELECT 1")

    return {"create": create, "get": get, "incr": incr, "probe": probe, "close": pool.close}


def _call(operation, *args):
    """Translate driver errors into a storage error safe to return to the API."""
    try:
        return _get_backend()[operation](*args)
    except (PostgresError, PoolTimeout, BotoCoreError, ClientError, ValueError):
        raise StorageUnavailable from None


def create_mapping(url: str):
    """Return the existing code or create a mapping in the selected backend."""
    return _call("create", url)


def get_mapping(short_id: str):
    """Return the mapping and authoritative click count, if the code exists."""
    return _call("get", short_id)


def increment_clicks(short_id: str):
    """Increment the database counter without a read-modify-write round trip."""
    return _call("incr", short_id)


def probe_backend():
    """Check that the selected backend can answer a small request."""
    _call("probe")
