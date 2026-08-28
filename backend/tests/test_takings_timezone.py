"""Takings in the tenant's own timezone (M15 step 2).

Days used to be UTC calendar days. For a shop in India that cuts the day
at 05:30 local, so the last two hours of Monday's trade were reported on
Tuesday and no total ever matched the till.

The case that matters is a sale in the gap: an instant that is one date
in UTC and the day before in the shop's zone. Under the old behaviour it
landed on the wrong day, and every test here would have passed anyway if
it only checked totals — so these check *which day* the money is on.
"""

import datetime
import json
from decimal import Decimal
from zoneinfo import ZoneInfo

KOLKATA = "Asia/Kolkata"  # +05:30, and no daylight saving
CHICAGO = "America/Chicago"  # observes DST, so offsets differ by season


def _decimals(response):
    return json.loads(response.text, parse_float=Decimal)


def _set_timezone(client, depot, zone):
    response = client.patch(
        "/tenants/me", json={"timezone": zone}, headers=depot["headers"]
    )
    assert response.status_code == 200, response.text
    return response


def _priced_product(client, depot, sku, price):
    return client.post(
        "/products",
        json={"sku": sku, "name": sku, "sale_price": price},
        headers=depot["headers"],
    ).json()["id"]


def _post(client, depot, type_, quantity, product, occurred_at=None):
    payload = {
        "machine_id": depot["machine_id"],
        "storage_position_id": depot["shelf"],
        "product_id": product,
        "type": type_,
        "quantity": quantity,
    }
    if occurred_at is not None:
        payload["occurred_at"] = occurred_at.isoformat()
    return client.post("/transactions", json=payload, headers=depot["headers"])


def _stocked(client, depot, sku="TZ-RICE", price=10.00, quantity=500):
    product = _priced_product(client, depot, sku, price)
    _post(client, depot, "restock", quantity, product)
    return product


def _takings(client, depot, days=7):
    response = client.get(
        f"/takings/daily?days={days}", headers=depot["headers"]
    )
    assert response.status_code == 200, response.text
    return {row["date"]: row for row in _decimals(response)}


# --- the column itself ---------------------------------------------------


def test_a_tenant_defaults_to_utc(client, depot):
    """Exactly what the report did before this column existed, so
    adding it moved nothing for anyone."""
    tenant = client.get("/tenants/me", headers=depot["headers"]).json()

    assert tenant["timezone"] == "UTC"


def test_a_real_zone_is_accepted(client, depot):
    _set_timezone(client, depot, KOLKATA)

    assert client.get("/tenants/me", headers=depot["headers"]).json()["timezone"] == (
        KOLKATA
    )


def test_an_unknown_zone_is_refused(client, depot):
    """Rejected at the edge, not left to Postgres. An unknown name only
    fails when the report runs AT TIME ZONE on it — far from the request
    that caused it, and for everyone in the tenant."""

    response = client.patch(
        "/tenants/me", json={"timezone": "Mars/Olympus_Mons"}, headers=depot["headers"]
    )

    assert response.status_code == 422


def test_an_offset_is_not_a_timezone(client, depot):
    """An offset is a fact about one instant, not a place. Accepting
    "+05:30" would be wrong twice a year anywhere with daylight saving."""

    assert client.patch(
        "/tenants/me", json={"timezone": "+05:30"}, headers=depot["headers"]
    ).status_code == 422


def test_changing_the_timezone_needs_an_admin(client, depot):
    """It changes a number every person in the tenant reads."""
    staff = depot["add_user"]("staff")

    assert client.patch(
        "/tenants/me", json={"timezone": KOLKATA}, headers=staff["headers"]
    ).status_code == 403


# --- which day the money lands on ---------------------------------------


def test_a_sale_in_the_offset_gap_counts_as_the_local_day(client, depot):
    """The whole point of the change.

    20:00 UTC is 01:30 the NEXT day in Kolkata. Under UTC days this sale
    was reported on the earlier date; the shop that made it had already
    closed and counted its till hours before.
    """
    _set_timezone(client, depot, KOLKATA)
    product = _stocked(client, depot)

    # Pick a moment two days back so "today" cannot interfere, at 20:00
    # UTC — which is 01:30 the following morning in Kolkata.
    utc_day = datetime.datetime.now(datetime.timezone.utc).date() - datetime.timedelta(
        days=2
    )
    moment = datetime.datetime.combine(utc_day, datetime.time(20, 0))
    _post(client, depot, "sale", -3, product, occurred_at=moment)

    local_day = (
        moment.replace(tzinfo=datetime.timezone.utc).astimezone(ZoneInfo(KOLKATA)).date()
    )
    assert local_day == utc_day + datetime.timedelta(days=1), "test premise"

    rows = _takings(client, depot)

    assert rows[local_day.isoformat()]["sale_count"] == 1
    assert rows[local_day.isoformat()]["takings"] == Decimal("30.00")
    # And emphatically not on the UTC date.
    assert rows[utc_day.isoformat()]["sale_count"] == 0


def test_the_same_sale_lands_on_the_utc_day_for_a_utc_tenant(client, depot):
    """The mirror of the test above, proving it is the timezone doing
    the work and not something about the timestamp."""
    product = _stocked(client, depot)

    utc_day = datetime.datetime.now(datetime.timezone.utc).date() - datetime.timedelta(
        days=2
    )
    moment = datetime.datetime.combine(utc_day, datetime.time(20, 0))
    _post(client, depot, "sale", -3, product, occurred_at=moment)

    rows = _takings(client, depot)

    assert rows[utc_day.isoformat()]["sale_count"] == 1
    assert rows[utc_day.isoformat()]["takings"] == Decimal("30.00")


def test_two_sales_either_side_of_local_midnight_split_across_days(client, depot):
    """18:00 and 19:00 UTC are 23:30 and 00:30 in Kolkata — the same UTC
    date, two different local days. A report that grouped in UTC would
    put both on one day and total them together."""
    _set_timezone(client, depot, KOLKATA)
    product = _stocked(client, depot)

    utc_day = datetime.datetime.now(datetime.timezone.utc).date() - datetime.timedelta(
        days=3
    )
    before = datetime.datetime.combine(utc_day, datetime.time(18, 0))  # 23:30 local
    after = datetime.datetime.combine(utc_day, datetime.time(19, 0))  # 00:30 next local

    _post(client, depot, "sale", -1, product, occurred_at=before)
    _post(client, depot, "sale", -2, product, occurred_at=after)

    rows = _takings(client, depot)
    first_local = utc_day
    second_local = utc_day + datetime.timedelta(days=1)

    assert rows[first_local.isoformat()]["sale_count"] == 1
    assert rows[first_local.isoformat()]["takings"] == Decimal("10.00")
    assert rows[second_local.isoformat()]["sale_count"] == 1
    assert rows[second_local.isoformat()]["takings"] == Decimal("20.00")


def test_the_report_is_dated_in_the_tenants_zone(client, depot):
    """The newest row is the shop's today, which in Kolkata can already
    be tomorrow by UTC's reckoning."""
    _set_timezone(client, depot, KOLKATA)

    rows = _takings(client, depot, days=1)
    local_today = datetime.datetime.now(ZoneInfo(KOLKATA)).date()

    assert list(rows) == [local_today.isoformat()]


def test_a_zone_with_daylight_saving_is_accepted(client, depot):
    """Chicago's offset differs by season, which is exactly why the
    column holds a name and not an offset."""
    _set_timezone(client, depot, CHICAGO)
    product = _stocked(client, depot)

    utc_day = datetime.datetime.now(datetime.timezone.utc).date() - datetime.timedelta(
        days=2
    )
    # 03:00 UTC is the previous evening in Chicago in either season.
    moment = datetime.datetime.combine(utc_day, datetime.time(3, 0))
    _post(client, depot, "sale", -4, product, occurred_at=moment)

    local_day = (
        moment.replace(tzinfo=datetime.timezone.utc).astimezone(ZoneInfo(CHICAGO)).date()
    )
    rows = _takings(client, depot)

    assert rows[local_day.isoformat()]["sale_count"] == 1
    assert rows[local_day.isoformat()]["takings"] == Decimal("40.00")


def test_one_tenants_zone_does_not_move_anothers_days(client, depot, make_tenant):
    """Tenant isolation, applied to a setting rather than to rows.

    `depot` moves to Kolkata; a second tenant is left on UTC. The same
    instant has to land on different days for the two of them, which is
    only true if the zone is read per tenant rather than once per
    process.
    """
    other = make_tenant(name="UTC Shop")
    _set_timezone(client, depot, KOLKATA)

    utc_day = datetime.datetime.now(datetime.timezone.utc).date() - datetime.timedelta(
        days=2
    )
    moment = datetime.datetime.combine(utc_day, datetime.time(20, 0))

    product = _stocked(client, depot)
    _post(client, depot, "sale", -1, product, occurred_at=moment)

    kolkata_rows = _takings(client, depot)
    utc_rows = _takings(client, other)

    # The Kolkata tenant's sale moved to the next local day...
    assert kolkata_rows[(utc_day + datetime.timedelta(days=1)).isoformat()][
        "sale_count"
    ] == 1
    assert kolkata_rows[utc_day.isoformat()]["sale_count"] == 0

    # ...while the UTC tenant is untouched by that setting, and still
    # reports its own days in UTC.
    assert client.get("/tenants/me", headers=other["headers"]).json()["timezone"] == (
        "UTC"
    )
    utc_today = datetime.datetime.now(datetime.timezone.utc).date()
    assert max(utc_rows) == utc_today.isoformat()
