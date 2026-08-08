"""Shared setup for inventory tests.

Imported by conftest.py so the fixture is available to every test file
without repeating fifteen lines of scaffolding in each one.
"""

import pytest


@pytest.fixture()
def depot(client, make_tenant):
    """A tenant with a machine, two positions, a product and two batches.

    Returns the ids plus small helpers, because almost every inventory
    test needs the same scenery before it can say anything interesting.
    """
    tenant = make_tenant()
    headers = tenant["headers"]

    site_id = client.post("/sites", json={"name": "Main"}, headers=headers).json()["id"]
    machine_id = client.post(
        "/machines",
        json={"site_id": site_id, "type": "warehouse", "name": "WH-01"},
        headers=headers,
    ).json()["id"]

    def add_position(code: str, machine: str | None = None) -> str:
        return client.post(
            "/positions",
            json={"machine_id": machine or machine_id, "code": code},
            headers=headers,
        ).json()["id"]

    def add_product(sku: str) -> str:
        return client.post(
            "/products", json={"sku": sku, "name": sku}, headers=headers
        ).json()["id"]

    def add_batch(product: str, code: str, expiry: str | None) -> str:
        return client.post(
            "/batches",
            json={"product_id": product, "batch_code": code, "expiry_date": expiry},
            headers=headers,
        ).json()["id"]

    product_id = add_product("COLA-330")

    def transact(
        type_: str,
        quantity: int,
        position: str,
        product: str | None = None,
        batch: str | None = None,
        who: dict | None = None,
        machine: str | None = None,
    ):
        return client.post(
            "/transactions",
            json={
                "machine_id": machine or machine_id,
                "storage_position_id": position,
                "product_id": product or product_id,
                "batch_id": batch,
                "type": type_,
                "quantity": quantity,
            },
            headers=who or headers,
        )

    def stock_at(position: str, product: str | None = None) -> int:
        rows = client.get(
            "/stock",
            params={"storage_position_id": position, "product_id": product or product_id},
            headers=headers,
        ).json()
        return sum(row["quantity"] for row in rows)

    return {
        **tenant,
        "site_id": site_id,
        "machine_id": machine_id,
        "product_id": product_id,
        "shelf": add_position("SHELF-A"),
        "backroom": add_position("BACKROOM"),
        "add_position": add_position,
        "add_product": add_product,
        "add_batch": add_batch,
        "transact": transact,
        "stock_at": stock_at,
    }
