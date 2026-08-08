"""Health probes and metrics.

**Liveness and readiness are different questions**, and answering them
with one endpoint causes outages rather than revealing them.

- `/health/live` — "is this process working?" It touches nothing. An
  orchestrator restarts a container that fails this.
- `/health` — "should this instance receive traffic?" It checks the
  database, so an instance that cannot serve is taken out of the pool.

If liveness also checked the database, a database blip would fail every
replica's liveness probe at once and the orchestrator would restart the
entire fleet — during a database incident, which is exactly when a
stampede of cold starts helps least. The app was fine; only its
dependency was not.
"""

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.metrics import metrics

router = APIRouter()


@router.get("/health/live")
def liveness() -> dict[str, str]:
    """Is the process up? Deliberately checks nothing else."""
    return {"status": "alive"}


@router.get("/health")
def readiness(db: Session = Depends(get_db)) -> dict[str, str]:
    """Return {"status": "ok"} only if the database answers a trivial query."""
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - exercised only when DB is down
        raise HTTPException(status_code=503, detail="database unavailable") from exc
    return {"status": "ok"}


@router.get("/metrics")
def prometheus_metrics() -> Response:
    """Prometheus scrape endpoint.

    Unauthenticated, as scrapers generally are — which is precisely why
    no metric here carries a tenant label. Publish this on an internal
    network, not the public listener.
    """
    return Response(
        content=metrics.render(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )
