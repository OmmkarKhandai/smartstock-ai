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

**Days are the tenant's own calendar days, and quiet days are still
returned.** They were UTC days until M15 step 2, which for a shop in
India cut the day at 05:30 local — the last two hours of Monday's trade
landed on Tuesday and no total ever matched the till. `occurred_at` is
stored as naive UTC, so both the window bounds and the grouping convert
through `tenants.timezone`; a tenant that never sets one still gets UTC,
so the change moved nothing for anyone who had not asked it to.

Every day in the window comes back even if nothing sold, because an
absent row and a zero row are different claims and the caller cannot
tell them apart from a gap in a list.

**Aggregation happens in Postgres.** A year of sales for a busy shop is
far more rows than a report needs to move into Python to add up.
"""

import datetime
import decimal
import uuid
from zoneinfo import ZoneInfo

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


def _local_midnight_as_utc(day: datetime.date, zone: str) -> datetime.datetime:
    """Midnight on `day` in `zone`, expressed as naive UTC.

    `occurred_at` is a naive UTC column, so the window bounds have to be
    naive UTC too. Building them from a local date means going through an
    aware datetime and dropping the tzinfo at the end — the same
    convert-then-strip the revocation service does, and for the same
    reason: the comparison must not depend on the database server's own
    timezone setting.
    """
    local = datetime.datetime.combine(day, datetime.time.min, tzinfo=ZoneInfo(zone))
    return local.astimezone(datetime.timezone.utc).replace(tzinfo=None)


@router.get("/takings/daily", response_model=list[DailyTakingsRead])
def daily_takings(
    days: int = Query(default=DEFAULT_DAYS, ge=1, le=MAX_DAYS),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[DailyTakingsRead]:
    """Sales totals per calendar day in the tenant's timezone, newest first.

    Open to STAFF, like every other read in the tenant. Someone running
    the counter can already see each sale in the ledger; adding them up
    reveals nothing the ledger does not.

    **Days are the shop's own days** as of M15 step 2. Until then they
    were UTC days, which for a kirana shop in India cut the day at half
    past five in the morning — so the last two hours of Monday's trade
    appeared on Tuesday, and no total ever matched the till. A tenant
    that has not set a timezone still gets UTC, so nothing moved for
    anyone who had not asked it to.
    """
    tenant = (
        db.query(Tenant.currency, Tenant.timezone)
        .filter(Tenant.id == user.tenant_id)
        .one()
    )
    currency, zone = tenant.currency, tenant.timezone

    today = datetime.datetime.now(ZoneInfo(zone)).date()
    first_day = today - datetime.timedelta(days=days - 1)
    # The window is built in the tenant's zone and then converted back to
    # UTC, because `occurred_at` is a naive UTC column. Midnight local is
    # not midnight UTC, and comparing against local-midnight-as-naive
    # would slide the whole window by the offset.
    window_start = _local_midnight_as_utc(first_day, zone)
    window_end = _local_midnight_as_utc(today + datetime.timedelta(days=1), zone)

    # Postgres does the same conversion for the grouping: label the naive
    # column as UTC, convert to the tenant's zone, then truncate. Doing
    # it here rather than in Python keeps a year of sales in the database
    # instead of moving them across the wire to be bucketed.
    local_occurred_at = func.timezone(zone, func.timezone("UTC", Transaction.occurred_at))
    day = func.date_trunc("day", local_occurred_at).label("day")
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
