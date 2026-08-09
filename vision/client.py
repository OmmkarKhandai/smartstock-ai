"""The API calls the vision job needs.

Small on purpose: sign in, find the position and product to check
against, and post the count. Everything else — comparing with expected
stock, deciding whether the gap matters, raising the alert — already
exists on the server and is not reimplemented here.
"""

from typing import Any

import httpx

DEFAULT_BASE_URL = "http://localhost:8000"


class ApiError(RuntimeError):
    def __init__(self, method: str, path: str, response: httpx.Response) -> None:
        super().__init__(
            f"{method} {path} -> {response.status_code}: {response.text[:300]}"
        )
        self.status_code = response.status_code


class VisionClient:
    def __init__(self, base_url: str = DEFAULT_BASE_URL, timeout: float = 30.0) -> None:
        self._http = httpx.Client(base_url=base_url, timeout=timeout)
        self._token: str | None = None

    def __enter__(self) -> "VisionClient":
        return self

    def __exit__(self, *_exc: object) -> None:
        self._http.close()

    @property
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"} if self._token else {}

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        response = self._http.request(method, path, headers=self._headers, **kwargs)
        if not response.is_success:
            raise ApiError(method, path, response)
        return response.json()

    def health(self) -> bool:
        try:
            return self._http.get("/health").is_success
        except httpx.HTTPError:
            return False

    def login(self, email: str, password: str, tenant_id: str | None = None) -> None:
        payload: dict[str, Any] = {"email": email, "password": password}
        if tenant_id:
            payload["tenant_id"] = tenant_id
        body = self._request("POST", "/auth/login", json=payload)
        # Bearer, not the cookie the same response also sets: this is a
        # machine client, so nothing about its requests is ambient and
        # the CSRF check does not apply.
        self._token = body["access_token"]

    def machines(self) -> list[dict]:
        return self._request("GET", "/machines")

    def positions(self, machine_id: str | None = None) -> list[dict]:
        params = {"machine_id": machine_id} if machine_id else None
        return self._request("GET", "/positions", params=params)

    def products(self) -> list[dict]:
        return self._request("GET", "/products")

    def post_stock_check(
        self,
        *,
        machine_id: str,
        storage_position_id: str,
        product_id: str,
        counted_units: int,
        confidence: float | None,
    ) -> dict:
        return self._request(
            "POST",
            "/stock-checks",
            json={
                "machine_id": machine_id,
                "storage_position_id": storage_position_id,
                "product_id": product_id,
                "source": "vision",
                "counted_units": counted_units,
                "confidence": confidence,
            },
        )

    def open_discrepancies(self) -> list[dict]:
        return self._request(
            "GET",
            "/alerts",
            params={"status": "open", "alert_type": "stock_discrepancy"},
        )
