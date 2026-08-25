"""A thin HTTP client for the SmartStock API.

The simulator is a *client*, not a second door into the database. Every
row it creates goes through the same endpoints a real device would use,
so running the simulator also exercises the API — and anything the
simulator cannot express is a gap in the API worth knowing about.

Only the calls the simulator actually needs are wrapped. This is not a
general-purpose SDK.
"""

import datetime
import decimal
from typing import Any

import httpx

DEFAULT_BASE_URL = "http://localhost:8000"


class ApiError(RuntimeError):
    """An API call the simulator cannot sensibly continue past."""

    def __init__(self, method: str, path: str, response: httpx.Response) -> None:
        super().__init__(
            f"{method} {path} -> {response.status_code}: {response.text[:300]}"
        )
        self.status_code = response.status_code
        self.response = response


class SmartStockClient:
    """Authenticated access to the endpoints the simulator uses."""

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 15.0,
    ) -> None:
        self._http = httpx.Client(base_url=base_url, timeout=timeout)
        self._token: str | None = None
        self.tenant_id: str | None = None
        self.user_id: str | None = None

    # --- plumbing -------------------------------------------------------

    def __enter__(self) -> "SmartStockClient":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    @property
    def _headers(self) -> dict[str, str]:
        if self._token is None:
            return {}
        return {"Authorization": f"Bearer {self._token}"}

    def _request(
        self,
        method: str,
        path: str,
        *,
        json: Any | None = None,
        params: dict[str, Any] | None = None,
        allowed: tuple[int, ...] = (),
    ) -> httpx.Response:
        """Send a request, raising unless the status is expected.

        `allowed` lets a caller handle a specific failure itself — the
        runner uses it for the 409 that means "not enough stock", which
        is an ordinary event in a simulation, not a crash.
        """
        response = self._http.request(
            method, path, json=json, params=params, headers=self._headers
        )
        if response.is_success or response.status_code in allowed:
            return response
        raise ApiError(method, path, response)

    # --- auth -----------------------------------------------------------

    def health(self) -> bool:
        """True if the backend is up and its database answers."""
        try:
            return self._http.get("/health").is_success
        except httpx.HTTPError:
            return False

    def signup(
        self,
        tenant_name: str,
        email: str,
        password: str,
        business_type: str = "vending_operator",
    ) -> None:
        body = self._request(
            "POST",
            "/auth/signup",
            json={
                "tenant_name": tenant_name,
                "business_type": business_type,
                "email": email,
                "password": password,
                "full_name": "Simulator",
            },
        ).json()
        self._token = body["access_token"]
        self.tenant_id = body["user"]["tenant_id"]
        self.user_id = body["user"]["id"]

    def login(self, email: str, password: str, tenant_id: str | None = None) -> None:
        payload: dict[str, Any] = {"email": email, "password": password}
        if tenant_id is not None:
            payload["tenant_id"] = tenant_id
        self._token = self._request("POST", "/auth/login", json=payload).json()[
            "access_token"
        ]
        me = self._request("GET", "/auth/me").json()
        self.tenant_id = me["tenant_id"]
        self.user_id = me["id"]

    # --- scenery --------------------------------------------------------

    def create_site(self, name: str) -> str:
        return self._request("POST", "/sites", json={"name": name}).json()["id"]

    def create_machine(
        self,
        site_id: str,
        machine_type: str,
        name: str,
        tracking_mode: str | None = None,
    ) -> str:
        payload: dict[str, Any] = {
            "site_id": site_id,
            "type": machine_type,
            "name": name,
        }
        if tracking_mode is not None:
            payload["tracking_mode"] = tracking_mode
        return self._request("POST", "/machines", json=payload).json()["id"]

    def create_position(
        self, machine_id: str, code: str, parent_position_id: str | None = None
    ) -> str:
        return self._request(
            "POST",
            "/positions",
            json={
                "machine_id": machine_id,
                "code": code,
                "parent_position_id": parent_position_id,
            },
        ).json()["id"]

    def create_product(
        self,
        sku: str,
        name: str,
        unit: str = "each",
        sold_loose: bool = False,
        sale_price: decimal.Decimal | None = None,
    ) -> str:
        return self._request(
            "POST",
            "/products",
            json={
                "sku": sku,
                "name": name,
                "unit": unit,
                "sold_loose": sold_loose,
                # float only at the wire, where the value is a JSON
                # number anyway; None stays None, because an unpriced
                # product is not a free one.
                "sale_price": None if sale_price is None else float(sale_price),
            },
        ).json()["id"]

    def post_stock_check(
        self,
        *,
        machine_id: str,
        storage_position_id: str,
        product_id: str,
        counted_units: float,
        checked_at: datetime.datetime,
        source: str = "manual",
    ) -> httpx.Response:
        """Record a physical count.

        In a kirana run this carries the simulator's *true* stock, which
        is the one number in the whole run that is not drifting. It is
        what a shopkeeper actually walking the shop with a weighing scale
        would produce, and it never changes stock — see ADR-004.
        """
        return self._request(
            "POST",
            "/stock-checks",
            json={
                "machine_id": machine_id,
                "storage_position_id": storage_position_id,
                "product_id": product_id,
                "source": source,
                "counted_units": round(counted_units, 3),
                "checked_at": iso(checked_at),
            },
        )

    def create_batch(
        self, product_id: str, batch_code: str, expiry_date: str | None
    ) -> str:
        return self._request(
            "POST",
            "/batches",
            json={
                "product_id": product_id,
                "batch_code": batch_code,
                "expiry_date": expiry_date,
            },
        ).json()["id"]

    # --- the simulation loop --------------------------------------------

    def post_transaction(
        self,
        *,
        machine_id: str,
        storage_position_id: str,
        product_id: str,
        transaction_type: str,
        quantity: int,
        batch_id: str | None = None,
        occurred_at: datetime.datetime | None = None,
    ) -> httpx.Response:
        """Record a stock change. 409 is returned, not raised.

        A vending machine running dry mid-simulation is a normal thing
        to happen, so the runner decides what to do about it.

        `occurred_at` carries the *simulated* moment. Without it every
        sale would be stamped with the wall-clock time of the request,
        and a simulated week would land inside a few seconds — which is
        no use to anything trying to learn a daily pattern.
        """
        return self._request(
            "POST",
            "/transactions",
            json={
                "machine_id": machine_id,
                "storage_position_id": storage_position_id,
                "product_id": product_id,
                "batch_id": batch_id,
                "type": transaction_type,
                "quantity": quantity,
                "occurred_at": iso(occurred_at) if occurred_at else None,
            },
            allowed=(400, 409),
        )

    def post_movement(
        self,
        *,
        from_position_id: str,
        to_position_id: str,
        product_id: str,
        quantity: int,
        occurred_at: datetime.datetime | None = None,
    ) -> httpx.Response:
        return self._request(
            "POST",
            "/stock-movements",
            json={
                "from_position_id": from_position_id,
                "to_position_id": to_position_id,
                "product_id": product_id,
                "quantity": quantity,
                "occurred_at": iso(occurred_at) if occurred_at else None,
            },
            allowed=(400, 409),
        )

    def post_unmet_demand(
        self,
        *,
        machine_id: str,
        product_id: str,
        units: int,
        storage_position_id: str | None = None,
        occurred_at: datetime.datetime | None = None,
    ) -> httpx.Response:
        """Report demand that arrived with nothing to serve it.

        Without this the simulator's own history repeats the bias it
        exists to expose: a machine that ran dry looks like a machine
        nobody wanted anything from.
        """
        return self._request(
            "POST",
            "/unmet-demand",
            json={
                "machine_id": machine_id,
                "product_id": product_id,
                "units": units,
                "storage_position_id": storage_position_id,
                "occurred_at": iso(occurred_at) if occurred_at else None,
            },
            allowed=(400, 404),
        )

    def post_sensor_readings(self, readings: list[dict[str, Any]]) -> int:
        """Send a batch of readings, returning how many were stored."""
        if not readings:
            return 0
        return self._request(
            "POST", "/sensor-readings", json={"readings": readings}
        ).json()["created"]

    def stock_levels(
        self, machine_id: str | None = None, storage_position_id: str | None = None
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if machine_id is not None:
            params["machine_id"] = machine_id
        if storage_position_id is not None:
            params["storage_position_id"] = storage_position_id
        return self._request("GET", "/stock", params=params).json()

    def stock_for_product(self, storage_position_id: str, product_id: str) -> int:
        """Total units of one product at one position, across batches."""
        rows = self._request(
            "GET",
            "/stock",
            params={
                "storage_position_id": storage_position_id,
                "product_id": product_id,
            },
        ).json()
        return sum(row["quantity"] for row in rows)


def iso(moment: datetime.datetime) -> str:
    """Format a simulated timestamp the way the API expects it."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return moment.isoformat()
