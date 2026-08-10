"""Recording stock verifications and flagging disagreements.

Posting a check compares the count against current stock, stores both,
and raises an alert when they differ by enough to matter. It never
changes stock — see the model docstring for why.
"""

import datetime
import decimal
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.quantity import ZERO, format_quantity
from app.features.alerts.models import Alert, AlertSeverity, AlertStatus
from app.features.auth.dependencies import get_current_user
from app.features.inventory.models import Stock
from app.features.inventory.schemas import StockCheckCreate, StockCheckRead
from app.features.inventory.stock_check_models import StockCheck
from app.features.inventory.service import resolve_location
from app.features.machines.models import Machine
from app.features.users.models import User

router = APIRouter(prefix="/stock-checks", tags=["inventory"])

DEFAULT_LIMIT = 200
MAX_LIMIT = 2000

DISCREPANCY_ALERT_TYPE = "stock_discrepancy"

# A count that is off by one on a busy shelf is noise; a shelf that is
# half empty when the system says it is full is not. Both an absolute
# floor and a share of expected must be exceeded, so neither a small
# absolute miss nor a large relative miss on a nearly-empty position
# raises an alert on its own.
#
# Decimal, not float, so the comparison never mixes the two: a shelf of
# 12.4 kg is compared against thresholds in the same arithmetic the
# quantity itself uses.
MIN_ABSOLUTE_DISCREPANCY = decimal.Decimal("2")
MIN_RELATIVE_DISCREPANCY = decimal.Decimal("0.10")
CRITICAL_RELATIVE_DISCREPANCY = decimal.Decimal("0.30")


def _is_significant(
    discrepancy: decimal.Decimal, expected: decimal.Decimal
) -> bool:
    if abs(discrepancy) < MIN_ABSOLUTE_DISCREPANCY:
        return False
    if expected == ZERO:
        # Nothing expected but something counted: any real count matters.
        return True
    return abs(discrepancy) / expected >= MIN_RELATIVE_DISCREPANCY


def _severity(
    discrepancy: decimal.Decimal, expected: decimal.Decimal
) -> AlertSeverity:
    if expected == ZERO:
        return AlertSeverity.WARNING
    share = abs(discrepancy) / expected
    return (
        AlertSeverity.CRITICAL
        if share >= CRITICAL_RELATIVE_DISCREPANCY
        else AlertSeverity.WARNING
    )


@router.post("", response_model=StockCheckRead, status_code=201)
def create_stock_check(
    payload: StockCheckCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StockCheck:
    """Record a count and compare it with what the system believes.

    Open to any role: counting a shelf is floor work, and a camera
    reports through whatever account it is given.
    """
    machine = (
        db.query(Machine)
        .filter(Machine.id == payload.machine_id, Machine.tenant_id == user.tenant_id)
        .first()
    )
    if machine is None:
        raise HTTPException(status_code=404, detail="machine not found")

    resolve_location(
        db,
        user.tenant_id,
        machine_id=payload.machine_id,
        position_id=payload.storage_position_id,
        product_id=payload.product_id,
        batch_id=None,
    )

    # Summed across batches: a camera sees units on a shelf, not lots.
    expected = sum(
        (
            row.quantity
            for row in db.query(Stock).filter(
                Stock.tenant_id == user.tenant_id,
                Stock.storage_position_id == payload.storage_position_id,
                Stock.product_id == payload.product_id,
            )
        ),
        ZERO,
    )

    check = StockCheck(
        tenant_id=user.tenant_id,
        machine_id=payload.machine_id,
        storage_position_id=payload.storage_position_id,
        product_id=payload.product_id,
        source=payload.source,
        counted_units=payload.counted_units,
        expected_units=expected,
        confidence=payload.confidence,
        checked_at=payload.checked_at
        or datetime.datetime.now(datetime.timezone.utc),
    )
    db.add(check)

    discrepancy = payload.counted_units - expected
    if _is_significant(discrepancy, expected):
        direction = "missing" if discrepancy < ZERO else "unexpected extra"
        db.add(
            Alert(
                tenant_id=user.tenant_id,
                machine_id=payload.machine_id,
                alert_type=DISCREPANCY_ALERT_TYPE,
                severity=_severity(discrepancy, expected),
                message=(
                    f"{machine.name}: {format_quantity(abs(discrepancy))} units "
                    f"{direction} — {payload.source.value} count says "
                    f"{format_quantity(payload.counted_units)}, "
                    f"records say {format_quantity(expected)}"
                ),
                status=AlertStatus.OPEN,
            )
        )

    db.commit()
    db.refresh(check)
    return check


@router.get("", response_model=list[StockCheckRead])
def list_stock_checks(
    machine_id: uuid.UUID | None = None,
    storage_position_id: uuid.UUID | None = None,
    product_id: uuid.UUID | None = None,
    only_discrepancies: bool = Query(
        default=False, description="Only checks where the count disagreed."
    ),
    limit: int = Query(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[StockCheck]:
    query = db.query(StockCheck).filter(StockCheck.tenant_id == user.tenant_id)
    if machine_id is not None:
        query = query.filter(StockCheck.machine_id == machine_id)
    if storage_position_id is not None:
        query = query.filter(StockCheck.storage_position_id == storage_position_id)
    if product_id is not None:
        query = query.filter(StockCheck.product_id == product_id)
    if only_discrepancies:
        query = query.filter(StockCheck.counted_units != StockCheck.expected_units)
    return query.order_by(StockCheck.checked_at.desc()).limit(limit).all()
