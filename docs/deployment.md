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
2. **Serve over HTTPS.** The token is a bearer credential; over plain
   HTTP anyone on the path can read and reuse it.

## Known gaps

- No CD workflow — CI builds images but pushes nowhere, since there is no
  registry to push to.
- No log aggregation or metrics.
- Tokens have no refresh or revocation: they expire after 60 minutes and
  that is the whole story. Deactivating a user takes effect immediately
  because `get_current_user` re-reads the user on every request, which
  covers the case that matters most.
