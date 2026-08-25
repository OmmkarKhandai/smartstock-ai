"""Building the world the simulation runs in.

Creates a tenant, a site, products, batches, machines and storage
positions through the API, then puts opening stock in the warehouse.

Two choices worth explaining:

**Each product gets two batches, with different expiry dates.** The
warehouse holds both, and machines are restocked by a *movement* from
the warehouse rather than a bare restock. Movements consume
first-expiry-first-out, so the older batch genuinely drains first and
the FEFO path is exercised on every restocking run instead of only in
tests.

**Every run signs up its own tenant.** A simulated fleet writing into a
tenant someone is using would be indistinguishable from real activity.
The unique email is why the tenant is fresh; it does not affect
determinism, which governs behaviour rather than identity.
"""

import datetime
import uuid
from dataclasses import dataclass, field

from simulator.client import SmartStockClient
from simulator.config import SimulationConfig
from simulator.devices import SimulatedMachine, build_fleet

SIMULATOR_PASSWORD = "simulated-hardware-1"


@dataclass
class ProductPlan:
    """A product and its batches, earliest expiry first."""

    sku: str
    product_id: str
    batch_ids: list[str] = field(default_factory=list)


@dataclass
class SeededWorld:
    tenant_id: str
    email: str
    site_id: str
    products: dict[str, ProductPlan]
    fleet: list[SimulatedMachine]
    warehouse: SimulatedMachine | None

    @property
    def sales_machines(self) -> list[SimulatedMachine]:
        return [m for m in self.fleet if m.product_sku is not None]


def seed_world(client: SmartStockClient, config: SimulationConfig) -> SeededWorld:
    """Create everything the simulation needs, returning the ids."""
    email = f"simulator-{uuid.uuid4().hex[:10]}@example.com"
    client.signup(
        tenant_name=f"Simulated Fleet {datetime.date.today().isoformat()}",
        email=email,
        password=SIMULATOR_PASSWORD,
    )

    site_id = client.create_site("Simulated Site")
    products = _create_products(client, config)
    fleet = build_fleet(config)
    warehouse = _create_machines(client, fleet, site_id, config)

    if warehouse is not None:
        _stock_the_warehouse(client, warehouse, products, config)
        _stock_the_fleet(client, warehouse, fleet, products, config)

    return SeededWorld(
        tenant_id=client.tenant_id or "",
        email=email,
        site_id=site_id,
        products=products,
        fleet=fleet,
        warehouse=warehouse,
    )


def _create_products(
    client: SmartStockClient, config: SimulationConfig
) -> dict[str, ProductPlan]:
    today = datetime.date.today()
    products: dict[str, ProductPlan] = {}

    for index, sku in enumerate(config.product_skus):
        price = (
            None
            if config.base_sale_price is None
            else config.base_sale_price + index * config.sale_price_step
        )
        product_id = client.create_product(
            sku, sku.replace("-", " ").title(), sale_price=price
        )
        plan = ProductPlan(sku=sku, product_id=product_id)

        # Two batches per product. Staggering the expiry per product as
        # well as within it keeps the FEFO ordering from being uniform
        # across the whole catalogue.
        for offset_days, suffix in ((30 + index * 5, "OLD"), (180 + index * 5, "NEW")):
            plan.batch_ids.append(
                client.create_batch(
                    product_id=product_id,
                    batch_code=f"{sku}-{suffix}",
                    expiry_date=(today + datetime.timedelta(days=offset_days)).isoformat(),
                )
            )
        products[sku] = plan

    return products


def _create_machines(
    client: SmartStockClient,
    fleet: list[SimulatedMachine],
    site_id: str,
    config: SimulationConfig,
) -> SimulatedMachine | None:
    """Create each machine with one storage position, and assign products."""
    warehouse: SimulatedMachine | None = None
    sales_index = 0

    for device in fleet:
        device.machine_id = client.create_machine(
            site_id=site_id,
            machine_type=device.profile.machine_type,
            name=device.name,
        )
        device.position_id = client.create_position(
            machine_id=device.machine_id, code=f"{device.name}-P1"
        )

        if device.profile.machine_type == "warehouse":
            # First warehouse becomes the restocking source.
            if warehouse is None:
                warehouse = device
        else:
            # Round-robin, so every product gets sold somewhere.
            device.product_sku = config.product_skus[
                sales_index % len(config.product_skus)
            ]
            sales_index += 1

    return warehouse


def _stock_the_fleet(
    client: SmartStockClient,
    warehouse: SimulatedMachine,
    fleet: list[SimulatedMachine],
    products: dict[str, ProductPlan],
    config: SimulationConfig,
) -> None:
    """Fill each sales machine before the run starts.

    Without this the fleet is deployed empty and the first tick loses
    every unit of demand to a stockout it did nothing to cause — noise
    in the data that says nothing about the restocking policy.

    Filling by movement rather than a restock transaction means the
    opening stock comes out of the warehouse and arrives split across
    batches in FEFO order, exactly as later restocking runs do.
    """
    for device in fleet:
        if device.product_sku is None:
            continue
        client.post_movement(
            from_position_id=warehouse.position_id or "",
            to_position_id=device.position_id or "",
            product_id=products[device.product_sku].product_id,
            quantity=config.restock_target,
            occurred_at=config.resolved_start(),
        )


def _stock_the_warehouse(
    client: SmartStockClient,
    warehouse: SimulatedMachine,
    products: dict[str, ProductPlan],
    config: SimulationConfig,
) -> None:
    """Put opening stock in the warehouse, split across both batches.

    The older batch gets the smaller share so that restocking runs cross
    a batch boundary early and the FEFO split is visible in the data
    rather than theoretical.
    """
    for plan in products.values():
        old_batch, new_batch = plan.batch_ids[0], plan.batch_ids[-1]
        old_share = config.warehouse_opening_stock // 4
        new_share = config.warehouse_opening_stock - old_share

        for batch_id, quantity in ((old_batch, old_share), (new_batch, new_share)):
            if quantity <= 0:
                continue
            client.post_transaction(
                machine_id=warehouse.machine_id or "",
                storage_position_id=warehouse.position_id or "",
                product_id=plan.product_id,
                transaction_type="restock",
                quantity=quantity,
                batch_id=batch_id,
                # Stamped at the start of simulated time, so opening
                # stock does not appear to arrive after the sales it
                # supplied.
                occurred_at=config.resolved_start(),
            )
