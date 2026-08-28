# SmartStock AI — Project Guide

> This file is the canonical context for the project. Read it first.

## What this is
Multi-tenant SaaS for smart inventory management and predictive
maintenance across vending machines, smart shelves, and warehouses.
Tracks stock in real time, forecasts demand (ML), predicts machine
failures from sensor data, and verifies physical stock with computer
vision. **All hardware is simulated — there are no physical devices.**

## Stack
- **Backend:** FastAPI (Python), SQLAlchemy, PostgreSQL, Alembic
- **Frontend:** React + TypeScript + TailwindCSS
- **ML:** scikit-learn, XGBoost, Prophet, YOLOv8
- **Infra:** Docker, GitHub Actions, AWS free tier only
- **Dev environment:** WSL2 / Ubuntu-24.04 on Windows

## Repo layout (monorepo)
```
smartstock-ai/            <- the actual git repo (this folder)
  backend/                FastAPI app (feature-based)
    app/
      core/               config + database + Base + mixins + money/quantity/timezones
      features/<feature>/ one folder per feature (models/schemas/router)
    alembic/               migration environment (env.py, versions/)
    tests/                pytest tests
    requirements.txt      pinned dependencies
    pytest.ini            pytest config
    alembic.ini            Alembic config (DB URL set dynamically in env.py)
  frontend/               React + TS + Tailwind (M9)
    src/api/              client + response types
    src/pages/            Login, Dashboard, Machines, Stock, Alerts
    Dockerfile            build with Node, serve with nginx
  .github/workflows/ci.yml  all four suites + images, published to GHCR
  docker-compose.prod.yml   db + api + migrate + web
  docker-compose.observability.yml  prometheus + loki + promtail + grafana
  ops/                      scrape, log-shipping and datasource configs
  docs/deployment.md        M10/M14 notes, and what is not deployed
  simulator/              hardware simulator (M5) — an API client
    config.py             one object describes a whole run
    devices.py            demand + sensor behaviour (pure, no HTTP)
    client.py             the API calls the simulator needs
    scenario.py           seeds tenant/site/products/machines/stock
    runner.py             the tick loop
    __main__.py           python -m simulator
    tests/                own pytest.ini; needs no database
  vision/                 camera stock verification (M8) — HOST OS only
    camera.py             frame capture; discards unsettled frames
    detector.py           YOLOv8 (COCO-pretrained) object counting
    client.py             posts a source="vision" stock check
    __main__.py           python -m vision {detect,check}
    .venv/                its own venv — needs the camera, so not WSL
  ml/                     demand forecasting (M6) — an API client
    data.py               ledger -> hourly demand series
    features.py           calendar features (circular hour/day encoding)
    models.py             mean / seasonal-average / gradient boosting
    backtest.py           time-ordered split, MAE/RMSE/bias/skill
    alerts.py             forecast -> hours-to-stockout -> alerts
    client.py             the API calls the job needs
    __main__.py           python -m ml {backtest,alerts}
    tests/                own pytest.ini; needs no database
  docs/adr/               architecture decision records
  docker-compose.yml      Postgres 16 service
  .env / .env.example     environment configuration
```
> Note: the git repo is `smartstock-ai/`. Stray empty folders have
> shown up here twice (a `backend/` in the `smart inventory/` parent,
> and a nested `smartstock-ai/smartstock-ai/`). Git cannot track empty
> directories, so they never appear in `git status` — check for them
> directly and delete them.

Backend uses **feature-based organisation**: `backend/app/core/`
(config, db) and `backend/app/features/<feature>/`.

## Architecture rules — do NOT violate
- Single `machines` table with a `type` enum and `config` JSONB.
  Never separate tables per machine type. (See ADR-001.) The list is
  not machines-only — `store_section`, `counter` and `cold_storage` are
  where a shop's stock actually sits. "Machine" stays the table and
  route name; what a *user* sees comes from the business profile.
- **The interface's vocabulary is per business type, in one file:**
  `frontend/src/businessProfile.ts` maps each `BusinessType` to its
  words (tab names, singular nouns, button labels) and the machine
  types it is offered. A kirana shop reads "Store areas" in "Shops"; a
  vending operator reads "Machines" on "Sites". It is vocabulary and
  defaults only — never permissions. A rule that actually matters
  belongs in the API, which is the only thing a client cannot bypass.
- Variable-count data lives in its own tables keyed by `machine_id`:
  `storage_positions`, `stock`, `transactions`, `sensor_readings`,
  `stock_movements`. Never as columns on `machines`.
- `storage_positions` supports arbitrary-depth nesting via nullable
  `parent_position_id`. (See ADR-002.)
- All data scoped by `tenant_id` — strict multi-tenant isolation.
- `tenants.business_type` records what the tenant *operates* (kirana
  store, retail chain, pharmacy, restaurant, vending, warehouse, other).
  Asked at signup and **required with no default** — defaulting it would
  mean the app answering its own question and shaping itself around a
  guess. It describes the business; an individual location still carries
  its own `machines.type`. Admin-changeable via `PATCH /tenants/me`.
- `transactions` and `sensor_readings` are insert-only (immutable).
- Records that describe an event carry **both** its event time and its
  write time: `transactions.occurred_at` / `sensor_readings.recorded_at`
  alongside `created_at`. A machine reporting late must not have its
  history moved to the moment it reconnected (added in M6).
- `products` has both `sku` (tenant's internal code) and `barcode`
  (nullable EAN/UPC), unique per `(tenant_id, barcode)`.
- `batches` table holds expiry/lot data; `stock` references `batch_id`.
- **Money is `NUMERIC(12, 2)` / `Decimal`, never float** —
  `app/core/money.py`, a deliberate sibling of `quantity.py` rather than
  a reuse of it: two places for money, three for quantities, and folding
  them together would silently give one the wrong scale. `products.sale_price`
  (current price, per unit), `batches.unit_cost` (a batch is a delivery
  and a delivery has an invoice), `tenants.currency` (printing only —
  nothing converts). **Prices are nullable and never defaulted to zero:
  "not priced yet" and "free" are different facts.**
- **Quantities are `NUMERIC(12, 3)` / `Decimal`, never float** (ADR-003).
  A kirana shop sells 1.5 kg of dal. Float cannot hold 0.1, so ten such
  sales from 1 kg would leave 1.4e-16 behind and break the M4 invariant.
  `app/core/quantity.py` is the single definition, including why they
  cross the API as JSON *numbers* and not Pydantic's default strings.
  `products.unit` says what the number counts; `products.sold_loose`
  says whether it leaves in amounts nobody measures exactly.
- `suppliers` and `purchase_orders` arrived in M8, with
  `purchase_order_lines` as its own table — an order has a variable
  number of lines, same rule as storage_positions.
- Secrets via environment variables only. **Never commit `.env`.**
- Conventional Commits: `feat:` / `fix:` / `docs:` / `test:` / `chore:`

See `docs/adr/` for the full reasoning behind these rules.

## Milestones
`M1` skeleton · `M2` data layer · `M3` auth+RBAC · `M4` inventory engine ·
`M5` simulator · `M6` demand forecasting · `M7` predictive maintenance ·
`M8` procurement + computer vision · `M9` frontend · `M10` production ·
`M11` manual shops (weights · tracking mode · staleness · estimation) ·
`M12` money (prices · takings) · `M13` the counter (onboarding · selling) ·
`M14` the production tail (revocation · publishing images · log shipping) ·
`M15` the account and the shop's own day (password change · tenant timezone)

**M15 is done, both steps.** Two things a real shop noticed missing.

1. **You can change your own password.** Until now a password was set
   once, by an admin creating the account, and never changed by anyone —
   `UserUpdate` had no password field and no endpoint existed. Someone
   who suspected theirs was known had no way to act on it.

**`POST /auth/change-password` ends every session the account has**, not
just the caller's current one. A password changed *because* it leaked
has to invalidate the sessions that leak may have opened, or the change
is theatre.

**That needed a second mechanism, not a bigger denylist.** M14's
`revoked_tokens` names one token, which is exactly right for logging out
of a laptop without signing the same person out of the till. "Every
token for this account" cannot be expressed that way without a row per
issued token — the session table the denylist exists to avoid. So
`users.sessions_valid_from` holds one nullable timestamp, and
`get_current_user` refuses any token whose `iat` predates it. One
column, no row per login, and no session can be missed.

**The cutoff is truncated to the whole second on purpose.** A JWT stores
`iat` as integer seconds, so a token minted at 12:00:00.8 claims
12:00:00. An untruncated cutoff of 12:00:00.5 would refuse a token
issued *after* it — including the fresh one the endpoint hands back,
logging the caller out by their own action.

**The current password is required even though the caller is already
authenticated.** A bearer token is not the same evidence as knowing the
password: someone holding a token taken through XSS could otherwise set
a new one, sign the real owner out everywhere, and keep the account.

2. **Takings are the shop's own days.** They were UTC calendar days,
   which for a kirana shop in India cuts the day at 05:30 local — the
   last two hours of Monday's trade were reported on Tuesday, and no
   total ever matched the till. This was named in M12 as the deliberate
   next step, and this is it.

**`tenants.timezone` holds an IANA name, never an offset.** "Asia/Kolkata",
not "+05:30". An offset is a fact about one instant, not a place:
anywhere observing daylight saving changes offset twice a year, so a
report pinned to one would slide by an hour each spring and produce two
days that overlap. `app/core/timezones.py` is the single definition, a
sibling of `money.py` and `quantity.py` for the same reason.

**Backfilled to UTC, which is exactly what the report already did.** So
no existing tenant's numbers moved until someone deliberately set their
own zone. Backfilling to Asia/Kolkata would have been the more useful
default for this project's likely users *and* would have silently
restated every historical day's takings, which is not a migration's
decision to make.

**Both the window bounds and the grouping convert**, and the grouping
converts in Postgres (`timezone(zone, timezone('UTC', occurred_at))`) so
a year of sales is still bucketed in the database rather than shipped to
Python. Converting only one of the two would have produced a report
whose edges disagreed with its own buckets.

**Two frontend gaps closed with it**, because M13's lesson was that a
feature in the API and nowhere in the interface is a gap. There is now
an Account page (password change, and the timezone for admins) reached
from the header rather than the main nav, since it is a once-a-year
errand and the nav is the day's work. And `api/client.ts` now renders
FastAPI's *validation* errors: `detail` is a list of objects for a 422,
the client only handled the string form, so every validation message the
server sent was fetched and thrown away — every 422 in the whole app
read "Request failed (422)".

**The trap, for the fifth time:** autogenerate emitted
`add_column(..., nullable=False)` with no server default for
`tenants.timezone`, which fails the moment any tenant already exists —
and they do. Add nullable, backfill, then tighten, the same three steps
`tenants.currency` needed in M12. Verified by inserting a tenant, rolling
back, and migrating up again rather than by reading it and hoping.

**M14 is done, all three steps.**

1. **Logging out actually revokes.** Until now `POST /auth/logout`
   cleared the browser's cookies and nothing else, and the endpoint's
   own docstring said so. That is not revocation: a JWT is valid because
   it is *signed*, not because the server remembers issuing it, so a
   copied token kept working until it expired — worst of all in the case
   where someone logs out *because* they think it leaked. There was a
   test named `test_logout_does_not_revoke_the_token` pinning the gap;
   it is now `test_logout_revokes_the_token`.

**Every token carries a `jti`**, a unique id, because that is the hook
revocation hangs on — without it one token is indistinguishable from the
next and "log me out" can only mean "forget the cookie".

**A denylist, not a session table.** The alternative writes a row on the
common path (logging in) to catch the rare one (logging out). Here
`revoked_tokens` gains a row only when a token is actually revoked,
which for most accounts is never.

**A token with no `jti` is refused**, not waved through. Only a token
minted before this change can look like that — the signature stops
anyone forging one — but accepting it would leave a hole exactly the
shape of the feature. The cost is that everyone signs in once after the
upgrade, which is bounded and visible.

**Revocation names one token, not an account.** Logging out of a laptop
must not sign the same person out of the till.

**Logout stays unauthenticated** on purpose. It is not a privileged act,
and requiring a valid token gets the failure backwards: someone holding
something expired or malformed wants their cookies gone, not a 401
telling them to log in first. A cookie-borne logout still passes CSRF.

**The table is self-limiting.** Past its own `exp` a revoked token is
refused by the signature check anyway, so the row proves nothing.
`purge_expired_revocations` runs on logout rather than on a schedule:
logout is the one moment new garbage appears, so the cleanup cannot be
forgotten or drift out of sync with the token lifetime, and it needs no
scheduler this project does not have.

**One comparison deliberately does not trust the server's timezone.**
`expires_at` is a plain `timestamp`, like every time column here, so
`service._naive_utc` normalises before writing and comparing. Elsewhere
a misread timestamp shows the wrong hour; here it would purge a
revocation *early*, and a token someone revoked would start working
again.

2. **The images are published.** CI built them and pushed nowhere. Every
   passing push to `main` now publishes
   `ghcr.io/ommkarkhandai/smartstock-ai/{api,web}` to the GitHub
   Container Registry, tagged `latest` **and** with the commit sha.

**Deploy the sha, not `latest`.** `latest` says nothing about what is
inside it, two deploys a minute apart can be different builds, and a
rollback needs to name the build before this one.

**GHCR rather than Docker Hub**, because it authenticates with the
`GITHUB_TOKEN` the workflow already holds — no secret for anyone to
create, rotate or accidentally commit. ECR remains the right answer once
there is an AWS account to put it in.

**Pull requests build but never publish.** A fork's `GITHUB_TOKEN` is
read-only so the push would fail anyway, and a pull request from anyone
at all must not be able to put an image under this project's name. The
job's token is narrowed to `contents: read` + `packages: write`.

**The trap:** GHCR rejects an image name containing capitals, and this
repository's owner has them. The workflow lowercases
`GITHUB_REPOSITORY` with bash's `${VAR,,}`; without it every publish
fails on a name that appears nowhere in the file.

**Published is not deployed.** Nothing pulls these images, because there
is no environment to pull them into — that half of delivery is the half
that needs the AWS credentials this project does not have.

3. **The logs and metrics go somewhere.** The app has emitted structured
   JSON on stdout and served `/metrics` since M10 and nothing collected
   either. `docker-compose.observability.yml` adds Prometheus (scrapes
   the API), Loki + Promtail (ship container logs) and Grafana, with
   configs in `ops/`.

**A separate compose file on purpose.** Plenty of deployments ship to
something managed and should not have to run their own stack to get the
production file. Leaving it out changes nothing about the app, because
the app was never talking to it — it writes to stdout and serves an
endpoint, and collection is somebody else's job. That is what makes the
two swappable, and why there is no logging SDK in the application.

**Only `level` becomes a Loki label** — the same decision
`app/core/metrics.py` makes about `/metrics`, for the same reason. Label
values multiply stored streams, so a `request_id` label mints one per
request and a `tenant_id` label one per customer: how a log backend
falls over, and for `tenant_id` a way of publishing the customer list.
The fields stay parsed and searchable, filtered at query time:
`{service="api"} | json | request_id = "…"`.

**Rotation is not shipping.** `docker-compose.prod.yml` caps container
logs at 10 MB × 5 files. Rotation bounds what sits on the host,
collection copies it off; a collector falling behind must not be the
reason a disk fills.

**Promtail reads the Docker socket read-only**, which is worth being
uncomfortable about — anything that can read it can read every
container's output. The alternative puts log rotation back inside the
application.

**Verified with the stack actually running**: `up{job="smartstock-api"}`
= 1, `smartstock_requests_total` broken down by route and status
(including `route="unmatched"` for a 404, and no `tenant` label
anywhere), and Loki holding lines from all eight containers indexed on
`container`/`level`/`service` only, `request_id` parsed but not a label.

**Still not done, and it needs credentials, not code:** the AWS
deployment. Also deliberately absent: alerting (an alert with nowhere to
go is a rule nobody reads) and a real retention policy.

**M13 is done, all three steps.**

1. **A new account is shown what to do first.** A four-step checklist
   worded from `businessProfile.ts`, ticking itself from real data
   rather than from clicking "next", dismissed per tenant in
   localStorage.
2. **The sale screen** (`frontend/src/pages/Sell.tsx`). Until it existed
   the interface could not put a row in the ledger at all — receiving a
   purchase order was the only route, which is a strange thing to tell
   someone who has just sold a bag of rice. The checklist's fourth step
   now says "record your first sale" and points here.

**It sells a shelf line, not a catalogue product.** A transaction names
one exact stock row — machine, position, product *and batch* — and the
engine deliberately does not pick a batch. A plain product list would
have to guess one, and guessing `null` fails outright in a shop whose
stock arrived against a lot: the sale would be recorded against a row
holding nothing while the goods sat in the batch beside it. Choosing a
real line makes that unsayable, and stops anyone selling what is absent.

**The sign is applied once, on the way out.** Ledger quantities are
signed deltas and a sale is negative — the M4 invariant depends on it —
but nobody at a counter should have to know that, so the person types a
positive number and `Sell.tsx` negates it.

**The gap this uncovered:** `sale_price` existed in the API from M12
step 1 and **nowhere in the frontend**. There was no way to price
anything from the interface, so a real tenant's takings would have read
"incomplete" forever no matter what they sold. The Catalogue now has a
price field and column, and blank stays blank — `""` clears the price,
which is not the same as `0`. Also added: `Tenant.currency` (returned by
the API since M12 and never read), `api.batches()`, `api.createTransaction()`,
and `src/format.ts`, which is `formatMoney`/`formatDay` lifted out of
Dashboard so the takings table and a sale receipt cannot drift apart.

3. **Who served.** `transactions.recorded_by`, a nullable FK to
   `users`, stamped by the server from the token. The sale screen shows
   it in a "Served by" column and `GET /transactions?recorded_by=` can
   filter on it.

**Stamped from the token, never from the payload.** An insert-only
record anyone can sign with somebody else's name is worse than no
record of who served, because it looks like evidence. A `recorded_by`
in the request body is ignored.

**Nullable and not backfilled**, for the same reason `unit_price` left
old sales NULL: rows written before the column existed were served by
*someone*, and stamping them with the tenant's first admin would invent
a fact about who was standing at the counter. The frontend prints those
as "—", not "Unknown".

**The name is resolved server-side** (`Transaction.recorded_by_name`, a
property, not a column) because `GET /users` is admin/manager only and
the person at a counter is usually STAFF — the screen would otherwise
have an id it could never turn into a name. It falls back to the email
when a user has no `full_name`. The relationship is `lazy="selectin"`:
one extra query for a whole list rather than one per row, and unlike
`lazy="raise"` it is still loaded on the single row `POST` hands back.

**Autogenerate needed reading again** — the fourth time now. It emitted
`create_foreign_key(None, ...)` and a matching `drop_constraint(None,
...)`; Postgres names a constraint itself on the way up, but the
downgrade had nothing to drop and would have failed on first rollback.
Named `transactions_recorded_by_fkey` explicitly, matching every other
constraint in the schema.

**M12 is done, all four steps.**

1. **Prices.** `products.sale_price`, `batches.unit_cost`,
   `tenants.currency`, and `app/core/money.py`.
2. **`transactions.unit_price`** — a sale copies the catalogue price
   onto itself. Deliberately a snapshot and not a foreign key: a shop
   reprices, and following the catalogue later would rewrite what an
   already-completed sale was worth. NULL means the product was not
   priced when it sold, which is not the same as free. A CHECK keeps
   prices on sales only — a restock's money is the supplier's invoice
   and lives on `batches.unit_cost`.
3. **`GET /takings/daily`** (`features/inventory/takings_router.py`) —
   sales per UTC calendar day, newest first, aggregated in Postgres.
4. **The dashboard shows seven days of it.**

**The decision worth keeping: a day it cannot total honestly gets no
total.** SQL's `sum()` skips NULLs, so a day with nine priced sales and
one unpriced one would report the nine as though that were the day's
takings — a figure that looks complete, reconciles against nothing, and
gives no hint it is short. So `takings` is NULL whenever
`unpriced_sales` is above zero, and the count and units of those sales
come back alongside so the caller can say *why*. Zero is left alone: a
free sample was priced, and priced at nothing.

Two smaller ones. **Quiet days are still returned** — an absent row and
a zero row are different claims, and no caller can tell a quiet Tuesday
from a gap in the data. **The day's total is rounded once**, not per
sale: 1.005 kg at ₹3.33 is ₹3.34665, and rounding each line first turns
three of them into ₹10.05 instead of ₹10.04.

**The simulator now prices its catalogue** (`base_sale_price`,
`sale_price_step`), because an unpriced fleet makes every simulated day
"incomplete" — the correct answer and a useless demonstration. Set
`base_sale_price` to None to exercise the unpriced path instead.

Verified live, 72 ticks at seed 909: 139 units sold across two days,
₹5442.50 and ₹2250.00, three quiet days reported as a complete zero.

**Not done, and deliberately:** takings are UTC days, not the
shopkeeper's own. Presenting them in local time is a real question and
belongs with a `tenants.timezone` column rather than a guess made per
request.

**M11 is done, all five steps.** See ADR-003 and ADR-004.

1. **Weights and units.** Quantities are `NUMERIC(12,3)` / `Decimal`;
   `products.unit` and `products.sold_loose`. `stock_checks` too, so a
   loose shelf can be counted as well as sold.
2. **`machines.tracking_mode`** — REPORTED (a vending machine registers
   every dispense) vs MANUAL (a person records it and will forget).
   Defaulted from the machine *type*, not the business type, and never
   re-derived when the type changes.
3. **`python -m ml staleness`** — the baseline. Flags a manual location
   that has recorded nothing for longer than it usually goes, measured
   in that location's own trading hours.
4. **`python -m ml estimate`** — what is probably really there:
   last count + recorded arrivals − learned consumption, quoted as an
   interval. Lands in `stock_estimates` (ADR-004), never in `stock`.
5. **`python -m ml score`** — held-out scoring against physical counts
   from `python -m simulator --kirana`.

**Measured**, 14 simulated days, 3 loose-goods shelves, 35% of sales
deliberately never recorded (1474 kg sold, 518 kg unwritten):

| method | MAE (kg) | vs records |
|---|---|---|
| `records` (no estimator) | 132.64 | baseline |
| `since_count` (naive floor) | 45.22 | +65.9% |
| `flat_rate` | 22.46 | +83.1% |
| `seasonal` | **18.90** | **+85.7%** |

**The bug step 5 caught.** The first estimator subtracted consumption
but never added back *deliveries*. A shop that records no sales still
records restocks — a sack arrives with a bill and a supplier expecting
payment. Without them, every estimate went stale the moment a shelf was
refilled, and the models scored *worse* than the naive floor
(`since_count` 17.10 vs `seasonal` 21.44). Adding arrivals reversed the
ordering. This is exactly why step 5 exists.

**Known limitation, and the obvious next step.** The consumption rate is
learned from *recorded* sales, which are only ~65% of real ones here, so
the estimator systematically under-subtracts. The fix is available and
not built: consecutive physical counts reveal true consumption, so the
ratio of recorded sales to real consumption is measurable per location
and the rate could be scaled by it.

**Do not add features or dependencies beyond the current milestone.**

## Current status — M15, all milestones complete
Phase 0 (design) complete: schema locked, ADR-001 and ADR-002 committed.

**M1 (project skeleton) is done.** What now exists:
- `docker-compose.yml` running **Postgres 16** (port 5432, healthcheck,
  named volume `postgres_data`).
- FastAPI app under `backend/app/`:
  - `core/config.py` — settings loaded from env / `.env`, builds the
    Postgres connection URL. Nothing hardcoded.
  - `core/database.py` — SQLAlchemy engine, session factory, the
    `get_db` request dependency, and the shared `Base` declarative class.
  - `features/health/router.py` — `GET /health` runs `SELECT 1` and
    returns `{"status": "ok"}`, so it verifies the DB connection.
  - `main.py` — thin app entrypoint that wires up feature routers.
- `backend/requirements.txt` — pinned dependencies.
- `backend/tests/test_health.py` — passing pytest for `/health`.
- `.gitignore`, `.env` (gitignored), `.env.example`.

**M2 (data layer) is done.** What now exists:
- `core/mixins.py` — `UUIDPrimaryKeyMixin`, `CreatedAtMixin`,
  `TimestampMixin`, `TenantScopedMixin`, reused across all 12 models.
- All 12 tables as SQLAlchemy models, one feature folder per domain:
  - `features/tenants/models.py` — `Tenant`
  - `features/users/models.py` — `User` (schema only; auth logic is M3)
  - `features/sites/models.py` — `Site`
  - `features/machines/models.py` — `Machine` (type enum + config JSONB,
    ADR-001), `StoragePosition` (self-referencing `parent_position_id`,
    ADR-002)
  - `features/products/models.py` — `Product` (unique per
    `(tenant_id, barcode)` and `(tenant_id, sku)`), `Batch`
  - `features/inventory/models.py` — `Stock`, `Transaction` (insert-only),
    `StockMovement` (insert-only, ADR-002)
  - `features/sensors/models.py` — `SensorReading` (insert-only)
  - `features/alerts/models.py` — `Alert`
- Alembic configured under `backend/alembic/`; connection URL is read
  from `app.core.config.settings` in `env.py`, never hardcoded in
  `alembic.ini`. Initial migration
  (`alembic/versions/a2e4c708186a_initial_schema.py`) creates all 12
  tables with FKs, indexes on every foreign key, and the unique
  constraints above.
- CRUD endpoints for **tenants, sites, machines** (URLs since changed
  by M3 — see below).
  - Creating a machine validates that its `site_id` belongs to the
    same tenant (400 if not) — the one piece of cross-table integrity
    a database FK can't express on its own.
- `backend/tests/conftest.py` — `client`/`db_session` fixtures wrap
  each test in a transaction that's rolled back afterward, so CRUD
  tests write real rows to the real database without leaving any
  behind.

**M3 (auth + RBAC) is done.** What now exists:
- `core/security.py` — bcrypt password hashing and HS256 JWT
  create/decode. Pure functions, no database. Guards bcrypt's silent
  72-byte truncation instead of letting a long passphrase be
  quietly cut short.
- `core/config.py` gained `jwt_secret_key` (no default — the app
  refuses to start without one), `jwt_algorithm`,
  `access_token_expire_minutes`.
- `features/auth/` — `dependencies.py` (`get_current_user`,
  `require_role`) and `router.py`:
  - `POST /auth/signup` — creates a tenant **and** its first ADMIN
    together. The only account-creation path needing no existing
    admin.
  - `POST /auth/login` — returns a JWT. Emails are unique *per
    tenant*, not globally, so an address present in two tenants
    returns **409** asking for an explicit `tenant_id` rather than
    guessing. All failures share one message so the endpoint can't
    be used to discover which addresses are registered.
  - `GET /auth/me` — the current user.
- `features/users/router.py` — `POST/GET/PATCH/DELETE /users`, scoped
  to the caller's own tenant. Admins cannot demote, deactivate or
  delete themselves (that would strand a tenant with no admin).
- **Tenant scope now comes from the token, never the URL** — the M2
  note above is resolved:
  - `/tenants/{id}/sites` → `/sites`, `/tenants/{id}/machines` →
    `/machines`. A client cannot *name* a tenant, so cross-tenant
    access is impossible by construction rather than by a filter each
    new endpoint must remember. Foreign ids return **404**, not 403 —
    "exists but not yours" is itself a leak.
  - `/tenants` shrinks to `GET /tenants/me` and `PATCH /tenants/me`
    (admin). M2's `GET /tenants` listed every tenant in the system
    and `POST /tenants` let anyone create one. Tenant deletion is
    deliberately absent until its cascade has a considered story.
- `get_current_user` re-loads the user from the database on every
  request, so deactivating an account takes effect immediately rather
  than whenever its token happens to expire.
- **No migration was needed** — M2 already created `hashed_password`,
  `role` and `is_active` on `users`. `alembic check` reports no drift.

**M4 (inventory engine) is done.** What now exists:
- **Catalogue** — `features/products/`:
  - `/products` — `sku` required, `barcode` optional, both unique per
    tenant. Clashes return 409 rather than an IntegrityError becoming a
    500. Null barcodes never clash: Postgres treats nulls as distinct.
  - `/batches` (`batch_router.py`) — one delivery or production run per
    row, carrying the lot code and expiry. `?expires_before=` answers
    "what needs attention this week?"; undated batches are excluded and
    sort last, because an unknown expiry is not an imminent one.
- **Layout** — `features/machines/position_router.py`:
  - `/positions` and `/positions/tree` build the ADR-002 nesting. A
    position and its parent must sit on the same machine, and
    re-parenting refuses anything that would form a cycle. The tree is
    assembled from one query, not a query per level.
- **The engine** — `features/inventory/`:
  - `service.py` holds every rule that changes a level, so the two
    routers on top cannot drift apart.
  - `POST /transactions` is the **only** way a stock level changes. It
    writes the immutable ledger row and moves the running total in one
    database transaction.
  - `GET /stock` reads levels (`include_empty=true` to see zeroed rows).
  - `POST /stock-movements` walks goods between positions, **first
    expiry first out**.

### The invariant M4 rests on
**A position's stock level is the sum of its transactions.**
`transactions` is insert-only, so it is the record of truth;
`stock.quantity` is a running total kept beside it because recomputing
every level from full history on each read would not survive a real
warehouse.

That only holds if quantities are **signed deltas**, so the sign is
validated per type rather than inferred:

| type | sign | meaning |
|---|---|---|
| `restock` | must be positive | goods arriving |
| `sale` | must be negative | goods leaving |
| `adjustment` | must be non-zero | a correction after a count |

Recording a sale as `+3` is the easiest possible way to corrupt the
ledger, and it is a 400.

Levels cannot go negative — the engine checks, and a CHECK constraint
backs it up. Stock rows are locked with `SELECT ... FOR UPDATE` before
changing, so two simultaneous sales cannot both read 10, both write 9,
and lose one. `UNIQUE ... NULLS NOT DISTINCT` keeps one row per
product-and-batch per position; without `NULLS NOT DISTINCT`,
untracked-batch stock would duplicate freely.

**Why transactions name a batch but movements do not:**
`transactions.batch_id` exists, so a transaction says exactly which
batch moved. `stock_movements` has no `batch_id`, so a movement cannot
— rather than ask for a lot the row cannot keep, the engine consumes
FEFO and preserves batch identity at the destination.

### Role permissions
| | ADMIN | MANAGER | STAFF |
|---|---|---|---|
| Read anything in the tenant | yes | yes | yes |
| Record `sale` / `restock` | yes | yes | yes |
| Move stock between positions | yes | yes | yes |
| Record an `adjustment` | yes | yes | **no** |
| Write sites / machines / positions | yes | yes | no |
| Write products / batches | yes | yes | no |
| List users | yes | yes | no |
| Create / update / delete users | yes | no | no |
| Rename the tenant | yes | no | no |

STAFF can record sales, restocks and movements because that is the
floor work. An `adjustment` overrules those events and can paper over
shrinkage, so it needs a manager; a movement cannot change how much
stock exists in total, so it does not.

**M5 (hardware simulator) is done.** What now exists:
- `features/sensors/router.py` — `POST /sensor-readings` and
  `GET /sensor-readings`, the ingest half of M5 (M7 is the prediction
  work). Insert-only, so no PATCH or DELETE.
  - **POST is batch-native**: it takes a list even of one. A single
    simulated site is three sensors on a dozen machines every tick, and
    one request per reading would be thousands of round trips.
    All-or-nothing, so a caller always knows what to resend.
  - `recorded_at` (device clock) stays distinct from `created_at`
    (database write). A simulator replaying a week in a minute makes
    them differ by design. Device clocks get 5 minutes of skew, the same
    concession `core/security.py` makes for JWT `iat`.
  - `GET` is bounded by `limit` (500 default, 5000 max) — readings grow
    without limit and no query should be able to ask for the table.
- `simulator/` — a **client of the API, not a second door into the
  database**. Running it exercises the endpoints; anything it cannot
  express is a gap in the API.
  - `config.py` — one frozen object describes a whole run.
  - `devices.py` — pure logic: given a moment and a generator, what was
    demanded and what did the sensors read. No HTTP, so its tests run in
    under a second.
  - `client.py` — only the calls the simulator needs. A 409 from the
    engine is returned, not raised: a machine running dry is an ordinary
    event.
  - `scenario.py` — creates tenant, site, products, two batches each,
    machines, positions and opening stock.
  - `runner.py` — the tick loop.

### Two properties the simulator is built around
**Demand has shape.** Sales follow an hour-of-day curve (quiet
overnight, lunch peak) times a day-of-week multiplier. M6 needs genuine
seasonality to forecast; flat random demand would make every forecast
look equally good. The hourly curve is normalised to mean 1.0 so
`mean_sales_per_hour` stays meaningful; the weekday multiplier is left
unnormalised because weekends really are quieter. Counts are Poisson,
since they are counts of independent arrivals.

**Some machines degrade.** Each carries a hidden `wear` that climbs per
tick; sensors drift from baseline in proportion. A failing chiller
climbs from ~4°C past 13°C and vibrates harder — the signal M7 has to
learn. The seed fixes which machines fail.

### Determinism is per machine and per concern
Each machine has its **own** generators, seeded from the run seed and
its index, so adding a fourth vending machine does not change what the
first three do. Demand and sensors use **separate** streams: sensor
draws depend on sales, so a shared stream let a stockout silently shift
every later demand figure (two runs of one seed disagreed, 272 vs 257).
Demand must be exogenous or M6 would forecast a signal its own stock
outcomes had disturbed.

### Running the simulator
Needs Postgres and the API running (see above), then from the repo root:
```bash
backend/.venv/bin/python -m simulator --ticks 96 --seed 20260808
# --tick-minutes 15   simulated minutes per tick (the clock is simulated,
#                     so a week of history takes seconds to generate)
# --vending-machines / --smart-shelves / --warehouses
# --failing-fraction 0.25   share of machines given a degrading component
```
Each run signs up **its own tenant**, so it never touches existing data
and prints the login it created. Stock is read back from the API each
tick rather than tallied locally, so a disagreement with the backend
would surface instead of hiding.

Simulator tests run separately (they need no database):
```bash
cd simulator && ../backend/.venv/bin/python -m pytest -q
```

**M6 (demand forecasting) is done.** What now exists:
- `features/alerts/router.py` — `POST/GET/PATCH /alerts`. The first
  **mutable** record in the project: an alert's whole life is being
  raised, acknowledged and resolved, so unlike transactions and sensor
  readings it does have a PATCH. Permissions split by *what* changes —
  anyone may move the status (the person who refilled the machine should
  be able to close the alert about it), but severity and message alter
  what the alert claims, so those need a manager.
- `transactions.occurred_at` — see the timeline note below.
- `GET /transactions` is now bounded (limit + `since`/`until`) and orders
  by `occurred_at`. It used to return every row a tenant had.
- `ml/` — `data.py`, `features.py`, `models.py`, `backtest.py`,
  `alerts.py`, `client.py`, `__main__.py`, own `pytest.ini`.

### The timeline bug M6 uncovered
`sensor_readings` has separated event time (`recorded_at`) from write
time (`created_at`) since M2. **`transactions` never did.** Measured on
simulator output: a full simulated day of sales spanned *eight seconds*
of `created_at`, while the same run's sensor readings correctly spanned
23h45m. There was no timeline to forecast on.

Not just a simulator problem — a machine offline for an hour syncs its
sales afterwards, and all of them would be stamped at the sync.
`occurred_at` now carries event time, defaulting to now for a machine
reporting live, with the same 5-minute clock-skew allowance as sensors.
`stock_movements` is deliberately left alone: it plays no part in demand
forecasting, and widening the change without need would be worse than
the small inconsistency.

### Always have a baseline
Three models are compared, and the comparison is the point. Measured on
14 days of simulated history (4 series, 337 train buckets, 48 test):

| model | MAE | skill vs baseline |
|---|---|---|
| `seasonal_average` | 1.477 | +0.0% (is the baseline) |
| `gradient_boosting` | 1.782 | **−20.7%** |
| `mean` | 2.231 | −51.1% |

**Gradient boosting is worse than the simple baseline here**, and that
is reported rather than buried. Simulated demand is
`hour × weekday × Poisson`, so a seasonal average is close to optimal
and a flexible learner on a few hundred points fits noise. It would need
more history or lag features to earn its cost.

Other deliberate choices in the measurement:
- **The split is always in time order.** Shuffling a time series lets a
  model train on the future and score beautifully on a forecast it could
  never have made.
- **Skill reads `n/a`, not `0.0`, when the baseline is perfect.** A
  printed 0.0 looks like parity with a baseline that made no error; the
  ratio is undefined.
- **No MAPE.** Demand series are full of zero hours and percentage error
  divides by the actual, so one quiet hour gives an infinite score.
- **Bias is reported beside MAE**, because a model fitted on censored
  sales is expected to run low and MAE hides direction. All three do.
- **Empty hours are zeros, not gaps.** Dropping quiet hours would teach
  a model demand is never low, and it would forecast a busy afternoon at
  four in the morning.

### The limitation M6 does not fix
**The ledger records sales, not demand.** A customer who found an empty
machine leaves no row, so the series is *censored* — it is the minimum
of true demand and what stock allowed. Models therefore under-forecast
exactly the machines that stock out most, which are the ones most in
need of a good forecast. `ml.data` reports each series' zero-hour share
so the bias is visible rather than silently baked in. Fixing it properly
means recording unmet demand at the point of sale: a schema change, and
not this milestone's job.

### Running the forecasting job
Needs Postgres, the API, and some history (run the simulator first — it
prints the login it created):
```bash
backend/.venv/bin/python -m ml --email <sim login> backtest --test-hours 48
backend/.venv/bin/python -m ml --email <sim login> alerts --dry-run
backend/.venv/bin/python -m ml --email <sim login> alerts
```
`alerts` projects stock against forecast demand, reports hours-to-
stockout, and raises alerts with severity by *urgency* not size — a
machine emptying in two hours is urgent whether it is short by 5 or 50.
Re-running raises nothing while an equivalent alert is still open; that
policy lives in the job, not the API.

**scikit-learn stays out of `backend/requirements.txt`** — the API does
not forecast, so its image keeps no numpy or sklearn. Install with
`backend/.venv/bin/pip install -r ml/requirements.txt`.

Tests run per package (simulator and ml need no database):
```bash
cd backend && .venv/bin/python -m pytest -q      # 192
cd simulator && ../backend/.venv/bin/python -m pytest -q   # 50
cd ml && ../backend/.venv/bin/python -m pytest -q          # 62
```

**M7 (predictive maintenance) is done.** `python -m ml maintenance`.
- **There are no failure labels** — nothing records that a machine broke,
  so supervised prediction is not available and inventing labels would be
  worse than not having them. Detection is of *change* against a
  machine's own earlier norm, not a fleet average or fixed limit: a
  warehouse legitimately runs warmer than a drinks fridge.
- **Noise is estimated from successive differences**, not the spread of
  the baseline window. That spread is mostly the degradation itself when
  a machine is already sliding, so the drift inflates the number used to
  judge it and hides itself — measured 1.17 against a true noise of 0.30.
  Differencing removes the trend and recovers 0.30.
- **Only condition sensors are watched.** `weight_kg` falls all day as
  stock sells; `door_open_seconds` rises with customers. Both trend hard
  and neither means anything is wrong.
- Measured against simulator ground truth (it knows which machines it
  broke): **TP 4, FP 0, TN 6, FN 0 — 100% precision and recall** over 10
  machines and 14 simulated days. Compressor vibration proved the
  stronger signal on vending machines (23–36σ), not temperature.
- Limitation: detects *change*, so a machine already broken before the
  window starts looks stable and is missed.

**M8 (procurement + stock verification) is done.**
- `/suppliers`, `/purchase-orders` with lines. Lifecycle transitions are
  endpoints (`/place`, `/receive`, `/cancel`) not a settable status —
  each one *does* something, and **receiving writes restock transactions
  through the existing engine**. There is no second path into stock.
- `/stock-checks` records a counted-vs-expected verification and raises
  discrepancy alerts.
- **The computer vision is real** — see `vision/`. YOLOv8 pretrained on
  COCO, running on the machine's webcam, counting objects in a live
  frame and posting the count as a `source="vision"` stock check.
  Verified end to end: the camera counted 0 bottles at a position the
  system believed held 30, and the API raised
  `[critical] 30 units missing — vision count says 0, records say 30`.
  - **What it is not**: a model trained on your products. It counts
    COCO categories (`bottle`, `cup`, …), so a product is configured
    with the class that stands in for it. It cannot tell a Cola 330
    from a Water 500, because nothing has shown it one — closing that
    needs a labelled dataset of real stock, a data-collection job.
  - `vision/` is its own package with its own venv because it **must run
    on the host OS**: WSL has no `/dev/video*` without USB passthrough.
- **A check never changes stock.** A camera miscounting through a
  reflection must not silently rewrite inventory — it raises a
  discrepancy and a human decides. Alerting needs both an absolute and a
  relative threshold: absolute alone cries wolf on a big shelf, relative
  alone fires on one unit missing from five.

**M9 (frontend) is done.** `frontend/` — Vite + React + TS + Tailwind v4.
Dashboard, machines, stock, alerts. Backend gained CORS with **named
origins only, never `*`**: the API takes a bearer token, so a wildcard
would let any page a signed-in user visits call it on their behalf.
Verified in a real browser against live simulator data — all four views,
and resolving an alert moved it from open to resolved. See
`frontend/README.md`.

**M10 (production) is done.** See `docs/deployment.md`.
- Two-stage Dockerfiles: the API ships without a compiler, the web image
  without Node. Non-root, healthchecks on the real endpoints.
- `docker-compose.prod.yml` adds api + migrate + web and **closes the
  database port** — only the API reaches Postgres.
- **Migrations are their own one-shot service**, not API startup: two
  replicas booting together would race to migrate the same database.
- CI runs backend (against a real Postgres), simulator, ml, the frontend
  build, then Docker images. It also runs `alembic check`, which catches
  a model changed without a migration — that passes locally and fails on
  the next deploy.
- Verified: both images build, the full stack runs, migrations apply,
  writes work through the containerised API, SPA fallback serves, and
  5432 is unreachable from the host.
- **Not done: the AWS deployment.** No credentials in this environment,
  so nothing was deployed and nothing is verified against AWS.

### Test counts
| Suite | Tests | Needs | Interpreter |
|---|---|---|---|
| `backend` | 409 | a real Postgres, by design | WSL |
| `simulator` | 53 | nothing | WSL |
| `ml` | 111 | nothing | WSL |
| `vision` | 14 | nothing (a camera only at runtime) | **Windows** |

`alembic check` reports no drift.

### Things worth remembering
- **Always have a baseline.** M6's gradient boosting lost to a seasonal
  average by 20.7%. Without the baseline, its MAE would have read as a
  success. M11 repeated the lesson: its estimator lost to "assume
  nothing sold" until a missing term was found.
- **Ground truth is what the simulator is for.** M7 scored 4/4 failing
  machines because the simulator knew which it had broken; M11 found a
  real defect because the simulator knew what was really on the shelf.
  A model measured only against the data it was fitted on cannot be
  wrong in any way that shows up.
- **Event time is not write time.** M6 found `transactions` had only
  `created_at`, so a simulated day of sales spanned eight seconds.
- **Autogenerated migrations need reading.** Alembic missed a CHECK
  constraint in M4, would have stamped all history at deploy time in M6,
  left orphaned enum types in M8 — the last only breaking on the
  *second* run — in M13 emitted an unnamed foreign key whose downgrade
  had nothing to drop, and in M15 emitted a NOT NULL column with no
  backfill, which fails on any database that already has rows. Five
  times now. Always test upgrade → downgrade → upgrade, and test it
  against a table with data in it, not an empty one.
- **Emitting telemetry is not collecting it.** The app wrote structured
  logs and served `/metrics` from M10 and nothing gathered either until
  M14, which is indistinguishable from not having them at the one moment
  they matter.
- **A green suite locally is not a green CI, and nobody was looking.**
  The Vision job had failed on every push for weeks: `client.py` imports
  `httpx` at module level and CI installs only pytest, so collection
  died before a test ran. It passed everywhere a human ran it because
  every venv anyone uses already has `httpx` — FastAPI's TestClient
  depends on it. Check the actual run, not the local result.

## Development setup

### Environment configuration
Copy `.env.example` to `.env` and adjust values. `.env` is gitignored
and must never be committed. Both `docker-compose` and the backend read
these variables:
```
POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB, POSTGRES_HOST, POSTGRES_PORT
JWT_SECRET_KEY, JWT_ALGORITHM, ACCESS_TOKEN_EXPIRE_MINUTES
```
`JWT_SECRET_KEY` signs every access token — treat it like a password.
It has no default, so the app will not start without one. Generate one
with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
Changing it invalidates every token already issued.

### Calling the API
Everything except `/health`, `/auth/signup` and `/auth/login` needs a
bearer token:
```bash
curl -X POST localhost:8000/auth/signup -H 'Content-Type: application/json' \
  -d '{"tenant_name":"Acme","email":"admin@example.com","password":"supersecret123"}'

curl localhost:8000/sites -H "Authorization: Bearer <access_token>"
```

A minimal end-to-end inventory flow:
```
POST /sites            {name}                    -> site_id
POST /machines         {site_id, type, name}     -> machine_id
POST /positions        {machine_id, code}        -> position_id
POST /products         {sku, name}               -> product_id
POST /batches          {product_id, batch_code, expiry_date}
POST /transactions     {machine_id, storage_position_id, product_id,
                        type: "restock", quantity: 20}
GET  /stock?machine_id=...
POST /stock-movements  {from_position_id, to_position_id,
                        product_id, quantity}
POST /sensor-readings  {readings: [{machine_id, sensor_type,
                                    value, recorded_at}]}
```
The simulator does exactly this sequence — see "Running the simulator".

### Start Postgres
From the repo root:
```bash
docker compose up -d      # start
docker compose down       # stop (keeps the data volume)
```
> **WSL/Docker note:** Docker Desktop's WSL integration on `Ubuntu-24.04`
> is flaky — `docker` sometimes disappears from that distro. If so, run
> `docker compose` from **Windows PowerShell** instead; the published
> port 5432 is still reachable from WSL via `localhost`.

### Run the backend
```bash
cd backend
python3 -m venv .venv          # first time only (see prerequisite below)
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload  # http://localhost:8000/health
```
> **Prerequisite (Ubuntu-24.04):** `python3 -m venv` needs the
> `python3.12-venv` apt package, which is not installed by default:
> `sudo apt update && sudo apt install -y python3.12-venv`.

### Run the tests
Postgres must be running (the health test hits the database, and CRUD
tests write/roll back real rows):
```bash
cd backend
source .venv/bin/activate
pytest -v
```

### Database migrations (Alembic)
Postgres must be running.
```bash
cd backend
source .venv/bin/activate

alembic upgrade head                          # apply all migrations
alembic revision --autogenerate -m "message"  # generate a new migration after model changes
alembic check                                 # verify models match the latest migration (no drift)
alembic downgrade -1                          # roll back one migration
```

## Conventions
- **Commits:** Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`,
  `chore:`), committed in small logical chunks.
- **Config:** environment variables only; never hardcode secrets.
- **Dependencies:** pinned in `requirements.txt`; add only what the
  current milestone needs.

## Working with the user
The user is a **beginner learning software engineering**. This project's
primary purpose is his education.
- Explain technical terms the first time they appear.
- Do not silently fix his mistakes — show the error, explain the cause,
  then fix.
- Prefer small reviewable changes over large generated dumps.
- Never add features or dependencies beyond the current milestone.
- When asked to just do something, do it, then append a short summary of
  what changed and why.
