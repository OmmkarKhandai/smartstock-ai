"""What the tenant sold, one calendar day at a time.

M12 step 3. Steps 1 and 2 put a price in the catalogue and a snapshot of
it on every sale; this is the first thing that adds them up.

Three decisions are worth stating, because each one is the kind that is
cheap now and expensive to reverse later:

**A day it cannot total honestly gets no total.** SQL's `sum()` skips
NULLs, so a day with nine priced sales and one unpriced one would happily
report the nine as if that were the day's takings — a number that looks
complete, reconciles against nothing, and gives no hint that it is short.
So `takings` is NULL whenever `unpriced_sales` is above zero, and the
count and units of those sales are returned alongside so the caller can
say *why*. Zero is left alone: a free item is a real price.

**Days are UTC calendar days, and quiet days are still returned.**
`occurred_at` is stored as naive UTC, so a day is a plain `date_trunc`
with no timezone conversion. Every day in the window comes back even if
nothing sold, because an absent row and a zero row are different claims
and the caller cannot tell them apart from a gap in a list. Presenting
these in a shopkeeper's own timezone is a real question, and it belongs
with a `tenants.timezone` column rather than a guess made per request.

**Aggregation happens in Postgres.** A year of sales for a busy shop is
far more rows than a report needs to move into Python to add up.
"""

import datetime
import decimal
import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.money import DECIMAL_PLACES
from app.features.auth.dependencies import get_current_user
from app.features.inventory.models import Transaction, TransactionType
from app.features.inventory.schemas import DailyTakingsRead
from app.features.tenants.models import Tenant
from app.features.users.models import User

router = APIRouter(tags=["inventory"])

DEFAULT_DAYS = 7
# A year. Same reasoning as the ledger's own limit: this reads a table
# that only grows, so no request may ask for all of it.
MAX_DAYS = 366

# Money is rounded once, on the day's total, and never per line. Rounding
# each line first and then summing lets a half-paise error per sale
# accumulate into a figure that disagrees with the shop's own till.
CENT = decimal.Decimal(1).scaleb(-DECIMAL_PLACES)


@router.get("/takings/daily", response_model=list[DailyTakingsRead])
def daily_takings(
    days: int = Query(default=DEFAULT_DAYS, ge=1, le=MAX_DAYS),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[DailyTakingsRead]:
    """Sales totals per UTC calendar day, most recent day first.

    Open to STAFF, like every other read in the tenant. Someone running
    the counter can already see each sale in the ledger; adding them up
    reveals nothing the ledger does not.
    """
    currency = db.query(Tenant.currency).filter(Tenant.id == user.tenant_id).scalar()

    today = datetime.datetime.now(datetime.timezone.utc).date()
    first_day = today - datetime.timedelta(days=days - 1)
    # Naive bounds, because occurred_at is a naive UTC column. Comparing
    # it against an aware datetime would make Postgres apply the server's
    # own timezone and quietly shift the window.
    window_start = datetime.datetime.combine(first_day, datetime.time.min)
    window_end = datetime.datetime.combine(
        today + datetime.timedelta(days=1), datetime.time.min
    )

    day = func.date_trunc("day", Transaction.occurred_at).label("day")
    unpriced = Transaction.unit_price.is_(None)
    # Sale quantities are negative — they are signed deltas, which is what
    # keeps a stock level equal to the sum of its own transactions. A
    # report about selling wants the magnitude, hence the negation here.
    sold = -Transaction.quantity

    rows = (
        db.query(
            day,
            func.count().label("sale_count"),
            func.sum(sold).label("units_sold"),
            func.sum(case((unpriced, 1), else_=0)).label("unpriced_sales"),
            func.sum(case((unpriced, sold), else_=0)).label("unpriced_units"),
            func.coalesce(func.sum(sold * Transaction.unit_price), 0).label("priced"),
        )
        .filter(
            Transaction.tenant_id == user.tenant_id,
            Transaction.type == TransactionType.SALE,
            Transaction.occurred_at >= window_start,
            Transaction.occurred_at < window_end,
        )
        .group_by(day)
        .all()
    )
    by_date = {row.day.date(): row for row in rows}

    report = []
    for offset in range(days):
        date = today - datetime.timedelta(days=offset)
        row = by_date.get(date)
        if row is None:
            report.append(
                DailyTakingsRead(
                    date=date,
                    currency=currency,
                    sale_count=0,
                    units_sold=decimal.Decimal(0),
                    # Nothing sold is nothing taken. This is the one empty
                    # day that is genuinely complete, not unknown.
                    takings=decimal.Decimal(0),
                    unpriced_sales=0,
                    unpriced_units=decimal.Decimal(0),
                )
            )
            continue

        complete = row.unpriced_sales == 0
        report.append(
            DailyTakingsRead(
                date=date,
                currency=currency,
                sale_count=row.sale_count,
                units_sold=row.units_sold,
                takings=row.priced.quantize(CENT, rounding=decimal.ROUND_HALF_UP)
                if complete
                else None,
                unpriced_sales=row.unpriced_sales,
                unpriced_units=row.unpriced_units,
            )
        )
    return report
