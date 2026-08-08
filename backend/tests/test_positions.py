"""Tests for the storage position tree (ADR-002)."""

import pytest


@pytest.fixture()
def warehouse(client, make_tenant):
    """A tenant with one machine, plus helpers to build positions on it."""
    tenant = make_tenant()
    site_id = client.post(
        "/sites", json={"name": "Main Site"}, headers=tenant["headers"]
    ).json()["id"]
    machine_id = client.post(
        "/machines",
        json={"site_id": site_id, "type": "warehouse", "name": "WH-01"},
        headers=tenant["headers"],
    ).json()["id"]

    def add(code: str, parent: str | None = None, expect: int = 201) -> str | None:
        response = client.post(
            "/positions",
            json={"machine_id": machine_id, "code": code, "parent_position_id": parent},
            headers=tenant["headers"],
        )
        assert response.status_code == expect, response.text
        return response.json()["id"] if expect == 201 else None

    return {**tenant, "machine_id": machine_id, "site_id": site_id, "add": add}


def test_create_a_top_level_position(client, warehouse):
    position_id = warehouse["add"]("AISLE-3")

    response = client.get(f"/positions/{position_id}", headers=warehouse["headers"])

    assert response.status_code == 200
    assert response.json()["parent_position_id"] is None
    assert response.json()["machine_id"] == warehouse["machine_id"]


def test_nest_positions_arbitrarily_deep(client, warehouse):
    aisle = warehouse["add"]("AISLE-3")
    rack = warehouse["add"]("RACK-B", parent=aisle)
    bin_id = warehouse["add"]("BIN-04", parent=rack)

    response = client.get(f"/positions/{bin_id}", headers=warehouse["headers"])

    assert response.json()["parent_position_id"] == rack


def test_tree_nests_children_under_parents(client, warehouse):
    aisle = warehouse["add"]("AISLE-3")
    rack = warehouse["add"]("RACK-B", parent=aisle)
    warehouse["add"]("BIN-04", parent=rack)
    warehouse["add"]("AISLE-4")

    tree = client.get(
        "/positions/tree",
        params={"machine_id": warehouse["machine_id"]},
        headers=warehouse["headers"],
    ).json()

    assert [node["code"] for node in tree] == ["AISLE-3", "AISLE-4"]
    assert tree[0]["children"][0]["code"] == "RACK-B"
    assert tree[0]["children"][0]["children"][0]["code"] == "BIN-04"
    assert tree[1]["children"] == []


def test_parent_on_a_different_machine_is_rejected(client, warehouse):
    aisle = warehouse["add"]("AISLE-3")
    other_machine = client.post(
        "/machines",
        json={"site_id": warehouse["site_id"], "type": "warehouse", "name": "WH-02"},
        headers=warehouse["headers"],
    ).json()["id"]

    response = client.post(
        "/positions",
        json={
            "machine_id": other_machine,
            "code": "RACK-X",
            "parent_position_id": aisle,
        },
        headers=warehouse["headers"],
    )

    assert response.status_code == 400
    assert "different machine" in response.json()["detail"]


def test_a_position_cannot_be_its_own_parent(client, warehouse):
    aisle = warehouse["add"]("AISLE-3")

    response = client.patch(
        f"/positions/{aisle}",
        json={"parent_position_id": aisle},
        headers=warehouse["headers"],
    )

    assert response.status_code == 400


def test_a_position_cannot_be_moved_inside_its_own_descendant(client, warehouse):
    """The cycle no tree query could escape: aisle -> rack -> aisle."""
    aisle = warehouse["add"]("AISLE-3")
    rack = warehouse["add"]("RACK-B", parent=aisle)
    bin_id = warehouse["add"]("BIN-04", parent=rack)

    response = client.patch(
        f"/positions/{aisle}",
        json={"parent_position_id": bin_id},
        headers=warehouse["headers"],
    )

    assert response.status_code == 400
    assert "cycle" in response.json()["detail"]


def test_a_position_can_be_re_parented_legitimately(client, warehouse):
    aisle_3 = warehouse["add"]("AISLE-3")
    aisle_4 = warehouse["add"]("AISLE-4")
    rack = warehouse["add"]("RACK-B", parent=aisle_3)

    response = client.patch(
        f"/positions/{rack}",
        json={"parent_position_id": aisle_4},
        headers=warehouse["headers"],
    )

    assert response.status_code == 200
    assert response.json()["parent_position_id"] == aisle_4


def test_a_position_can_be_promoted_to_top_level(client, warehouse):
    aisle = warehouse["add"]("AISLE-3")
    rack = warehouse["add"]("RACK-B", parent=aisle)

    response = client.patch(
        f"/positions/{rack}",
        json={"parent_position_id": None},
        headers=warehouse["headers"],
    )

    assert response.status_code == 200
    assert response.json()["parent_position_id"] is None


def test_renaming_a_position_leaves_its_parent_alone(client, warehouse):
    aisle = warehouse["add"]("AISLE-3")
    rack = warehouse["add"]("RACK-B", parent=aisle)

    response = client.patch(
        f"/positions/{rack}", json={"code": "RACK-B2"}, headers=warehouse["headers"]
    )

    assert response.json()["parent_position_id"] == aisle


def test_deleting_a_position_with_children_is_rejected(client, warehouse):
    aisle = warehouse["add"]("AISLE-3")
    warehouse["add"]("RACK-B", parent=aisle)

    response = client.delete(f"/positions/{aisle}", headers=warehouse["headers"])

    assert response.status_code == 409
    assert "child" in response.json()["detail"]


def test_deleting_a_leaf_position_works(client, warehouse):
    aisle = warehouse["add"]("AISLE-3")
    rack = warehouse["add"]("RACK-B", parent=aisle)

    assert client.delete(
        f"/positions/{rack}", headers=warehouse["headers"]
    ).status_code == 204
    assert client.delete(
        f"/positions/{aisle}", headers=warehouse["headers"]
    ).status_code == 204


def test_list_positions_for_one_machine(client, warehouse):
    warehouse["add"]("AISLE-3")
    other_machine = client.post(
        "/machines",
        json={"site_id": warehouse["site_id"], "type": "vending_machine", "name": "VM-1"},
        headers=warehouse["headers"],
    ).json()["id"]
    client.post(
        "/positions",
        json={"machine_id": other_machine, "code": "SLOT-A1"},
        headers=warehouse["headers"],
    )

    listed = client.get(
        "/positions",
        params={"machine_id": warehouse["machine_id"]},
        headers=warehouse["headers"],
    ).json()

    assert [p["code"] for p in listed] == ["AISLE-3"]


def test_another_tenants_position_is_invisible(client, make_tenant, warehouse):
    other = make_tenant("Beta Vending")
    aisle = warehouse["add"]("AISLE-3")

    assert client.get(f"/positions/{aisle}", headers=other["headers"]).status_code == 404
    assert client.get("/positions", headers=other["headers"]).json() == []


def test_position_on_another_tenants_machine_is_rejected(client, make_tenant, warehouse):
    other = make_tenant("Beta Vending")

    response = client.post(
        "/positions",
        json={"machine_id": warehouse["machine_id"], "code": "SNEAKY"},
        headers=other["headers"],
    )

    assert response.status_code == 404


def test_staff_can_read_positions_but_not_write_them(client, warehouse):
    staff = warehouse["add_user"]("staff")
    warehouse["add"]("AISLE-3")

    assert client.get("/positions", headers=staff["headers"]).status_code == 200
    assert client.post(
        "/positions",
        json={"machine_id": warehouse["machine_id"], "code": "NOPE"},
        headers=staff["headers"],
    ).status_code == 403


def test_positions_require_a_token(client):
    assert client.get("/positions").status_code == 401
