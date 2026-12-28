# PostgreSQL setup and upgrade

Use PostgreSQL 16 and a dedicated database. Create a migration login and three fresh
runtime login roles without role memberships, superuser privileges, or object
ownership. Set credentials using your database administrator's secure channel.
The migration login needs to own the dedicated database, its `public` schema
and the application schema objects. For an existing
database where the API or worker owned them, have the database administrator
transfer the application tables and sequences to the migration login first.

Before upgrading an existing database, back it up and pause application writers.
Check for custom route IDs such as `readyz`, `healthz`, `docs` and `redoc`.
Pick an operational remedy for any custom mapping on a reserved path before
deploying. The starter generates eight-character hexadecimal IDs, which do not
use these paths. Migration 001 keeps every ID and click count. If multiple IDs
already share a URL, one is chosen for future submissions of that exact URL.

Run the numbered SQL files in order as the migration login. Each file runs in
one transaction and can be reapplied. Use a libpq service name or dedicated
migration credentials supplied in the environment. For example:

```sh
export PGSERVICE=securelink_migration
for migration in db/migrations/*.sql; do
  psql -X -v ON_ERROR_STOP=1 -f "$migration" || exit 1
done
psql -X -v api_role=securelink_api -v worker_role=securelink_worker \
  -v dashboard_role=securelink_dashboard -f db/grants.sql
```

Start each service with its own `DATABASE_URL`. Use TLS verification for
remote PostgreSQL. Keep connection strings in the runtime environment or secret
store. For local integration, provision the same test roles against a disposable
database. Docker Compose runs migrations and grants through the one-shot
`migrate` service before the app containers start. Use
`bash scripts/migrate.sh` to rerun that job for the local environment.

| Identity | Access |
| --- | --- |
| Migration | Owns application objects and applies migrations and grants |
| API | Reads and inserts mappings, updates click counts, advances the code sequence |
| Worker | Records processed event IDs, inserts click events and increments hourly totals |
| Dashboard | Reads the columns needed by analytics queries |

For application rollback, keep the additive migrations in place. Coordinate any
return to an older version that runs startup DDL or bypasses canonical URL
registration. Take a new backup and reconcile data before re-enabling that
version's writers. Restoring a pre-upgrade snapshot discards writes made after
the snapshot.

## Raw analytics retention

No new IP addresses, user agents or referrers are stored. Historical values
remain in the database until retained rows expire. Run the retention operation
with the migration identity and an explicit retention period in days. Keep the
database time zone in UTC.

```sh
PGSERVICE=securelink_migration psql -X -v retention_days=30 -f db/retain_analytics.sql
```

For example, run the command daily with the period approved for the environment.
It removes expired detail rows, while API click totals, hourly aggregates and
processed event IDs remain available. Event IDs are kept so an old replay
cannot restore an expired detail row or inflate analytics. They contain no
client identifiers. If you later prune event IDs, set their retention to cover
both the SQS delivery window and any dead-letter replay window.
