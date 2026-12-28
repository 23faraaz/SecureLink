"""HTTP entry points for URL creation, redirects, statistics and health probes."""

import asyncio
from contextlib import asynccontextmanager
import logging
import os
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from .cache import cache_destination, close_cache, get_destination
from .db import (
    AllocationError,
    StorageUnavailable,
    close_backend,
    create_mapping,
    get_backend_type,
    get_mapping,
    increment_clicks,
    probe_backend,
)
from .events import publish_click_event
from .url_validation import ShortenRequest, validate_destination

logger = logging.getLogger(__name__)
# Uvicorn's access lines can include arbitrary query parameters.
logging.getLogger("uvicorn.access").disabled = True


@asynccontextmanager
async def lifespan(_app):
    """Release shared clients once FastAPI finishes serving requests."""
    try:
        yield
    finally:
        await run_in_threadpool(close_backend)
        await run_in_threadpool(close_cache)


app = FastAPI(lifespan=lifespan)


@app.exception_handler(StorageUnavailable)
async def storage_unavailable(_request, _error):
    """Keep connection details out of the HTTP error response."""
    logger.warning("Database operation unavailable")
    return JSONResponse(status_code=503, content={"detail": "storage unavailable"})


@app.get("/healthz")
def health():
    """Report process liveness even during a storage outage."""
    return {"status": "ok", "ts": int(time.time()), "db": get_backend_type()}


@app.get("/readyz")
async def readiness():
    """Allow traffic when the configured storage backend responds."""
    try:
        await asyncio.wait_for(asyncio.to_thread(probe_backend), timeout=3)
    except (StorageUnavailable, asyncio.TimeoutError):
        return JSONResponse(status_code=503, content={"status": "unready"})
    return {"status": "ready"}


@app.post("/shorten")
async def shorten(req: Request):
    """Validate the destination before creating or reusing its short code."""
    try:
        body = await req.json()
        if isinstance(body, dict) and body.get("url") in (None, ""):
            raise HTTPException(400, "url required")
        url = ShortenRequest.model_validate(body).url
        await validate_destination(url)
    except (ValidationError, ValueError):
        raise HTTPException(400, "invalid destination URL") from None

    try:
        # Storage uses synchronous clients. Run the write off the event loop.
        short = await run_in_threadpool(create_mapping, url)
    except AllocationError:
        raise HTTPException(503, "unable to allocate short code") from None

    base_url = os.getenv("BASE_URL", "")
    return {"short": short, "url": url, "short_url": f"{base_url}/{short}" if base_url else short}


@app.get("/stats/{short_id}")
def stats(short_id: str):
    """Read the current click count directly from the authoritative store."""
    item = get_mapping(short_id)
    if not item:
        raise HTTPException(404, "not found")
    return {"short": short_id, "url": item["url"], "clicks": item.get("clicks", 0)}


@app.get("/{short_id}")
def resolve(short_id: str):
    """Look up a destination, count the click, and redirect the browser."""
    destination = get_destination(short_id)
    if destination is None:
        item = get_mapping(short_id)
        if not item:
            raise HTTPException(404, "not found")
        destination = item["url"]
        cache_destination(short_id, destination)

    increment_clicks(short_id)
    # Queue publication is best-effort. The worker updates hourly analytics separately.
    publish_click_event(short_id)
    return RedirectResponse(destination)
