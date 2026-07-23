"""Health feature: a readiness probe that also verifies the database."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.database import get_db

router = APIRouter()


@router.get("/health")
def health(db: Session = Depends(get_db)) -> dict[str, str]:
    """Return {"status": "ok"} only if the database answers a trivial query."""
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - exercised only when DB is down
        raise HTTPException(status_code=503, detail="database unavailable") from exc
    return {"status": "ok"}
