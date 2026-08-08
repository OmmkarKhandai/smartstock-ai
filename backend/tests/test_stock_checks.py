"""Tests for stock verification and discrepancy alerts."""


def check(client, depot, counted, source="vision", confidence=0.9, who=None, **extra):
    return client.post(
        "/stock-checks",
        json={
            "machine_id": depot["machine_id"],
            "storage_position_id": depot["shelf"],
            "product_id": depot["product_id"],
            "source": source,
            "counted_units": counted,
            "confidence": confidence,
            **extra,
        },
        headers=who or depot["headers"],
    )


def open_discrepancies(client, depot):
    return client.get(
        "/alerts",
        params={"status": "open", "alert_type": "stock_discrepancy"},
        headers=depot["headers"],
    ).json()


def test_a_check_records_counted_against_expected(client, depot):
    depot["transact"]("restock", 20, depot["shelf"])

    response = check(client, depot, counted=20)

    assert response.status_code == 201
    body = response.json()
    assert body["counted_units"] == 20
    assert body["expected_units"] == 20
    assert body["discrepancy"] == 0


def test_a_matching_count_raises_no_alert(client, depot):
    depot["transact"]("restock", 20, depot["shelf"])

    check(client, depot, counted=20)

    assert open_discrepancies(client, depot) == []


def test_a_check_never_changes_stock(client, depot):
    """A camera that miscounts must not silently rewrite inventory."""
    depot["transact"]("restock", 20, depot["shelf"])

    check(client, depot, counted=3)

    assert depot["stock_at"](depot["shelf"]) == 20


def test_a_large_shortfall_raises_a_critical_alert(client, depot):
    depot["transact"]("restock", 20, depot["shelf"])

    check(client, depot, counted=10)

    alerts = open_discrepancies(client, depot)
    assert len(alerts) == 1
    assert alerts[0]["severity"] == "critical"
    assert "missing" in alerts[0]["message"]


def test_a_moderate_shortfall_is_only_a_warning(client, depot):
    depot["transact"]("restock", 20, depot["shelf"])

    check(client, depot, counted=17)

    assert open_discrepancies(client, depot)[0]["severity"] == "warning"


def test_a_one_unit_miss_is_treated_as_noise(client, depot):
    """Off by one on a busy shelf is a miscount, not a theft."""
    depot["transact"]("restock", 20, depot["shelf"])

    check(client, depot, counted=19)

    assert open_discrepancies(client, depot) == []


def test_a_small_absolute_miss_on_a_small_position_is_noise(client, depot):
    """20% of 5 units is one unit — relative alone would cry wolf."""
    depot["transact"]("restock", 5, depot["shelf"])

    check(client, depot, counted=4)

    assert open_discrepancies(client, depot) == []


def test_a_large_relative_miss_on_a_small_position_does_alert(client, depot):
    depot["transact"]("restock", 5, depot["shelf"])

    check(client, depot, counted=1)

    assert len(open_discrepancies(client, depot)) == 1


def test_extra_stock_is_flagged_too(client, depot):
    """More than expected is as wrong as less, just less alarming."""
    depot["transact"]("restock", 10, depot["shelf"])

    check(client, depot, counted=25)

    alerts = open_discrepancies(client, depot)
    assert len(alerts) == 1
    assert "extra" in alerts[0]["message"]


def test_finding_stock_where_none_is_expected_alerts(client, depot):
    check(client, depot, counted=6)

    assert len(open_discrepancies(client, depot)) == 1


def test_expecting_nothing_and_finding_nothing_is_fine(client, depot):
    check(client, depot, counted=0)

    assert open_discrepancies(client, depot) == []


def test_expected_is_summed_across_batches(client, depot):
    """A camera sees units on a shelf, not lots."""
    early = depot["add_batch"](depot["product_id"], "EARLY", "2026-09-01")
    late = depot["add_batch"](depot["product_id"], "LATE", "2028-01-01")
    depot["transact"]("restock", 6, depot["shelf"], batch=early)
    depot["transact"]("restock", 4, depot["shelf"], batch=late)

    body = check(client, depot, counted=10).json()

    assert body["expected_units"] == 10
    assert body["discrepancy"] == 0


def test_a_manual_count_needs_no_confidence(client, depot):
    """A person does not report a probability."""
    depot["transact"]("restock", 10, depot["shelf"])

    response = client.post(
        "/stock-checks",
        json={
            "machine_id": depot["machine_id"],
            "storage_position_id": depot["shelf"],
            "product_id": depot["product_id"],
            "source": "manual",
            "counted_units": 10,
        },
        headers=depot["headers"],
    )

    assert response.status_code == 201
    assert response.json()["confidence"] is None


def test_confidence_must_be_a_probability(client, depot):
    assert check(client, depot, counted=5, confidence=1.5).status_code == 422
    assert check(client, depot, counted=5, confidence=-0.1).status_code == 422


def test_a_negative_count_is_rejected(client, depot):
    assert check(client, depot, counted=-1).status_code == 422


def test_an_unknown_source_is_rejected(client, depot):
    assert check(client, depot, counted=5, source="telepathy").status_code == 422


def test_a_position_on_another_machine_is_rejected(client, depot):
    other_machine = client.post(
        "/machines",
        json={"site_id": depot["site_id"], "type": "vending_machine", "name": "VM-9"},
        headers=depot["headers"],
    ).json()["id"]

    response = client.post(
        "/stock-checks",
        json={
            "machine_id": other_machine,
            "storage_position_id": depot["shelf"],
            "product_id": depot["product_id"],
            "source": "vision",
            "counted_units": 5,
        },
        headers=depot["headers"],
    )

    assert response.status_code == 400


def test_staff_may_record_a_count(client, depot):
    """Counting a shelf is floor work."""
    staff = depot["add_user"]("staff")
    depot["transact"]("restock", 10, depot["shelf"])

    assert check(client, depot, counted=10, who=staff["headers"]).status_code == 201


def test_another_tenant_cannot_check_your_shelf(client, make_tenant, depot):
    other = make_tenant("Beta Vending")

    assert check(client, depot, counted=5, who=other["headers"]).status_code == 404


def test_another_tenants_checks_are_invisible(client, make_tenant, depot):
    other = make_tenant("Beta Vending")
    check(client, depot, counted=5)

    assert client.get("/stock-checks", headers=other["headers"]).json() == []


def test_checks_can_be_filtered_to_discrepancies(client, depot):
    depot["transact"]("restock", 20, depot["shelf"])
    check(client, depot, counted=20)
    check(client, depot, counted=5)

    only_bad = client.get(
        "/stock-checks", params={"only_discrepancies": True}, headers=depot["headers"]
    ).json()

    assert [c["counted_units"] for c in only_bad] == [5]


def test_checks_are_insert_only(client, depot):
    """The count is what was seen; disagreeing later is a new observation."""
    created = check(client, depot, counted=5).json()

    assert client.patch(
        f"/stock-checks/{created['id']}",
        json={"counted_units": 99},
        headers=depot["headers"],
    ).status_code == 404
    assert client.delete(
        f"/stock-checks/{created['id']}", headers=depot["headers"]
    ).status_code == 404


def test_checks_require_a_token(client):
    assert client.get("/stock-checks").status_code == 401
