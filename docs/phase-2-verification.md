# Phase 2 container verification

Verification ran on 2026-12-27 and 2026-12-28 with Docker Compose v5.2.0 and
Docker Desktop's Linux amd64 engine. It used a separate local project,
disposable credentials, and dedicated PostgreSQL volume
`securelink-verify-e3e4398_pgdata`.

| Application image | Docker-reported size | Runtime UID:GID |
| --- | ---: | --- |
| API | 49,190,247 bytes (49.19 MB) | 10001:10001 |
| Worker | 10,908,681 bytes (10.91 MB) | 10001:10001 |
| Dashboard | 9,843,275 bytes (9.84 MB) | 10001:10001 |

| Check | Evidence |
| --- | --- |
| Start and health | Both setup jobs exited with status 0. Compose marked the API, worker, dashboard, PostgreSQL, Redis, and LocalStack healthy. |
| Runtime controls | All three app containers dropped all capabilities and enabled `no-new-privileges`. Writes to the read-only root and migration SQL bind failed, and `/tmp` remained writable. Docker reported no host port bindings for the worker. |
| Smoke test | `scripts/smoke-test.sh` rejected an unsupported scheme and a loopback destination with HTTP 400. Resubmitting the valid destination returned the same short code. The redirect returned HTTP 307, and the dashboard recorded one click from LocalStack SQS. |
| Redis failure | The destination was cached before Redis was stopped. The initial outage check timed out. After disabling Redis client retries and bounding DNS waits in Compose, the redirect returned HTTP 307 from PostgreSQL in 2.02 seconds and the click count rose to two. |
| Application restart | Restarting all three app containers preserved the short code, destination, and two clicks. The worker wrote a fresh heartbeat to its tmpfs. |
| PostgreSQL recreation | Forcing recreation changed the PostgreSQL container ID and retained `securelink-verify-e3e4398_pgdata`. The existing URL and its two clicks remained readable. |
| Duplicate queue delivery | Two SQS messages with the same event ID were both acknowledged. The dashboard's hourly click count increased by one. |
| Worker failure and recovery | Pausing LocalStack made Docker mark the worker unhealthy using the regular Compose probe interval. Process liveness returned HTTP 200 while polling health returned HTTP 503. After resuming LocalStack, polling health and readiness returned HTTP 200. The end-to-end analytics test passed after recovery. |
| Trivy | Trivy 0.76.2 scanned exported archives of all three final running images with vulnerability and secret scanning enabled. It reported zero vulnerability findings and zero secret findings. |
| Bash helpers | ShellCheck v0.11.0 passed for all six scripts. |
| Go tests | Both Go suites and `go vet` passed on Go 1.26.12, including PostgreSQL rollback and deduplication. |
| Python tests | 44 passed across the unit and integration runs. The legacy seed-data test was skipped because the verification database was freshly initialized. Starlette emitted a test-only HTTPX deprecation warning. |
| Graceful shutdown and teardown | The API, worker, and dashboard each exited with status 0 after SIGTERM. `scripts/stop.sh` removed the verification containers and network. Docker still reported both the verification volume and the existing `securelink_pgdata` volume. |

The stack uses a Compose bridge network with loopback-only host mappings for
the API, dashboard, PostgreSQL, and Redis. The isolated verification used
random host ports. PostgreSQL TLS is disabled for the local network. AWS
requests in the smoke test use LocalStack and test credentials.
