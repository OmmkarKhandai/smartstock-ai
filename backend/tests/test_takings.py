"""Tests for priced sales and the daily takings report (M12 steps 2-3).

Two themes run through these, and they are the same theme twice:

**A sale remembers its own price.** The catalogue price moves; what a
sale was worth does not. Anything that lets today's price reach back into
last week's ledger is a bug here.

**A total that cannot be trusted is not reported.** An unpriced sale
makes a day's takings unknowable, and the report says so rather than
returning the priced part of it, which would look exactly like a complete
figure while being short.
"""

import datetime
import json
from decimal import Decimal


def _decimals(response):
    """Parse a response with Decimal instead of float.

    Money crosses the API as a JSON number, so reading it back with
    `float` would reintroduce the very imprecision the column exists to
    avoid — and these tests are entirely about exact amounts.
    """
    return json.loads(response.text, parse_float=Decimal)


def _priced_product(client, depot, sku, price):
    return client.post(
        "/products",
        json={"sku": sku, "name": sku, "sale_price": price},
        headers=depot["headers"],
    ).json()["id"]


def _post(client, depot, type_, quantity, product, occurred_at=None, who=None):
    payload = {
        "machine_id": depot["machine_id"],
        "storage_position_id": depot["shelf"],
        "product_id": product,
        "type": type_,
        "quantity": quantity,
    }
    if occurred_at is not None:
        payload["occurred_at"] = occurred_at.isoformat()
    return client.post("/transactions", json=payload, headers=who or depot["headers"])


def _stocked(client, depot, sku="RICE-25", price=58.50, quantity=1000):
    """A priced product with enough on the shelf to sell from."""
    product = _priced_product(client, depot, sku, price)
    _post(client, depot, "restock", quantity, product)
    return product


def _at(days_ago, hour=12):
    """A naive UTC instant on a given past day, safely inside it."""
    day = datetime.datetime.now(datetime.timezone.utc).date() - datetime.timedelta(
        days=days_ago
    )
    return datetime.datetime.combine(day, datetime.time(hour, 0))


def _takings(client, depot, days=7, who=None):
    return client.get(
        "/takings/daily", params={"days": days}, headers=who or depot["headers"]
    )


# --- step 2: the sale remembers the price -------------------------------


def test_a_sale_captures_the_price_that_applied(client, depot):
    product = _stocked(client, depot)

    sale = _post(client, depot, "sale", -2, product)

    assert sale.status_code == 201, sale.text
    assert _decimals(sale)["unit_price"] == Decimal("58.5")


def test_repricing_does_not_rewrite_a_completed_sale(client, depot):
    product = _stocked(client, depot)
    sale = _post(client, depot, "sale", -2, product).json()

    client.patch(
        f"/products/{product}",
        json={"sale_price": 99.00},
        headers=depot["headers"],
    )

    ledger = client.get(
        "/transactions", params={"product_id": product}, headers=depot["headers"]
    )
    recorded = next(row for row in _decimals(ledger) if row["id"] == sale["id"])
    assert recorded["unit_price"] == Decimal("58.5")


def test_an_unpriced_product_records_an_unpriced_sale_not_a_free_one(client, depot):
    # The depot fixture's own product has never been priced.
    _post(client, depot, "restock", 10, depot["product_id"])

    sale = _post(client, depot, "sale", -2, depot["product_id"])

    assert sale.json()["unit_price"] is None


def test_a_restock_carries_no_customer_price(client, depot):
    product = _priced_product(client, depot, "RICE-25", 58.50)

    restock = _post(client, depot, "restock", 10, product)

    # What a restock cost is the supplier invoice, and that lives on the
    # batch. The shelf price says nothing about it.
    assert restock.json()["unit_price"] is None


def test_an_adjustment_carries_no_price(client, depot):
    product = _stocked(client, depot)

    correction = _post(client, depot, "adjustment", -1, product)

    assert correction.json()["unit_price"] is None


def test_a_zero_price_is_kept_as_a_real_price(client, depot):
    product = _stocked(client, depot, sku="SAMPLE", price=0)

    sale = _post(client, depot, "sale", -1, product)

    # Zero and NULL are different facts: a free sample was priced, and
    # priced at nothing. Collapsing them makes the free one unsayable.
    assert _decimals(sale)["unit_price"] == Decimal("0")


# --- step 3: the daily report -------------------------------------------


def test_a_day_of_priced_sales_totals_up(client, depot):
    product = _stocked(client, depot)
    _post(client, depot, "sale", -2, product, occurred_at=_at(1))
    _post(client, depot, "sale", -3, product, occurred_at=_at(1))

    yesterday = _decimals(_takings(client, depot))[1]

    assert yesterday["sale_count"] == 2
    assert yesterday["units_sold"] == Decimal("5")
    assert yesterday["takings"] == Decimal("292.5")  # 5 x 58.50
    assert yesterday["unpriced_sales"] == 0


def test_one_unpriced_sale_withholds_the_whole_day(client, depot):
    priced = _stocked(client, depot)
    _post(client, depot, "restock", 10, depot["product_id"])
    _post(client, depot, "sale", -2, priced, occurred_at=_at(1))
    _post(client, depot, "sale", -4, depot["product_id"], occurred_at=_at(1))

    yesterday = _decimals(_takings(client, depot))[1]

    # 117.00 of priced sales did happen, and reporting it would look like
    # the day's takings while omitting four units nobody priced.
    assert yesterday["takings"] is None
    assert yesterday["sale_count"] == 2
    assert yesterday["unpriced_sales"] == 1
    assert yesterday["unpriced_units"] == Decimal("4")


def test_a_free_sample_leaves_the_day_complete(client, depot):
    paid = _stocked(client, depot)
    free = _stocked(client, depot, sku="SAMPLE", price=0)
    _post(client, depot, "sale", -1, paid, occurred_at=_at(1))
    _post(client, depot, "sale", -1, free, occurred_at=_at(1))

    yesterday = _decimals(_takings(client, depot))[1]

    assert yesterday["takings"] == Decimal("58.5")
    assert yesterday["unpriced_sales"] == 0


def test_a_quiet_day_reports_zero_rather_than_vanishing(client, depot):
    product = _stocked(client, depot)
    _post(client, depot, "sale", -1, product, occurred_at=_at(2))

    report = _decimals(_takings(client, depot))
    yesterday = report[1]

    # A missing row and a zero row are different claims, and a caller
    # cannot tell a quiet Tuesday from a gap in the data.
    assert yesterday["sale_count"] == 0
    assert yesterday["takings"] == Decimal("0")


def test_the_window_is_whole_and_newest_first(client, depot):
    report = _takings(client, depot, days=7).json()

    today = datetime.datetime.now(datetime.timezone.utc).date()
    assert [row["date"] for row in report] == [
        (today - datetime.timedelta(days=n)).isoformat() for n in range(7)
    ]


def test_sales_older_than_the_window_are_left_out(client, depot):
    product = _stocked(client, depot)
    _post(client, depot, "sale", -5, product, occurred_at=_at(10))

    report = _decimals(_takings(client, depot, days=7))

    assert all(row["sale_count"] == 0 for row in report)


def test_the_day_total_is_rounded_once_not_per_sale(client, depot):
    product = _stocked(client, depot, sku="DAL-1KG", price=3.33)
    for _ in range(3):
        _post(client, depot, "sale", -1.005, product, occurred_at=_at(1))

    yesterday = _decimals(_takings(client, depot))[1]

    # 1.005 x 3.33 is 3.34665 a sale. Rounded per sale that is 3.35 each
    # and 10.05 for the day; rounded once it is 10.04. The half-paise has
    # to be dropped at the end or the report disagrees with the till.
    assert yesterday["takings"] == Decimal("10.04")


def test_the_report_carries_the_tenant_currency(client, depot):
    client.patch("/tenants/me", json={"currency": "GBP"}, headers=depot["headers"])

    assert _takings(client, depot).json()[0]["currency"] == "GBP"


def test_another_tenants_sales_are_not_counted(client, depot, make_tenant):
    product = _stocked(client, depot)
    _post(client, depot, "sale", -4, product, occurred_at=_at(1))

    stranger = make_tenant(name="Rival Retail")
    report = _decimals(_takings(client, {"headers": stranger["headers"]}))

    assert all(row["sale_count"] == 0 for row in report)


def test_staff_may_read_the_takings(client, depot):
    staff = depot["add_user"]("staff")

    assert _takings(client, depot, who=staff["headers"]).status_code == 200


def test_the_window_is_bounded(client, depot):
    assert _takings(client, depot, days=0).status_code == 422
    assert _takings(client, depot, days=367).status_code == 422
    assert _takings(client, depot, days=366).status_code == 200


def test_takings_need_a_login(client):
    assert client.get("/takings/daily").status_code == 401
