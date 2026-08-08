# Backend image.
#
# Two stages so the wheels are built with a compiler present and the
# final image ships without one. psycopg2-binary needs no toolchain
# itself, but anything added later that does would otherwise force a
# compiler into the runtime image forever.
FROM python:3.12-slim AS builder

WORKDIR /build

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip wheel --no-cache-dir --wheel-dir /wheels -r requirements.txt


FROM python:3.12-slim AS runtime

# Unbuffered so logs reach the container's stdout as they happen rather
# than when a buffer happens to fill — the difference between watching a
# deploy and guessing at one.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libpq5 curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /wheels /wheels
COPY requirements.txt .
RUN pip install --no-cache-dir --no-index --find-links=/wheels -r requirements.txt \
    && rm -rf /wheels

COPY alembic.ini pytest.ini ./
COPY alembic ./alembic
COPY app ./app

# Runs as a non-root user. A container that never needs to write to its
# own filesystem should not be able to.
RUN useradd --create-home --uid 10001 smartstock \
    && chown -R smartstock:smartstock /app
USER smartstock

EXPOSE 8000

# Liveness, not readiness. Docker restarts an unhealthy container, and a
# database blip should not restart an application that is working
# perfectly well — during a database incident, a fleet of cold starts is
# the last thing wanted. Readiness (/health, which does check the
# database) is for a load balancer deciding where to send traffic.
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://localhost:8000/health/live || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
