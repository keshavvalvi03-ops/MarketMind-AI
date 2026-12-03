# MarketMind AI: Database Guide

PostgreSQL 13+ · SQLAlchemy 2.0 (typed `Mapped[]` models) · Alembic

## 1. Schema overview

```mermaid
erDiagram
    users ||--o{ business_memberships : "belongs to"
    businesses ||--o{ business_memberships : has
    businesses ||--o{ campaigns : owns
    campaigns ||--o{ campaign_daily_metrics : "daily facts"
    campaigns |o--o{ recommendations : "findings (optional)"
    businesses ||--o{ chat_sessions : has
    chat_sessions ||--o{ chat_messages : contains
    recommendations |o--o{ chat_messages : "discussed in"
    recommendations |o--o{ outcomes : "measured by"
    chat_messages |o--o{ outcomes : "measured by"
```

| Module | Tables | Purpose |
|---|---|---|
| `user.py`, `business.py` | `users`, `businesses`, `business_memberships` | Auth identity and tenancy. A user can belong to many businesses with a role. |
| `campaign.py`, `metric.py` | `campaigns`, `campaign_daily_metrics` | Campaign metadata and one fact row per campaign per day. |
| `recommendation.py` | `recommendations` | Opportunity and failure detector output, with evidence and model version. |
| `chat.py`, `outcome.py` | `chat_sessions`, `chat_messages`, `outcomes` | AI conversation log and measured results of acting on advice. |
| `enums.py`, `mixins.py` | n/a | Shared enums, UUID PK, timestamps, `business_id`. |

## 2. Design decisions

**Multi-tenancy.** Every tenant-owned table has a non-null `business_id`, and every tenant table has a composite index that starts with `business_id`. Child tables use **composite foreign keys**: `(campaign_id, business_id) → campaigns(id, business_id)`, and the same for chat messages to sessions. This lets the database itself reject a metric row whose tenant differs from its campaign's, so a bug in the app can't mix tenants on those paths.

The composite rule is only applied where the FK is `CASCADE`. FKs that use `SET NULL` (outcomes → campaign/recommendation/message, chat message → recommendation) are single-column FKs. A composite `SET NULL` would also null `business_id`, which is `NOT NULL`. For those columns, keep the tenant check in the service layer.

**Keys.** Entities use UUIDs (`gen_random_uuid()`), which are safe to expose in URLs and can't be enumerated. The high-volume, append-only tables (`campaign_daily_metrics`, `chat_messages`) use `BIGINT GENERATED ALWAYS AS IDENTITY` for smaller indexes and faster inserts.

**Money and ratios.** Money is stored as `NUMERIC(14,2)`, never float. CTR, CPC, CPA, ROAS, ROI, `lift_pct` and outcome ROI are **stored generated columns**, so they can't drift from the raw facts. `NULLIF` makes them `NULL` when undefined (e.g. CPA with 0 conversions), not 0 or infinity. When aggregating, recompute ratios from sums (`SUM(revenue)/SUM(spend)`). Averaging the daily ratios is wrong.

**Enums.** These are stored as `VARCHAR(32)` with a `CHECK` constraint (`native_enum=False`), not as a native `ENUM` type. Adding a value then means dropping and recreating one constraint, without the transaction caveats of `ALTER TYPE ... ADD VALUE`.

**Recommendations dedupe.** A partial unique index on `(business_id, dedupe_key) WHERE status = 'open'` ensures nightly detector runs can't create duplicate open findings. Once a finding is dismissed or applied, the same issue can be raised again later.

**Outcomes.** A `CHECK (num_nonnulls(recommendation_id, chat_message_id) >= 1)` ensures every outcome traces back to the AI advice it measures.

**Naming convention.** `app/db/base.py` defines deterministic names (`pk_`, `fk_`, `uq_`, `ck_`, `ix_`), so constraints can be dropped by name in later migrations.

**`updated_at`.** This column is maintained by the ORM (`onupdate`). Raw `UPDATE` statements must set it themselves. Add a trigger if non-ORM writers appear.

**Scaling path.** When `campaign_daily_metrics` reaches tens of millions of rows, range-partition it by `metric_date` (monthly). Its queries already filter on `business_id` and a date range, so they need no changes.

## 3. Migrations

`0001_initial_schema.py` creates the full schema. It replaces the earlier scaffold migration, so reset any dev database created from the old version (`docker compose down -v`).

```bash
# Docker (compose runs `alembic upgrade head` on start)
docker compose up --build
docker compose exec backend sh scripts/migrate.sh current

# Local
cd backend && source .venv/bin/activate
sh scripts/migrate.sh up                       # upgrade to head
sh scripts/migrate.sh new "add ad_groups"      # autogenerate from model changes
sh scripts/migrate.sh check                    # CI: fail if models and DB drift
sh scripts/migrate.sh sql                      # print DDL for review, no DB changes
sh scripts/migrate.sh down                     # roll back one revision
```

Workflow for every schema change:

1. Edit or add a model in `app/models/`. If it's a new model, import it in `app/models/__init__.py`, otherwise autogenerate won't see it.
2. Run `migrate.sh new "message"` and **read the generated file**. Autogenerate does not detect changes to CHECK constraints, generated column expressions, or functional/partial index expressions, and it renders column renames as a drop plus an add. Fix any of these by hand.
3. Run `up`, then `down`, then `up` again locally to prove the downgrade works.
4. Commit the model and the migration together. CI runs `migrate.sh check`.

Production rules:

- **Never edit a migration that has already run in a shared environment.** Add a new one instead.
- **Use expand → migrate → contract** for breaking changes: add the nullable column, backfill, deploy code that uses it, then add `NOT NULL` or drop the old column in a later release.
- **Build large indexes concurrently.** Use `op.create_index(..., postgresql_concurrently=True)` inside `with op.get_context().autocommit_block():`.
- **Use a migration role.** Migrations should run under their own role that owns the schema. The app connects as a role without DDL rights (see §5).

## 4. Parameterized queries

Reference implementations live in `app/db/queries.py`.

| Do | Don't |
|---|---|
| `select(Campaign).where(Campaign.name == name)` | `text(f"... WHERE name = '{name}'")` |
| `text("... WHERE business_id = :bid")` with `{"bid": bid}` | `"... %s" % bid`, `.format()`, string concatenation |
| `bindparam("ids", expanding=True)` for `IN :ids` | `"IN (" + ",".join(ids) + ")"` |
| Pick ORDER BY columns from a server-side allowlist dict | `order_by(text(request.sort))` |
| `ilike(f"%{escape_like(term)}%", escape="\\")` | Passing raw `%` and `_` from users into LIKE |
| `pd.read_sql(stmt, conn)` with a bound `select()` | `pd.read_sql(f"...{x}...", conn)` |
| `pg_insert(...).on_conflict_do_update(...)` for upserts | Building `INSERT ... VALUES` strings in a loop |

Why this works: SQLAlchemy sends values separately from the SQL text (psycopg 3 uses server-side parameter binding), so input is never parsed as SQL. Identifiers (table names, column names, sort direction) **cannot** be bound. That's why they must come from an allowlist, never from user input.

Tenant rules:

- Take `business_id` from the auth context (`BusinessId` dependency in `app/api/deps.py`), **never from the request body**. `CampaignCreate` has no `business_id` field on purpose.
- Fetch by id with **both** keys: `WHERE id = :id AND business_id = :bid`. Another tenant's id should return 404, not 403. A 403 would leak that the row exists.
- Pydantic validates types before queries run (UUIDs, enums, `ge=0`, string lengths). CHECK constraints are the backstop.

## 5. Hardening (recommended before production)

**Least-privilege roles.** The app role can read and write data but cannot change the schema.

```sql
CREATE ROLE marketmind_migrator LOGIN PASSWORD '...';   -- owns schema, runs Alembic
CREATE ROLE marketmind_app      LOGIN PASSWORD '...';   -- used by FastAPI
GRANT USAGE ON SCHEMA public TO marketmind_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO marketmind_app;
ALTER DEFAULT PRIVILEGES FOR ROLE marketmind_migrator IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO marketmind_app;
```

**Row-Level Security (defense in depth).** RLS makes the database enforce tenant isolation even if a query forgets the `business_id` filter.

```sql
ALTER TABLE campaigns ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON campaigns
  USING (business_id = current_setting('app.business_id')::uuid);
-- repeat for each tenant table
```

The app sets the tenant per transaction with `db.execute(text("SELECT set_config('app.business_id', :bid, true)"), {"bid": str(business_id)})`. Note that `set_config` is itself parameterized. Ship this as its own migration once auth is in place.

**Connections.** Use `sslmode=require` in production `DATABASE_URL`s. Keep secrets in env or a secret manager, never in `alembic.ini`. Consider `statement_timeout` for the app role, for example `ALTER ROLE marketmind_app SET statement_timeout = '15s'`.
