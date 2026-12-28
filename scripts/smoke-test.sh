#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

# Use the API image's standard library to check services on the Compose network.
docker compose "$@" exec -T api python - <<'PY'
import json
from http.client import HTTPConnection
from time import monotonic, sleep
from uuid import uuid4


def request(service, port, path, payload=None):
    connection = HTTPConnection(service, port, timeout=5)
    try:
        method = "POST" if payload is not None else "GET"
        connection.request(method, path, payload, {"Content-Type": "application/json"})
        response = connection.getresponse()
        return response.status, response.getheader("Location"), response.read()
    finally:
        connection.close()


def shorten(url):
    return request("api", 8080, "/shorten", json.dumps({"url": url}))


for destination in ("ftp://example.com", "http://127.0.0.1"):
    status, _, _ = shorten(destination)
    if status != 400:
        raise SystemExit(f"Expected HTTP 400 for invalid destination, received {status}")

destination = f"http://8.8.8.8/securelink-smoke-{uuid4()}"
status, _, body = shorten(destination)
if status != 200:
    raise SystemExit(f"Shorten failed with HTTP {status}")
code = json.loads(body)["short"]
status, _, body = shorten(destination)
if status != 200 or json.loads(body)["short"] != code:
    raise SystemExit("Repeated URL did not return the same short code")

status, location, _ = request("api", 8080, f"/{code}")
if status != 307 or location != destination:
    raise SystemExit("Redirect did not return HTTP 307 with the expected destination")

status, _, body = request("api", 8080, f"/stats/{code}")
if status != 200 or json.loads(body)["clicks"] != 1:
    raise SystemExit("API did not record exactly one click")

deadline = monotonic() + 30
while monotonic() < deadline:
    status, _, body = request("dashboard", 8081, f"/url/{code}")
    if status == 200:
        stats = json.loads(body)
        if sum(bucket["clicks"] for bucket in stats["hourly"]) == 1:
            print(f"Smoke passed: invalid URLs, duplicate URL, HTTP 307, and one dashboard click. short={code}")
            break
    sleep(0.5)
else:
    raise SystemExit("Dashboard did not report the worker's click within 30 seconds")
PY
