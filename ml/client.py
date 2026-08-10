"""The API calls the forecasting job needs.

Deliberately separate from `simulator/client.py` rather than shared. The
two have different jobs — the simulator *creates* a world and writes
telemetry into it; this reads an existing tenant's history and writes
alerts back. Neither signs up here, and neither posts sensor data there.
Sharing one client would tie a forecasting change to the simulator.

**History is paged in fixed time windows, not by cursor.** The ledger
endpoint caps a response and returns newest first, so a cursor would
have to page backwards on `created_at` — and rows written inside one
database transaction share a timestamp, so a strict `<` cursor can skip
them. Walking forward in slices small enough to fit under the cap avoids
the ambiguity entirely.
"""

import datetime
from typing import Any

import httpx

DEFAULT_BASE_URL = "http://localhost:8000"
LEDGER_LIMIT = 5000
SENSOR_LIMIT = 5000
WINDOW = datetime.timedelta(hours=6)


class ApiError(RuntimeError):
    def __init__(self, method: str, path: str, response: httpx.Response) -> None:
        super().__init__(
            f"{method} {path} -> {response.status_code}: {response.text[:300]}"
        )
        self.status_code = response.status_code


class ForecastingClient:
    def __init__(self, base_url: str = DEFAULT_BASE_URL, timeout: float = 30.0) -> None:
        self._http = httpx.Client(base_url=base_url, timeout=timeout)
        self._token: str | None = None
        self.tenant_id: str | None = None

    def __enter__(self) -> "ForecastingClient":
        return self

    def __exit__(self, *_exc: object) -> None:
        self._http.close()

    def _get(self, path: str, **params: Any) -> Any:
        response = self._http.get(
            path,
            params={k: v for k, v in params.items() if v is not None},
            headers={"Authorization": f"Bearer {self._token}"} if self._token else {},
        )
        if not response.is_success:
            raise ApiError("GET", path, response)
        return response.json()

    def health(self) -> bool:
        try:
            return self._http.get("/health").is_success
        except httpx.HTTPError:
            return False

    def login(self, email: str, password: str, tenant_id: str | None = None) -> None:
        payload: dict[str, Any] = {"email": email, "password": password}
        if tenant_id is not None:
            payload["tenant_id"] = tenant_id
        response = self._http.post("/auth/login", json=payload)
        if not response.is_success:
            raise ApiError("POST", "/auth/login", response)
        self._token = response.json()["access_token"]
        self.tenant_id = self._get("/auth/me")["tenant_id"]

    # --- reads ---

    def machines(self) -> list[dict]:
        return self._get("/machines")

    def products(self) -> list[dict]:
        return self._get("/products")

    def stock(self) -> list[dict]:
        return self._get("/stock")

    def sales_history(
        self, since: datetime.datetime, until: datetime.datetime
    ) -> list[dict]:
        """Every sale row in the window, walked forward in slices."""
        rows: list[dict] = []
        truncated_windows = 0
        cursor = since

        while cursor < until:
            slice_end = min(cursor + WINDOW, until)
            page = self._get(
                "/transactions",
                type="sale",
                since=cursor.isoformat(),
                until=slice_end.isoformat(),
                limit=LEDGER_LIMIT,
            )
            if len(page) >= LEDGER_LIMIT:
                truncated_windows += 1
            rows.extend(page)
            cursor = slice_end

        if truncated_windows:
            # Loud rather than silent: a truncated window means the series
            # has holes, and a forecast fitted on it would be wrong in a
            # way no metric would reveal.
            raise RuntimeError(
                f"{truncated_windows} time window(s) hit the {LEDGER_LIMIT}-row "
                "cap, so history is incomplete. Use a shorter WINDOW."
            )
        return rows

    def sensor_history(
        self, machine_id: str, since: datetime.datetime, until: datetime.datetime
    ) -> list[dict]:
        """Every reading for one machine in the window, walked in slices.

        Same windowing as the ledger, and for the same reason: one
        machine emitting three sensors a tick fills the response cap
        quickly, and a silently truncated history would make a healthy
        machine look like it changed.
        """
        rows: list[dict] = []
        cursor = since
        window = datetime.timedelta(days=1)

        while cursor < until:
            slice_end = min(cursor + window, until)
            page = self._get(
                "/sensor-readings",
                machine_id=machine_id,
                since=cursor.isoformat(),
                until=slice_end.isoformat(),
                limit=SENSOR_LIMIT,
            )
            if len(page) >= SENSOR_LIMIT:
                raise RuntimeError(
                    f"a sensor window hit the {SENSOR_LIMIT}-row cap for machine "
                    f"{machine_id}; history would have holes. Use a shorter window."
                )
            rows.extend(page)
            cursor = slice_end
        return rows

    def unmet_demand(
        self, since: datetime.datetime, until: datetime.datetime
    ) -> list[dict]:
        """Demand that arrived and could not be served, in the window.

        Windowed like the ledger, and for the same reason — a silently
        truncated page would leave holes in the very correction this
        exists to apply.
        """
        rows: list[dict] = []
        cursor = since
        while cursor < until:
            slice_end = min(cursor + datetime.timedelta(days=1), until)
            page = self._get(
                "/unmet-demand",
                since=cursor.isoformat(),
                until=slice_end.isoformat(),
                limit=LEDGER_LIMIT,
            )
            if len(page) >= LEDGER_LIMIT:
                raise RuntimeError(
                    f"an unmet-demand window hit the {LEDGER_LIMIT}-row cap; "
                    "history would have holes. Use a shorter window."
                )
            rows.extend(page)
            cursor = slice_end
        return rows

    def ledger_history(
        self, since: datetime.datetime, until: datetime.datetime
    ) -> list[dict]:
        """Every transaction in the window, of any type.

        Staleness asks "when did a person last write anything down
        here", so a restock counts as much as a sale — unlike the
        forecasting path, which wants sales only.
        """
        rows: list[dict] = []
        cursor = since
        while cursor < until:
            slice_end = min(cursor + WINDOW, until)
            page = self._get(
                "/transactions",
                since=cursor.isoformat(),
                until=slice_end.isoformat(),
                limit=LEDGER_LIMIT,
            )
            if len(page) >= LEDGER_LIMIT:
                raise RuntimeError(
                    f"a ledger window hit the {LEDGER_LIMIT}-row cap, so the "
                    "gaps would be imaginary. Use a shorter WINDOW."
                )
            rows.extend(page)
            cursor = slice_end
        return rows

    def stock_checks(self, machine_id: str | None = None) -> list[dict]:
        """Physical counts, newest first.

        There is no `since` filter on the endpoint, so this takes the
        newest page rather than pretending to window. The estimator only
        needs the most recent count per position, which is at the front.
        """
        return self._get("/stock-checks", machine_id=machine_id, limit=2000)

    def open_alerts(self, alert_type: str | None = None) -> list[dict]:
        return self._get("/alerts", status="open", alert_type=alert_type)

    # --- writes ---

    def create_stock_estimate(self, estimate: dict) -> dict:
        response = self._http.post(
            "/stock-estimates",
            json=estimate,
            headers={"Authorization": f"Bearer {self._token}"},
        )
        if not response.is_success:
            raise ApiError("POST", "/stock-estimates", response)
        return response.json()

    def create_alert(self, alert: dict) -> dict:
        response = self._http.post(
            "/alerts",
            json=alert,
            headers={"Authorization": f"Bearer {self._token}"},
        )
        if not response.is_success:
            raise ApiError("POST", "/alerts", response)
        return response.json()
