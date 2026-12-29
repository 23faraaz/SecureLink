<div align="center">
    <img src="./images/coderco.jpg" alt="CoderCo" width="300"/>
</div>

# URL Shortener - CoderCo ECS Project v2

A URL shortener with click analytics on AWS. Three services, one cluster. The application code is provided. You build everything else.

## Services

| Service | Language | Port | Description |
|---------|----------|------|-------------|
| **api** | Python | 8080 | Shortens URLs, handles redirects, tracks clicks, publishes events to SQS |
| **worker** | Go | - | Polls SQS for click events, writes analytics to PostgreSQL |
| **dashboard** | Go | 8081 | Analytics API - top URLs, click stats, hourly breakdowns, recent events |

Read the code. Environment variables and endpoints are in the source files.

## Application hardening

### APP-01 through APP-04

- New destinations must be absolute HTTP or HTTPS URLs of at most 2,048
  characters. The API validates public IPv4 and IPv6 addresses and rejects
  DNS failures, timeouts and mixed public and non-public answers. This check
  is a snapshot from the API's resolver when the link is created. Clients
  can resolve the hostname differently or after the records change. A
  redirect tells the browser where to go. The API does no outbound HTTP fetch
  and keeps serving existing mappings.
- PostgreSQL allocates new short codes with a sequence and Base62. Repeated
  submissions of the same URL return a canonical code without resetting
  clicks. Codes are predictable and carry no authorization. DynamoDB
  preserves existing codes and uses conditional writes with bounded retries.
- PostgreSQL pool settings use `DB_POOL_MIN_SIZE` (1), `DB_POOL_MAX_SIZE` (10),
  `DB_POOL_TIMEOUT_SECONDS` (2), `DB_CONNECT_TIMEOUT_SECONDS` (2), and
  `DB_STATEMENT_TIMEOUT_MS` (2000). Sizes apply per API process.
- Use `/healthz` for process liveness and `/readyz` for dependency readiness.
  The API and dashboard require their databases. Worker readiness also
  requires a successful SQS poll within the last 90 seconds. The worker
  health listener defaults to port 8090 (`HEALTH_PORT`).

### APP-05 through APP-08

- `REDIS_URL` enables the optional cache. Use `rediss://` for TLS with certificate
  and hostname verification. `REDIS_TTL_SECONDS` controls destination
  expiration, with a default of 300 seconds. Cache failures fall back to
  storage. Redirect click increments and statistics use the database.
- Run the [PostgreSQL migrations and grants](db/README.md) before starting
  the services. Assign each service its own runtime database credentials.
- Events contain a short code, a timestamp and an event ID. The dashboard
  keeps the `ip` and `user_agent` keys in `/recent` and returns empty values.
  API access logging is disabled because the default access log includes
  request query strings. The database guide covers raw analytics retention.
- Configure `SQS_QUEUE_URL` and AWS region and credentials for both publisher
  and worker. Only local test queues need `SQS_ENDPOINT_URL`. The API
  redirects after a successful database increment even if SQS publication
  fails, so API click totals and hourly dashboard analytics can differ.
  The worker deduplicates and commits events before acknowledging them.
  A queue redrive policy can send malformed or repeatedly failing messages
  to a dead-letter queue.

### Application tests

Run `python -m pip install -r app/requirements.txt pytest httpx`, followed by
`python -m pytest app/tests` from the repository root. Run `go test ./...`
from each Go service directory. The integration tests use disposable services
and skip when the relevant test environment variables are unset.

| Integration check | Environment variables |
| --- | --- |
| PostgreSQL creation and API grants | `SECURELINK_TEST_DATABASE_URL` |
| Pool reconnection | API DSN above and `SECURELINK_TEST_MIGRATION_DATABASE_URL` pointing to a test administrator that can terminate connections in the disposable database |
| Worker transaction, duplicate processing and grants | `SECURELINK_TEST_WORKER_DATABASE_URL` and the disposable administrator DSN |
| Dashboard database grants | `SECURELINK_TEST_DASHBOARD_DATABASE_URL` |
| Redis expiration | `SECURELINK_TEST_REDIS_URL` |
| API redirect through worker to dashboard | `SECURELINK_TEST_API_URL` and `SECURELINK_TEST_DASHBOARD_URL` |

For local SQS tests, start LocalStack with `SERVICES=sqs` and create the
`click-events` queue using test AWS credentials and the same region as the API
and worker. When the services share a Docker network with a container named
`localstack`, set `SQS_ENDPOINT_URL=http://localstack:4566` on both services.
Set `SQS_ENDPOINT_STRATEGY=path` and `LOCALSTACK_HOST=localstack:4566` on
LocalStack so its queue URLs use that network name. Set `SQS_QUEUE_URL` on
both services to the URL returned by `CreateQueue`.
[LocalStack SQS queue URLs](https://docs.localstack.cloud/aws/services/sqs/#queue-urls)

---

## Your Job

Write the Dockerfiles. Write the Terraform. Write the CI/CD pipeline. Deploy all three services to ECS Fargate on AWS.

### Requirements

- ECS Fargate - three separate services, one cluster
- Application Load Balancer with WAF routing to the correct service
- Database: DynamoDB or RDS PostgreSQL - you choose, you justify
- ElastiCache Redis (caching layer for the API)
- SQS queue (click events from API to worker)
- VPC with private subnets. No NAT gateways.
- GitHub Actions with OIDC. No long-lived AWS credentials.
- Zero-downtime deployments with rollback on failure
- Least-privilege IAM throughout
- Terraform with remote state
- Multi-stage Docker builds

### The Deployment Question

You've deployed the service. Now a developer merges a PR and expects their change live within minutes - safely, with zero downtime.

Design and document the full deployment workflow in your README. Code merge to live traffic.

### Deliverables

- [ ] Dockerfiles (one per service)
- [ ] Terraform for all infrastructure
- [ ] GitHub Actions CI/CD pipeline
- [ ] Deployment workflow documentation
- [ ] Working deployment - all services healthy, end-to-end flow functional
- [ ] README with your decisions, trade-offs and database justification

---

## Local Development

### Docker project layout

```text
SecureLink/
├── app/
│   ├── Dockerfile
│   ├── .dockerignore
│   ├── requirements.txt   Pinned API runtime dependencies
│   ├── src/
│   └── tests/
├── services/
│   ├── worker/
│   │   ├── Dockerfile
│   │   ├── .dockerignore
│   │   ├── go.mod
│   │   ├── go.sum
│   │   ├── main.go
│   │   └── analytics.go
│   └── dashboard/
│       ├── Dockerfile
│       ├── .dockerignore
│       ├── go.mod
│       ├── go.sum
│       └── main.go
├── db/
│   ├── migrations/        Ordered PostgreSQL schema changes
│   ├── compose-roles.sql  Local database login setup
│   ├── grants.sql         Runtime database permissions
│   └── README.md
├── scripts/               Bash helpers for build, startup, migration, smoke tests, and scans
├── docker-compose.yml     Local services, startup jobs, and storage
├── .env.example           Local configuration template
├── .gitignore
└── README.md
```

Each service directory is an independent build context with its own
`.dockerignore`. The API's `requirements.txt` contains exact versions for the
runtime dependency set. The worker's Dockerfile checks its internal `/pollz`
endpoint directly.

### Python API image

```sh
docker build -t securelink-api:phase2 ./app
docker run --rm -p 127.0.0.1:8080:8080 --read-only --cap-drop ALL \
  --security-opt no-new-privileges \
  --tmpfs /tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777 securelink-api:phase2
```

This standalone command exercises `/healthz`. Configure storage for `/readyz`
to succeed. The Docker probe checks `/healthz` every 30 seconds, with a
5-second timeout, 30-second startup grace, and three retries. Readiness checks
the configured database separately.

| Dockerfile instruction | Purpose |
| --- | --- |
| `ARG`, `FROM` | Use the same digest-pinned Python 3.12.15 Alpine 3.24 image in both stages so Python and musl match. |
| `WORKDIR`, `COPY` | Install from the requirements file before copying source so application changes can reuse the dependency layer. Bake the runtime packages and source into the image. |
| `RUN` | Install pinned wheels and check dependency consistency at build time. In the runtime stage, remove the inherited pip command and create the service account. |
| `ENV`, `USER`, `EXPOSE` | Set Python runtime defaults, select UID/GID 10001, and document port 8080. Publishing a host port is a separate runtime choice. |
| `HEALTHCHECK` | Probe HTTP with Python's standard library. |
| `ENTRYPOINT`, `CMD` | Launch Uvicorn as PID 1 in exec form. Supply the default app, listener, and graceful-shutdown timeout as arguments. |

The builder uses pip to install binary wheels. The runtime uses Python, its
inherited CA bundle, and the pinned packages under `/opt/python`. The base's
standard library remains intact. Native Psycopg and Pydantic extensions use
musllinux wheels, so the build needs neither a compiler nor a compatibility
layer. Install pytest and HTTPX separately when running tests.

Docker reports **49.2 MB (49,190,247 bytes)** for the Linux amd64 Compose image. The
runtime pins patched revisions of the inherited BusyBox, Kerberos, OpenSSL,
SQLite, and zlib packages. Refresh the base digest and Alpine package pins
together when reviewing image updates. Native libraries bundled in wheels are
updated by refreshing the corresponding Python dependency pins.

The Slim and Alpine baselines each passed 39 tests. The API verification
with disposable PostgreSQL and Redis passed **42 tests** with three fixture
checks skipped (legacy seed data and the two dashboard-dependent checks).
The final image passed its Docker health check, returned 503 from
`/readyz` before PostgreSQL was available, and recovered to 200 afterward.
The non-root container ran with a read-only root, dropped capabilities, and
a writable `/tmp`. The API completed a real 307 redirect, persisted its
click count, populated Redis, published an event to LocalStack SQS, and
shut down cleanly on SIGTERM with exit code 0.

Trivy 0.76.2 initially reported 83 findings in eight inherited Alpine
packages. The final scan on 2026-12-27 reported **zero known vulnerabilities
and zero secret findings** after upgrading those packages. The scan ran on
the exported image archive without a Docker socket mount.

### Go worker image

```sh
docker build -t securelink-worker:phase2 ./services/worker
```

| Dockerfile instruction | Purpose |
| --- | --- |
| `FROM` | Pin the official Go 1.26.12 Alpine builder and Alpine 3.24.4 runtime by digest. |
| `WORKDIR`, `COPY` | Copy the Go module files before source so dependency downloads can be reused across source changes. |
| `RUN` | Download and verify modules, compile a static binary with cgo disabled, and create the non-root runtime account. |
| `USER`, `ENTRYPOINT` | Run the binary directly as UID/GID 10001 and let it receive SIGTERM as PID 1. |
| `HEALTHCHECK` | Use Alpine's BusyBox `wget` to check `/pollz` on the internal listener. |

The compiler and module cache stay in the builder, and tests run in a separate
Go container. The runtime contains the binary and the Alpine base, which
supplies TLS certificates and the HTTP probe client. The image pins patched
revisions of inherited BusyBox, OpenSSL, and zlib packages. Compose keeps the
worker's health port internal and provides the database and queue settings.
Docker reports **10.9 MB (10,908,681 bytes)** for the Linux amd64 Compose worker image.
Review the base digest and Alpine package pins together during image updates.

The Docker health check runs every 30 seconds with a 5-second timeout, a
30-second startup grace period, and three retries. `/pollz` returns 503 until
the first successful poll and after 90 seconds without a successful poll.
An empty long poll counts as success. The freshness window allows a 25-second
poll attempt and up to five messages with four seconds for processing and
three seconds for acknowledgement per message. `/healthz` reports process
liveness, and `/readyz` checks polling and PostgreSQL connectivity.
`WORKER_HEARTBEAT_PATH` optionally mirrors the most recent successful poll
to the tmpfs file for diagnostics.

The worker test suite and `go vet` passed, including the PostgreSQL
deduplication and rollback test. The container ran as UID/GID 10001 with a
read-only root, all capabilities dropped, and a writable tmpfs. With
LocalStack SQS, the heartbeat advanced on an empty queue and duplicate
delivery produced one PostgreSQL count. Pausing SQS made the worker
unhealthy while `/healthz` still responded. The worker recovered after SQS
resumed and exited with code 0 on SIGTERM. The failure test used a five-second
Docker probe interval with the production 90-second polling freshness window.

On 2026-12-27, Trivy 0.76.2 flagged 43 findings in six inherited Alpine
packages. The final image scan reported zero vulnerabilities and zero
secret findings in the Alpine packages and compiled Go binary.

### Go dashboard image

The dashboard uses a digest-pinned Go 1.26.12 Alpine builder and Alpine 3.24.4
runtime. It copies the Go module manifests before source, compiles a static
binary, and starts it directly as UID/GID `10001:10001`. The runtime inherits
the CA bundle and BusyBox probe from Alpine and uses the same patched package
revisions as the worker. Docker reports **9.84 MB (9,843,275 bytes)** for the
Linux amd64 Compose image. The dashboard probes `/healthz` and keeps
`/readyz` for PostgreSQL readiness. SIGTERM allows in-flight HTTP requests
up to six seconds to finish.

### Compose storage layout

The API image declares no volume and includes its own source. The Compose
layout uses the following mounts.

| Mount | Purpose and lifetime |
| --- | --- |
| Named volume `pgdata` → PostgreSQL `/var/lib/postgresql/data` | Docker manages the data under the Compose project's `<project>_pgdata` volume. URL mappings, clicks, and analytics survive container replacement. |
| Read-only bind `db/migrations/` → `/migrations` | Lets the one-shot migration container execute checked-in SQL as the PostgreSQL system user. |
| Read-only binds `db/compose-roles.sql` and `db/grants.sql` → `/bootstrap/` | Supply local role setup and permissions to the migration container. Credentials come from the environment. |
| App tmpfs `/tmp` | Provides writable scratch space on otherwise read-only app roots. The worker heartbeat lives here. This state clears when a container stops. |
| Redis tmpfs `/data` | Holds the cache service's writable data directory. The Compose command disables snapshots and append-only persistence. Redis can refill from PostgreSQL. |
| LocalStack tmpfs `/var/lib/localstack` | Holds disposable local emulator state. Recreating LocalStack discards queue state. The queue initialization job creates the queue again. |
| Setup job tmpfs mounts | Mask the default data directories declared by the PostgreSQL and LocalStack images when those images run as one-shot clients. |

Use `docker compose stop` to stop the environment or `docker compose down`
to remove its containers and network while preserving `pgdata`. Volume removal
requires explicit confirmation because it destroys database records.

### Compose startup

Copy `.env.example` to `.env` and set the database passwords before bringing up
the stack. Use the original PostgreSQL administrator and password when reusing
an existing `pgdata` volume.

```bash
docker compose up --build
```

Compose uses a project-scoped bridge network for service-to-service traffic.
The API and dashboard listen on host loopback ports 8080 and 8081 by default.
PostgreSQL and Redis provide loopback access for local tools on 5433 and 6379.
Override these ports in `.env` if they are in use. The worker and LocalStack
stay on the Compose network. The app containers run with a read-only root,
all Linux capabilities dropped, and privilege escalation disabled.

### Bash helpers

| Command | Purpose |
| --- | --- |
| `bash scripts/build.sh` | Build the three application images independently. |
| `bash scripts/start.sh` | Start the stack and wait for healthy services and completed setup jobs. |
| `bash scripts/migrate.sh` | Run the migration job against the selected local database. |
| `bash scripts/smoke-test.sh` | Exercise invalid URLs, repeated submissions, redirects, and dashboard analytics. This creates a test link and click. |
| `bash scripts/scan.sh` | Scan exported copies of the three running images with Trivy. |
| `bash scripts/stop.sh` | Remove Compose containers and the network while retaining the PostgreSQL volume. |

The scripts accept Compose options such as `-p NAME --env-file PATH`.
See [Phase 2 container verification](docs/phase-2-verification.md) for the
recorded image sizes, smoke tests, outage behavior, and scan results.

## Terraform infrastructure

- [S3 and KMS state bootstrap](terraform/bootstrap/README.md)
- [Reusable ECR module](terraform/modules/ecr/README.md)
- [ECR registry and verification record](terraform/registry/README.md)

ECR image publishing and scan verification, GitHub OIDC, ECS deployment, and
CI/CD remain pending.

---

## Grading

- All three services running and healthy
- End-to-end flow works (shorten -> redirect -> analytics)
- Zero-downtime deployments with auto-rollback on health check failure
- No NAT gateways, no long-lived credentials, no hardcoded secrets
- Deployment workflow section present and coherent
- You can explain every resource you created

**Tear down when done.** ALB + WAF cost money even idle.

[LocalStack](https://docs.localstack.cloud/getting-started/) works for local testing of SQS.

Everything else is on you. Commit small. Good luck.
