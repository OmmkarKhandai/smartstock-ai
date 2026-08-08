"""Alerts: things a human should look at.

Unlike transactions and sensor readings, alerts are **mutable** — an
alert's whole life is being raised, acknowledged and resolved. So this
router does have a PATCH, and it is the status field that matters.

Who may do what:

- **read** — anyone in the tenant. An alert nobody can see is useless.
- **create** — admin or manager. An alert is a claim about the business,
  and the forecasting job runs as a manager account.
- **acknowledge / resolve** — anyone, including staff. The person who
  refilled the machine is the person who should be able to close the
  alert about it; making them find a manager first is how alert lists
  rot.
- **severity and message edits** — admin or manager only, since they
  change what the alert claims rather than its handling state.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.alerts.models import Alert, AlertSeverity, AlertStatus
from app.features.alerts.schemas import AlertCreate, AlertRead, AlertUpdate
from app.features.auth.dependencies import get_current_user, require_manager
from app.features.machines.router import get_machine_or_404
from app.features.users.models import User, UserRole

router = APIRouter(prefix="/alerts", tags=["alerts"])

DEFAULT_LIMIT = 200
MAX_LIMIT = 2000


def _get_alert_or_404(db: Session, tenant_id: uuid.UUID, alert_id: uuid.UUID) -> Alert:
    alert = (
        db.query(Alert)
        .filter(Alert.id == alert_id, Alert.tenant_id == tenant_id)
        .first()
    )
    if alert is None:
        raise HTTPException(status_code=404, detail="alert not found")
    return alert


@router.post("", response_model=AlertRead, status_code=201)
def create_alert(
    payload: AlertCreate,
    user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> Alert:
    if payload.machine_id is not None:
        # A plain foreign key would accept another tenant's machine.
        get_machine_or_404(db, user.tenant_id, payload.machine_id)

    alert = Alert(
        tenant_id=user.tenant_id,
        machine_id=payload.machine_id,
        alert_type=payload.alert_type,
        severity=payload.severity,
        message=payload.message,
        status=AlertStatus.OPEN,
    )
    db.add(alert)
    db.commit()
    db.refresh(alert)
    return alert


@router.get("", response_model=list[AlertRead])
def list_alerts(
    status_: AlertStatus | None = Query(default=None, alias="status"),
    severity: AlertSeverity | None = None,
    alert_type: str | None = None,
    machine_id: uuid.UUID | None = None,
    limit: int = Query(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Alert]:
    """Alerts newest first.

    The filters exist mainly so a job can ask "is there already an open
    low-stock alert for this machine?" before raising another.
    """
    query = db.query(Alert).filter(Alert.tenant_id == user.tenant_id)
    if status_ is not None:
        query = query.filter(Alert.status == status_)
    if severity is not None:
        query = query.filter(Alert.severity == severity)
    if alert_type is not None:
        query = query.filter(Alert.alert_type == alert_type)
    if machine_id is not None:
        query = query.filter(Alert.machine_id == machine_id)
    return query.order_by(Alert.created_at.desc()).limit(limit).all()


@router.get("/{alert_id}", response_model=AlertRead)
def get_alert(
    alert_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Alert:
    return _get_alert_or_404(db, user.tenant_id, alert_id)


@router.patch("/{alert_id}", response_model=AlertRead)
def update_alert(
    alert_id: uuid.UUID,
    payload: AlertUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Alert:
    alert = _get_alert_or_404(db, user.tenant_id, alert_id)

    # Changing what the alert *claims* is a manager's call; changing how
    # far along it is in being dealt with is anyone's.
    changes_the_claim = payload.severity is not None or payload.message is not None
    if changes_the_claim and user.role not in (UserRole.ADMIN, UserRole.MANAGER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="only an admin or manager may change an alert's severity or message",
        )

    if payload.status is not None:
        alert.status = payload.status
    if payload.severity is not None:
        alert.severity = payload.severity
    if payload.message is not None:
        alert.message = payload.message

    db.commit()
    db.refresh(alert)
    return alert
