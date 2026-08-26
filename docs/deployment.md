# Deployment (M10)

## What is here

- `backend/Dockerfile` — two-stage; wheels built with a compiler, runtime
  ships without one. Non-root, healthcheck hits the real `/health`.
- `frontend/Dockerfile` — builds the bundle with Node, serves it with
  nginx. **No Node in the runtime image**; a React app compiles to static
  files, so shipping the toolchain would be pure attack surface.
- `docker-compose.prod.yml` — layers db + api + migrate + web on top of
  the development compose file.
- `.github/workflows/ci.yml` — backend (against a real Postgres),
  simulator, ml, frontend build, then Docker images.

## Running the whole stack locally

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
# API  http://localhost:8000
# Web  http://localhost:8080
```

Tear it down and get the plain development database back with:

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml down
docker compose up -d
```

> **The production file closes the database port.** `ports: !reset []`
> removes the host mapping, so only the API can reach Postgres. That also
> means the local test suite (which connects to `localhost:5432`) cannot
> run while the production stack is up — run `docker compose up -d` on
> its own for development.

## Verified

Both images build (API 351 MB, web 74 MB) and the stack was run
end to end: containers healthy, migrations applied by the `migrate`
service, signup and writes working through the containerised API, all
M8 endpoints reachable, SPA fallback serving the app on an unknown path,
CORS accepting the web container's origin, and **port 5432 not reachable
from the host**.

## Decisions

**Migrations are their own one-shot service, not API startup.** Two API
replicas booting together would otherwise race to migrate the same
database. It is also the difference between a deploy that fails at the
migration and one that fails halfway through serving traffic.

**`depends_on: condition: service_healthy`, not plain `depends_on`.**
Postgres accepts connections slightly after the container starts, and
"started" is not "ready".

**`VITE_API_URL` is a build argument, not an environment variable.** Vite
substitutes `VITE_*` into the bundle at build time; a browser has no
environment to read at runtime. A different API URL means a different
build — surprising if you expect twelve-factor config, and unavoidable
for a static bundle.

**`JWT_SECRET_KEY` has no default anywhere.** The app refuses to start
without one, so a missing key fails loudly instead of quietly signing
tokens with something guessable. Generate with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

**CI runs against a real Postgres.** The suite was written that way in M2
on purpose — constraints, cascades and `NULLS NOT DISTINCT` are exactly
what a fake gets wrong. CI also runs `alembic check`, which catches a
model changed without a migration: that passes every local test and
fails on the next deploy.

## Not done: the AWS deployment

The plan named AWS free tier. **There are no AWS credentials in this
environment, so nothing has been deployed and nothing here is verified
against AWS.** What exists is the portable part — images and a
compose file that run anywhere a container runs.

A realistic free-tier shape, for whenever credentials exist:

| Piece | Service | Note |
|---|---|---|
| Database | RDS Postgres `db.t4g.micro` | free tier 12 months; take the managed backups |
| API | ECS Fargate, or EC2 `t4g.small` running compose | Fargate has no free tier; EC2 does |
| Frontend | S3 + CloudFront | static bundle; cheaper and faster than a container |
| Images | ECR | private registry |
| Secrets | SSM Parameter Store (SecureString) | free, unlike Secrets Manager |

Two things to change before any real deployment:

1. **`CORS_ORIGINS` must be the real frontend domain.** It defaults to
   localhost, which is right for development and wrong everywhere else.
2. **Serve over HTTPS**, and set `COOKIE_SECURE=true`. The token is a
   bearer credential; over plain HTTP anyone on the path can read and
   reuse it. `COOKIE_SECURE` defaults to false so that localhost
   development works at all — a `Secure` cookie is not sent over plain
   HTTP — which means production must set it explicitly.

## Observability

**Logs are JSON on stdout**, one object per line, because the first thing
anyone does with production logs is search them. `grep` on prose works
until you need "every 500 for tenant X in the last hour".

Every line from one request carries the same `request_id`, held in a
`ContextVar` so concurrent requests cannot read each other's. The id is
returned in the `X-Request-Id` response header, so a user reporting "it
failed" can hand over the one string that finds it — and an inbound
`X-Request-Id` is reused, so a trace survives a proxy. Once a request is
authenticated the `tenant_id` is attached too.

**Nothing logs credentials or bodies.** No `Authorization` header, no
request body, no query string. A bearer token in a log file is a live
credential in whatever ingested that log, readable by everyone with
access and outliving its own expiry in backups; bodies carry passwords
on the signup and login paths. There are tests asserting a token and a
password never appear in any log record.

**`/metrics`** exposes request counts, unhandled exceptions and a latency
histogram in Prometheus text format. Two deliberate constraints:

- **No tenant label, ever.** The endpoint is scraped unauthenticated, so
  a tenant label publishes the customer list — and it multiplies series
  count by the number of tenants, which is how a metrics backend falls
  over.
- **Routes are templates, not paths.** `/machines/{machine_id}`, not
  `/machines/9f3c…`, or every id ever requested becomes its own series.
  Unmatched requests collapse to `route="unmatched"` so a 404 scan
  cannot mint series either.

Put `/metrics` on an internal network. It is unauthenticated by design,
as scrapers generally are.

### Where the logs and metrics actually go (M14)

The app has emitted both since M10 and nothing collected either.
`docker-compose.observability.yml` is the collector:

```bash
docker compose -f docker-compose.yml                -f docker-compose.prod.yml                -f docker-compose.observability.yml up -d --build
# Grafana     http://localhost:3000   (admin / $GRAFANA_PASSWORD)
# Prometheus  http://localhost:9090
```

| Piece | Job | Reachable from the host |
|---|---|---|
| Prometheus | scrapes `api:8000/metrics` every 15s | yes, for poking at |
| Loki | stores log lines | **no** — it has no auth |
| Promtail | reads container logs, pushes to Loki | no |
| Grafana | reads both, datasources provisioned from `ops/grafana/` | yes |

**It is a separate file on purpose.** Plenty of deployments ship to
something managed instead, and should not have to run their own stack to
get the production compose file. Leaving it out changes nothing about
the app — it writes to stdout and serves an endpoint, and collection was
always somebody else's job. That is exactly what makes the two
swappable, and it is the reason the app has no logging SDK in it.

**Only `level` becomes a Loki label.** This is the same decision
`app/core/metrics.py` makes about `/metrics`, for the same reason: label
values multiply the number of streams stored, so a `request_id` label
would mint one stream per request and a `tenant_id` label one per
customer — which is both how a log backend falls over and, for
`tenant_id`, a way of publishing the customer list to anyone who can
list labels. The fields are still parsed and still searchable, filtered
at query time rather than indexed:

```logql
{service="api"} | json | request_id = "b1c2…"
```

**Promtail reads the Docker socket, read-only, and that is worth being
uncomfortable about.** A container that can read that socket can read
every other container's output. The alternative — the app writing to a
shared volume — puts log rotation back inside the application, which is
worse.

**Log rotation is separate from log shipping.** `docker-compose.prod.yml`
caps the API and web containers at 10 MB × 5 files. Rotation bounds what
sits on the host; collection copies it off. Neither replaces the other,
and a collector that falls behind must not be the reason a disk fills.

**Verified end to end**: with the stack up, Prometheus reported
`up{job="smartstock-api"} = 1` and had scraped `smartstock_requests_total`
broken down by route and status — including `route="unmatched"` for a
404, and with no `tenant` label anywhere. Loki held lines from all eight
containers, indexed on `container`/`level`/`service` only, with
`request_id` present in the parsed JSON and absent from the label list.

### Liveness and readiness are different questions

| Endpoint | Asks | Touches the database |
|---|---|---|
| `/health/live` | is this process working? | **no** |
| `/health` | should this instance get traffic? | yes |

Answering both with one endpoint causes outages rather than revealing
them. If liveness also checked the database, one database blip would
fail every replica's liveness probe simultaneously and the orchestrator
would restart the whole fleet — during a database incident, when a
stampede of cold starts helps least. The app was fine; its dependency
was not. The container `HEALTHCHECK` uses `/health/live` for exactly
this reason; a load balancer should use `/health`.

## Publishing images (M14)

Every push to `main` that passes the tests publishes two images to the
GitHub Container Registry:

```
ghcr.io/ommkarkhandai/smartstock-ai/api:latest
ghcr.io/ommkarkhandai/smartstock-ai/web:latest
```

Both are also tagged with the commit sha. Deploy the **sha**, not
`latest`: `latest` says nothing about what is inside it, two deploys a
minute apart can be different builds, and a rollback needs to name the
build before this one.

```bash
docker pull ghcr.io/ommkarkhandai/smartstock-ai/api:$(git rev-parse HEAD)
```

Three decisions worth keeping:

- **GHCR, not Docker Hub.** It authenticates with the `GITHUB_TOKEN` the
  workflow already has, so publishing needs no secret anyone has to
  create, rotate, or accidentally commit. The ECR row in the table above
  is still the right answer once there is an AWS account to put it in.
- **Pull requests build but never publish.** A fork's `GITHUB_TOKEN` is
  read-only so the push would fail anyway, and more importantly a pull
  request from anyone at all must not be able to put an image under this
  project's name.
- **The job's token is scoped to `contents: read` and `packages: write`**
  rather than the workflow default, which is broader than the work.

**A trap, since it cost a moment here:** GHCR rejects an image name
containing capitals, and this repository's owner has them. The workflow
lowercases `GITHUB_REPOSITORY` with bash's `${VAR,,}` expansion. Without
that, every publish fails on a name that appears nowhere in the file.

**Images are published, not deployed.** Nothing pulls them automatically
— there is no environment to pull them into (see the AWS section above).
This is the half of continuous delivery that does not need credentials.

## Known gaps
- No alerting. Metrics are collected and can be looked at; nothing pages
  anyone. Prometheus has an alertmanager for this and it is not wired,
  because an alert with nowhere to go is a rule nobody reads.
- The observability stack has no retention story beyond Prometheus's 15
  days and Loki's defaults. Fine for a laptop, a decision for a real
  deployment.
- Tokens have no **refresh**: they expire after 60 minutes and the
  person signs in again. Revocation does now exist — logging out puts
  the token's `jti` on a denylist checked on every request (M14) — as
  does deactivating a user, which takes effect immediately because
  `get_current_user` re-reads them on every request.
- Nothing pulls the published images. See "Publishing images" above:
  delivery stops at the registry because there is no environment beyond
  it.
