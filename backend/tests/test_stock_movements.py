"""Tests for moving stock between positions, including FEFO."""


def move(client, depot, quantity, source=None, destination=None, product=None, who=None):
    return client.post(
        "/stock-movements",
        json={
            "from_position_id": source or depot["backroom"],
            "to_position_id": destination or depot["shelf"],
            "product_id": product or depot["product_id"],
            "quantity": quantity,
        },
        headers=who or depot["headers"],
    )


def stock_rows(client, depot, position):
    return client.get(
        "/stock",
        params={"storage_position_id": position, "product_id": depot["product_id"]},
        headers=depot["headers"],
    ).json()


def test_moving_stock_shifts_it_between_positions(client, depot):
    depot["transact"]("restock", 20, depot["backroom"])

    response = move(client, depot, 8)

    assert response.status_code == 201
    assert depot["stock_at"](depot["backroom"]) == 12
    assert depot["stock_at"](depot["shelf"]) == 8


def test_a_move_creates_and_destroys_nothing(client, depot):
    depot["transact"]("restock", 20, depot["backroom"])

    move(client, depot, 8)

    total = depot["stock_at"](depot["backroom"]) + depot["stock_at"](depot["shelf"])
    assert total == 20


def test_moving_more_than_is_available_is_refused(client, depot):
    depot["transact"]("restock", 5, depot["backroom"])

    response = move(client, depot, 6)

    assert response.status_code == 409
    assert "insufficient stock" in response.json()["detail"]
    assert depot["stock_at"](depot["backroom"]) == 5
    assert depot["stock_at"](depot["shelf"]) == 0


def test_a_refused_move_records_nothing(client, depot):
    depot["transact"]("restock", 5, depot["backroom"])
    move(client, depot, 6)

    assert client.get("/stock-movements", headers=depot["headers"]).json() == []


def test_moving_to_the_same_position_is_refused(client, depot):
    depot["transact"]("restock", 5, depot["backroom"])

    response = move(client, depot, 1, destination=depot["backroom"])

    assert response.status_code == 400
    assert "same" in response.json()["detail"]


def test_quantity_must_be_positive(client, depot):
    """Direction is the two position ids, so a negative move is meaningless."""
    depot["transact"]("restock", 5, depot["backroom"])

    assert move(client, depot, 0).status_code == 422
    assert move(client, depot, -3).status_code == 422


def test_a_movement_can_carry_the_time_it_happened(client, depot):
    """Same event-time split transactions and sensor readings have."""
    import datetime

    depot["transact"]("restock", 5, depot["backroom"])
    yesterday = (
        datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)
    ).isoformat()

    body = client.post(
        "/stock-movements",
        json={
            "from_position_id": depot["backroom"],
            "to_position_id": depot["shelf"],
            "product_id": depot["product_id"],
            "quantity": 2,
            "occurred_at": yesterday,
        },
        headers=depot["headers"],
    ).json()

    assert body["occurred_at"].startswith(yesterday[:16])
    assert body["occurred_at"] != body["created_at"]


def test_a_movement_defaults_to_happening_now(client, depot):
    depot["transact"]("restock", 5, depot["backroom"])

    body = move(client, depot, 2).json()

    assert body["occurred_at"][:13] == body["created_at"][:13]


def test_the_mover_is_recorded(client, depot):
    depot["transact"]("restock", 5, depot["backroom"])

    movement = move(client, depot, 2).json()

    assert movement["moved_by"] == depot["admin_id"]


def test_earliest_expiring_batch_leaves_first(client, depot):
    """FEFO: the soonest-to-expire goods go out before newer ones."""
    early = depot["add_batch"](depot["product_id"], "EARLY", "2026-09-01")
    late = depot["add_batch"](depot["product_id"], "LATE", "2028-01-01")
    depot["transact"]("restock", 6, depot["backroom"], batch=early)
    depot["transact"]("restock", 4, depot["backroom"], batch=late)

    move(client, depot, 4)

    remaining = {r["batch_id"]: r["quantity"] for r in stock_rows(client, depot, depot["backroom"])}
    assert remaining[early] == 2
    assert late not in remaining or remaining[late] == 4


def test_a_move_spans_batches_when_one_is_not_enough(client, depot):
    early = depot["add_batch"](depot["product_id"], "EARLY", "2026-09-01")
    late = depot["add_batch"](depot["product_id"], "LATE", "2028-01-01")
    depot["transact"]("restock", 6, depot["backroom"], batch=early)
    depot["transact"]("restock", 4, depot["backroom"], batch=late)

    move(client, depot, 8)

    source = {r["batch_id"]: r["quantity"] for r in stock_rows(client, depot, depot["backroom"])}
    arrived = {r["batch_id"]: r["quantity"] for r in stock_rows(client, depot, depot["shelf"])}

    # All 6 of the earliest batch, then 2 of the next.
    assert source.get(early, 0) == 0
    assert source[late] == 2
    assert arrived[early] == 6
    assert arrived[late] == 2


def test_batch_identity_survives_the_move(client, depot):
    """Six units of LOT-A arrive as LOT-A, not as six anonymous units."""
    early = depot["add_batch"](depot["product_id"], "EARLY", "2026-09-01")
    depot["transact"]("restock", 6, depot["backroom"], batch=early)

    move(client, depot, 6)

    arrived = stock_rows(client, depot, depot["shelf"])
    assert len(arrived) == 1
    assert arrived[0]["batch_id"] == early


def test_batchless_stock_is_consumed_after_dated_batches(client, depot):
    """An unknown expiry is not an urgent one, so it waits its turn."""
    early = depot["add_batch"](depot["product_id"], "EARLY", "2026-09-01")
    depot["transact"]("restock", 3, depot["backroom"], batch=early)
    depot["transact"]("restock", 5, depot["backroom"])  # no batch

    move(client, depot, 3)

    remaining = {r["batch_id"]: r["quantity"] for r in stock_rows(client, depot, depot["backroom"])}
    assert remaining.get(None) == 5
    assert early not in remaining or remaining[early] == 0


def test_stock_can_move_between_machines(client, depot):
    """Warehouse to vending machine is a normal restocking run."""
    vending = client.post(
        "/machines",
        json={"site_id": depot["site_id"], "type": "vending_machine", "name": "VM-1"},
        headers=depot["headers"],
    ).json()["id"]
    slot = depot["add_position"]("SLOT-A1", machine=vending)
    depot["transact"]("restock", 10, depot["backroom"])

    response = move(client, depot, 4, destination=slot)

    assert response.status_code == 201
    assert depot["stock_at"](slot) == 4
    assert depot["stock_at"](depot["backroom"]) == 6


def test_moving_to_another_tenants_position_is_refused(client, make_tenant, depot):
    other = make_tenant("Beta Vending")
    other_site = client.post(
        "/sites", json={"name": "Theirs"}, headers=other["headers"]
    ).json()["id"]
    other_machine = client.post(
        "/machines",
        json={"site_id": other_site, "type": "warehouse", "name": "WH-X"},
        headers=other["headers"],
    ).json()["id"]
    foreign_position = client.post(
        "/positions",
        json={"machine_id": other_machine, "code": "THEIRS"},
        headers=other["headers"],
    ).json()["id"]
    depot["transact"]("restock", 10, depot["backroom"])

    response = move(client, depot, 4, destination=foreign_position)

    assert response.status_code == 404


def test_another_tenants_movements_are_invisible(client, make_tenant, depot):
    other = make_tenant("Beta Vending")
    depot["transact"]("restock", 10, depot["backroom"])
    move(client, depot, 4)

    assert client.get("/stock-movements", headers=other["headers"]).json() == []


def test_staff_may_move_stock(client, depot):
    """Shifting goods cannot change how much exists, so it is floor work."""
    staff = depot["add_user"]("staff")
    depot["transact"]("restock", 10, depot["backroom"])

    response = move(client, depot, 4, who=staff["headers"])

    assert response.status_code == 201


def test_movements_require_a_token(client):
    assert client.get("/stock-movements").status_code == 401
    assert client.post("/stock-movements", json={}).status_code == 401


def test_movements_can_be_filtered_by_position(client, depot):
    depot["transact"]("restock", 10, depot["backroom"])
    move(client, depot, 2)

    listed = client.get(
        "/stock-movements",
        params={"to_position_id": depot["shelf"]},
        headers=depot["headers"],
    ).json()

    assert len(listed) == 1
    assert listed[0]["quantity"] == 2
