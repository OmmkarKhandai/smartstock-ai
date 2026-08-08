"""In-process metrics in Prometheus text format.

Hand-rolled rather than pulling in `prometheus-client`. M10 made a point
of keeping the API image lean, and what is needed here is a counter and
one histogram — a few dozen lines against a dependency and its
transitive tail. A deployment that outgrows this should swap in the real
client or an OpenTelemetry exporter rather than grow this file.

**Labels never include the tenant.** Two reasons, and either alone would
be enough. Cardinality: one time series per tenant per endpoint per
status turns a handful of series into thousands, and that is how a
metrics backend falls over. Disclosure: `/metrics` is scraped without
authentication, so a tenant label publishes the customer list to anyone
who can reach the port.

Paths are recorded as their **route template** (`/machines/{machine_id}`),
not the requested URL. Otherwise every id ever requested becomes its own
series, which is the same cardinality problem wearing a different hat.
"""

import threading
import time
from collections import defaultdict

# Seconds. Chosen around what this API actually does: most requests are
# a couple of queries and land under 100ms, and anything past a second
# is worth seeing separately.
LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)


class Metrics:
    """Counters and a latency histogram, safe to update from any thread.

    FastAPI runs sync endpoints in a worker threadpool, so two requests
    really can land here at once. A dict update is not atomic across
    read-modify-write, hence the lock; it is held for a few arithmetic
    operations and never across I/O.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._requests: dict[tuple[str, str, int], int] = defaultdict(int)
        self._exceptions: dict[tuple[str, str], int] = defaultdict(int)
        self._bucket_counts: dict[tuple[str, str], list[int]] = {}
        self._sum: dict[tuple[str, str], float] = defaultdict(float)
        self._count: dict[tuple[str, str], int] = defaultdict(int)
        self._started = time.time()

    def observe_request(
        self, method: str, route: str, status: int, seconds: float
    ) -> None:
        """Record one request.

        Buckets are stored cumulatively — every edge at or above the
        observation is incremented — because that is the shape Prometheus
        wants and converting later is one more place to get it wrong.
        """
        key = (method, route)
        with self._lock:
            self._requests[(method, route, status)] += 1
            self._sum[key] += seconds
            self._count[key] += 1
            buckets = self._bucket_counts.setdefault(
                key, [0] * len(LATENCY_BUCKETS)
            )
            for index, edge in enumerate(LATENCY_BUCKETS):
                if seconds <= edge:
                    buckets[index] += 1

    def observe_exception(self, method: str, route: str) -> None:
        with self._lock:
            self._exceptions[(method, route)] += 1

    def reset(self) -> None:
        """Only for tests — a live process must never lose its counters."""
        with self._lock:
            self._requests.clear()
            self._exceptions.clear()
            self._bucket_counts.clear()
            self._sum.clear()
            self._count.clear()

    def render(self) -> str:
        """Prometheus text exposition format."""
        with self._lock:
            requests = dict(self._requests)
            exceptions = dict(self._exceptions)
            buckets = {k: list(v) for k, v in self._bucket_counts.items()}
            sums = dict(self._sum)
            counts = dict(self._count)
        uptime = time.time() - self._started

        lines: list[str] = [
            "# HELP smartstock_requests_total HTTP requests handled.",
            "# TYPE smartstock_requests_total counter",
        ]
        for (method, route, status), value in sorted(requests.items()):
            lines.append(
                f'smartstock_requests_total{{method="{method}",'
                f'route="{_escape(route)}",status="{status}"}} {value}'
            )

        lines += [
            "# HELP smartstock_unhandled_exceptions_total Requests that raised.",
            "# TYPE smartstock_unhandled_exceptions_total counter",
        ]
        for (method, route), value in sorted(exceptions.items()):
            lines.append(
                f'smartstock_unhandled_exceptions_total{{method="{method}",'
                f'route="{_escape(route)}"}} {value}'
            )

        lines += [
            "# HELP smartstock_request_duration_seconds Request latency.",
            "# TYPE smartstock_request_duration_seconds histogram",
        ]
        for key in sorted(buckets):
            method, route = key
            label = f'method="{method}",route="{_escape(route)}"'
            # Emitted as stored. `observe_request` already increments
            # every bucket whose edge the observation falls under, so
            # these counts are cumulative in the sense Prometheus means.
            # Summing them again here produced buckets larger than the
            # +Inf total — an invalid histogram, and one that quietly
            # inflates every latency quantile drawn from it.
            for edge, value in zip(LATENCY_BUCKETS, buckets[key]):
                lines.append(
                    f"smartstock_request_duration_seconds_bucket"
                    f'{{{label},le="{edge}"}} {value}'
                )
            lines.append(
                f'smartstock_request_duration_seconds_bucket{{{label},le="+Inf"}} '
                f"{counts[key]}"
            )
            lines.append(
                f"smartstock_request_duration_seconds_sum{{{label}}} {sums[key]:.6f}"
            )
            lines.append(
                f"smartstock_request_duration_seconds_count{{{label}}} {counts[key]}"
            )

        lines += [
            "# HELP smartstock_uptime_seconds Seconds since this process started.",
            "# TYPE smartstock_uptime_seconds gauge",
            f"smartstock_uptime_seconds {uptime:.3f}",
        ]
        return "\n".join(lines) + "\n"


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "")


# One instance for the process. Metrics are per-process by design; with
# several replicas the scraper aggregates across them.
metrics = Metrics()
