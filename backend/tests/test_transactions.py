"""Tests for the transaction ledger and the stock levels it drives."""


def test_restock_raises_the_stock_level(client, depot):
    response = depot["transact"]("restock", 20, depot["shelf"])

    assert response.status_code == 201
    assert response.json()["quantity"] == 20
    assert depot["stock_at"](depot["shelf"]) == 20


def test_sale_lowers_the_stock_level(client, depot):
    depot["transact"]("restock", 20, depot["shelf"])

    depot["transact"]("sale", -3, depot["shelf"])

    assert depot["stock_at"](depot["shelf"]) == 17


def test_stock_level_equals_the_sum_of_its_transactions(client, depot):
    """The invariant the whole design rests on."""
    for type_, quantity in [
        ("restock", 20),
        ("sale", -3),
        ("restock", 5),
        ("sale", -2),
        ("adjustment", -1),
    ]:
        depot["transact"](type_, quantity, depot["shelf"])

    ledger = client.get(
        "/transactions",
        params={"storage_position_id": depot["shelf"]},
        headers=depot["headers"],
    ).json()

    assert sum(t["quantity"] for t in ledger) == depot["stock_at"](depot["shelf"]) == 19


def test_selling_more_than_is_there_is_refused(client, depot):
    depot["transact"]("restock", 5, depot["shelf"])

    response = depot["transact"]("sale", -6, depot["shelf"])

    assert response.status_code == 409
    assert "insufficient stock" in response.json()["detail"]
    # And the level is untouched — the whole request rolled back.
    assert depot["stock_at"](depot["shelf"]) == 5


def test_a_refused_sale_writes_no_ledger_row(client, depot):
    depot["transact"]("restock", 5, depot["shelf"])
    depot["transact"]("sale", -6, depot["shelf"])

    ledger = client.get(
        "/transactions",
        params={"storage_position_id": depot["shelf"]},
        headers=depot["headers"],
    ).json()

    assert [t["type"] for t in ledger] == ["restock"]


def test_a_restock_must_be_positive(client, depot):
    response = depot["transact"]("restock", -5, depot["shelf"])

    assert response.status_code == 400
    assert "positive" in response.json()["detail"]


def test_a_sale_must_be_negative(client, depot):
    """The easiest way to corrupt the ledger, refused outright."""
    depot["transact"]("restock", 20, depot["shelf"])

    response = depot["transact"]("sale", 3, depot["shelf"])

    assert response.status_code == 400
    assert "negative" in response.json()["detail"]
    assert depot["stock_at"](depot["shelf"]) == 20


def test_an_adjustment_may_go_either_way(client, depot):
    depot["transact"]("restock", 10, depot["shelf"])

    assert depot["transact"]("adjustment", -2, depot["shelf"]).status_code == 201
    assert depot["transact"]("adjustment", 3, depot["shelf"]).status_code == 201
    assert depot["stock_at"](depot["shelf"]) == 11


def test_an_adjustment_of_zero_is_refused(client, depot):
    response = depot["transact"]("adjustment", 0, depot["shelf"])

    assert response.status_code == 400


def test_batches_are_tracked_separately_at_one_position(client, depot):
    early = depot["add_batch"](depot["product_id"], "EARLY", "2026-09-01")
    late = depot["add_batch"](depot["product_id"], "LATE", "2028-01-01")

    depot["transact"]("restock", 6, depot["shelf"], batch=early)
    depot["transact"]("restock", 4, depot["shelf"], batch=late)

    rows = client.get(
        "/stock",
        params={"storage_position_id": depot["shelf"]},
        headers=depot["headers"],
    ).json()

    assert len(rows) == 2
    assert sorted(r["quantity"] for r in rows) == [4, 6]


def test_selling_from_one_batch_leaves_the_other_alone(client, depot):
    early = depot["add_batch"](depot["product_id"], "EARLY", "2026-09-01")
    late = depot["add_batch"](depot["product_id"], "LATE", "2028-01-01")
    depot["transact"]("restock", 6, depot["shelf"], batch=early)
    depot["transact"]("restock", 4, depot["shelf"], batch=late)

    depot["transact"]("sale", -5, depot["shelf"], batch=early)

    rows = {
        r["batch_id"]: r["quantity"]
        for r in client.get(
            "/stock",
            params={"storage_position_id": depot["shelf"]},
            headers=depot["headers"],
        ).json()
    }
    assert rows[early] == 1
    assert rows[late] == 4


def test_restocking_twice_updates_one_row_rather_than_adding_another(client, depot):
    depot["transact"]("restock", 5, depot["shelf"])
    depot["transact"]("restock", 7, depot["shelf"])

    rows = client.get(
        "/stock",
        params={"storage_position_id": depot["shelf"]},
        headers=depot["headers"],
    ).json()

    assert len(rows) == 1
    assert rows[0]["quantity"] == 12


def test_emptied_rows_are_hidden_unless_asked_for(client, depot):
    depot["transact"]("restock", 5, depot["shelf"])
    depot["transact"]("sale", -5, depot["shelf"])

    default = client.get(
        "/stock",
        params={"storage_position_id": depot["shelf"]},
        headers=depot["headers"],
    ).json()
    with_empty = client.get(
        "/stock",
        params={"storage_position_id": depot["shelf"], "include_empty": True},
        headers=depot["headers"],
    ).json()

    assert default == []
    assert len(with_empty) == 1 and with_empty[0]["quantity"] == 0


def test_position_on_a_different_machine_is_rejected(client, depot):
    other_machine = client.post(
        "/machines",
        json={"site_id": depot["site_id"], "type": "vending_machine", "name": "VM-1"},
        headers=depot["headers"],
    ).json()["id"]

    response = depot["transact"]("restock", 5, depot["shelf"], machine=other_machine)

    assert response.status_code == 400
    assert "different machine" in response.json()["detail"]


def test_batch_of_a_different_product_is_rejected(client, depot):
    other_product = depot["add_product"]("WATER-500")
    other_batch = depot["add_batch"](other_product, "W-LOT", None)

    response = depot["transact"]("restock", 5, depot["shelf"], batch=other_batch)

    assert response.status_code == 400
    assert "different product" in response.json()["detail"]


def test_another_tenants_product_is_rejected(client, make_tenant, depot):
    other = make_tenant("Beta Vending")
    foreign_product = client.post(
        "/products", json={"sku": "THEIRS", "name": "Theirs"}, headers=other["headers"]
    ).json()["id"]

    response = depot["transact"]("restock", 5, depot["shelf"], product=foreign_product)

    assert response.status_code == 404


def test_stock_of_another_tenant_is_invisible(client, make_tenant, depot):
    other = make_tenant("Beta Vending")
    depot["transact"]("restock", 5, depot["shelf"])

    assert client.get("/stock", headers=other["headers"]).json() == []
    assert client.get("/transactions", headers=other["headers"]).json() == []


def test_staff_may_record_sales_and_restocks(client, depot):
    """Recording what happened at a machine is exactly a staff member's job."""
    staff = depot["add_user"]("staff")

    assert depot["transact"]("restock", 10, depot["shelf"], who=staff["headers"]).status_code == 201
    assert depot["transact"]("sale", -2, depot["shelf"], who=staff["headers"]).status_code == 201


def test_staff_may_not_record_adjustments(client, depot):
    """An adjustment overrules the events and can hide shrinkage."""
    staff = depot["add_user"]("staff")
    depot["transact"]("restock", 10, depot["shelf"])

    response = depot["transact"]("adjustment", -4, depot["shelf"], who=staff["headers"])

    assert response.status_code == 403
    assert depot["stock_at"](depot["shelf"]) == 10


def test_manager_may_record_adjustments(client, depot):
    manager = depot["add_user"]("manager")
    depot["transact"]("restock", 10, depot["shelf"])

    response = depot["transact"]("adjustment", -4, depot["shelf"], who=manager["headers"])

    assert response.status_code == 201


def test_transactions_require_credentials(client, depot):
    # The depot fixture signed up, so the client is holding a session
    # cookie. Since cookie auth arrived, omitting the Authorization
    # header no longer means "anonymous" — the cookie has to go too.
    client.cookies.clear()

    assert client.get("/transactions").status_code == 401
    assert client.get("/stock").status_code == 401
    assert client.post("/transactions", json={}).status_code == 401


def test_the_ledger_cannot_be_edited_or_deleted(client, depot):
    """transactions is insert-only: corrections are new rows, never edits.

    404 rather than 405 because nothing is registered at
    /transactions/{id} at all — the path does not exist, as opposed to
    existing and refusing the method.
    """
    created = depot["transact"]("restock", 5, depot["shelf"]).json()

    assert client.patch(
        f"/transactions/{created['id']}",
        json={"quantity": 500},
        headers=depot["headers"],
    ).status_code == 404
    assert client.delete(
        f"/transactions/{created['id']}", headers=depot["headers"]
    ).status_code == 404


def _iso(**delta):
    import datetime

    return (
        datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(**delta)
    ).isoformat()


def _post(client, depot, **overrides):
    return client.post(
        "/transactions",
        json={
            "machine_id": depot["machine_id"],
            "storage_position_id": depot["shelf"],
            "product_id": depot["product_id"],
            "type": "restock",
            "quantity": 5,
            **overrides,
        },
        headers=depot["headers"],
    )


def test_occurred_at_defaults_to_now(client, depot):
    """A machine reporting live need not say when."""
    body = _post(client, depot).json()

    assert body["occurred_at"]
    # Written and occurred within moments of each other.
    assert body["occurred_at"][:13] == body["created_at"][:13]


def test_a_machine_can_report_a_sale_that_happened_earlier(client, depot):
    """An offline machine syncing later must not have its history moved.

    Without this the ledger records when the row arrived, and a whole
    day of sales lands at the moment of the sync.
    """
    yesterday = _iso(days=-1)

    body = _post(client, depot, occurred_at=yesterday).json()

    assert body["occurred_at"].startswith(yesterday[:16])
    assert body["occurred_at"] != body["created_at"]


def test_occurred_at_far_in_the_future_is_rejected(client, depot):
    assert _post(client, depot, occurred_at=_iso(hours=2)).status_code == 400


def test_a_slightly_skewed_reporting_clock_is_accepted(client, depot):
    assert _post(client, depot, occurred_at=_iso(minutes=1)).status_code == 201


def test_the_ledger_is_ordered_by_when_events_happened(client, depot):
    """Not by when rows were written — those differ for a late report."""
    _post(client, depot, quantity=1, occurred_at=_iso(days=-3))
    _post(client, depot, quantity=2, occurred_at=_iso(days=-1))
    _post(client, depot, quantity=3, occurred_at=_iso(days=-2))

    ledger = client.get("/transactions", headers=depot["headers"]).json()

    assert [t["quantity"] for t in ledger] == [2, 3, 1]


def test_the_ledger_window_filters_on_when_events_happened(client, depot):
    _post(client, depot, quantity=1, occurred_at=_iso(days=-10))
    _post(client, depot, quantity=2, occurred_at=_iso(hours=-1))

    recent = client.get(
        "/transactions", params={"since": _iso(days=-2)}, headers=depot["headers"]
    ).json()

    assert [t["quantity"] for t in recent] == [2]


def test_the_ledger_limit_is_bounded(client, depot):
    """The ledger only grows, so a read can't ask for all of it."""
    for _ in range(5):
        depot["transact"]("restock", 1, depot["shelf"])

    capped = client.get(
        "/transactions", params={"limit": 3}, headers=depot["headers"]
    ).json()

    assert len(capped) == 3
    assert client.get(
        "/transactions", params={"limit": 999_999}, headers=depot["headers"]
    ).status_code == 422


def test_the_ledger_can_be_read_in_a_time_window(client, depot):
    import datetime

    depot["transact"]("restock", 5, depot["shelf"])
    future = (
        datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=1)
    ).isoformat()
    past = (
        datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=1)
    ).isoformat()

    assert client.get(
        "/transactions", params={"since": past}, headers=depot["headers"]
    ).json()
    assert client.get(
        "/transactions", params={"since": future}, headers=depot["headers"]
    ).json() == []


def test_filter_the_ledger_by_type(client, depot):
    depot["transact"]("restock", 10, depot["shelf"])
    depot["transact"]("sale", -1, depot["shelf"])

    sales = client.get(
        "/transactions", params={"type": "sale"}, headers=depot["headers"]
    ).json()

    assert [t["type"] for t in sales] == ["sale"]


# --- who served (M13 step 3) -------------------------------------------


def test_a_sale_records_who_served_it(client, depot):
    sale = depot["transact"]("restock", 20, depot["shelf"])

    assert sale.json()["recorded_by"] == depot["admin_id"]


def test_the_name_is_resolved_so_staff_can_read_it(client, depot):
    # GET /users is admin/manager only, so the person at the counter
    # could otherwise see an id and never a name.
    body = depot["transact"]("restock", 20, depot["shelf"]).json()

    assert body["recorded_by_name"] == "Ada Admin"


def test_a_user_without_a_name_falls_back_to_their_email(client, depot):
    staff = depot["add_user"]("staff")

    body = depot["transact"]("restock", 5, depot["shelf"], who=staff["headers"]).json()

    assert body["recorded_by"] == staff["id"]
    assert body["recorded_by_name"] == staff["email"]


def test_the_recorder_comes_from_the_token_not_the_payload(client, depot):
    # An insert-only record anyone can sign with someone else's name is
    # worse than no record at all, because it looks like evidence.
    staff = depot["add_user"]("staff")

    forged = client.post(
        "/transactions",
        json={
            "machine_id": depot["machine_id"],
            "storage_position_id": depot["shelf"],
            "product_id": depot["product_id"],
            "type": "restock",
            "quantity": 4,
            "recorded_by": depot["admin_id"],
        },
        headers=staff["headers"],
    )

    assert forged.status_code == 201
    assert forged.json()["recorded_by"] == staff["id"]


def test_the_ledger_can_be_filtered_by_who_recorded_it(client, depot):
    staff = depot["add_user"]("staff")
    depot["transact"]("restock", 20, depot["shelf"])
    depot["transact"]("sale", -2, depot["shelf"], who=staff["headers"])

    theirs = client.get(
        "/transactions",
        params={"recorded_by": staff["id"]},
        headers=depot["headers"],
    ).json()

    assert [row["quantity"] for row in theirs] == [-2]
    assert all(row["recorded_by"] == staff["id"] for row in theirs)


def test_a_shift_with_two_people_on_it_stays_distinguishable(client, depot):
    first = depot["add_user"]("staff")
    second = depot["add_user"]("staff")
    depot["transact"]("restock", 20, depot["shelf"])
    depot["transact"]("sale", -1, depot["shelf"], who=first["headers"])
    depot["transact"]("sale", -2, depot["shelf"], who=second["headers"])

    sales = [
        row
        for row in client.get(
            "/transactions", params={"type": "sale"}, headers=depot["headers"]
        ).json()
    ]

    assert {row["recorded_by"] for row in sales} == {first["id"], second["id"]}
