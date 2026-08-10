"""Noticing that a manual location has gone quiet.

M11 step 3. This is the boring half of the problem and it is built
first, deliberately: a shopkeeper who has recorded nothing since nine in
the morning is very likely still selling, and saying so needs no model
at all. Step 4's estimator has to beat this to be worth its cost — the
same discipline that revealed, in M6, that gradient boosting lost to a
seasonal average by 20.7%.

**Only MANUAL locations.** A vending machine that stops reporting is a
broken machine, which is M7's job. A counter that stops reporting is a
busy person, which is this one's.

**The threshold is each location's own history, not a fixed number.** A
counter on a market street records something every ten minutes; a godown
records something twice a week. Both are healthy, so the question is not
"has it been more than N hours" but "has it been longer than this place
usually goes".

**Quiet time is counted in trading hours only.** The first attempt at
this compared the current gap against a high percentile of all past
gaps, on the reasoning that a shop's overnight gaps are in its own
history and would raise the threshold by themselves. That reasoning was
wrong, and a test caught it: a shop trading every fifteen minutes for
twelve hours has about 280 daytime gaps and 5 overnight ones, so the
overnight gaps are under 2% of the distribution and the 95th percentile
never sees them. The shop would have been nagged every night.

So elapsed time is measured only across hours when this location is
normally open, which is read off its own history. A quiet night
contributes almost nothing, no opening times had to be configured, and
the number quoted back to a person — "quiet for 4 trading hours" — is
one they can check against their own morning.
"""

import datetime
from collections import Counter
from dataclasses import dataclass

STALENESS_ALERT_TYPE = "recording_gap"

# The percentile of a location's own past gaps that counts as "longer
# than it usually goes".
QUIET_PERCENTILE = 0.95

# An hour of the day counts as open if it carries at least this share of
# the busiest hour's entries. Without a floor, one 3am delivery would
# make 3am a trading hour forever; with too high a floor, the quiet end
# of the day drops out and closing time looks like silence.
OPEN_HOUR_SHARE = 0.10

# Below this, there is not enough history to have an opinion. Two gaps
# describe nothing, and firing on them would teach people to ignore this.
MIN_GAPS = 8

# A floor under the learned threshold. A busy counter's 95th-percentile
# gap might be twenty minutes, and nagging someone twenty minutes after
# their last entry is how an alert becomes noise.
MIN_QUIET_HOURS = 3.0

# Past this multiple of the threshold it stops looking like a busy
# morning and starts looking like a day nobody wrote anything down.
CRITICAL_MULTIPLE = 2.0


def open_hours(times: list[datetime.datetime]) -> set[int]:
    """Which hours of the day this location is normally active in."""
    counts = Counter(moment.hour for moment in times)
    if not counts:
        return set()
    busiest = max(counts.values())
    return {
        hour
        for hour, count in counts.items()
        if count >= busiest * OPEN_HOUR_SHARE
    }


def active_hours_between(
    start: datetime.datetime, end: datetime.datetime, hours: set[int]
) -> float:
    """Hours between two moments, counting only open hours of the day.

    Walks clock hour by clock hour rather than doing arithmetic on the
    total, because a gap can start mid-hour, span a closing time, and end
    mid-hour days later.
    """
    if end <= start or not hours:
        return 0.0

    total = 0.0
    cursor = start
    while cursor < end:
        next_boundary = (cursor + datetime.timedelta(hours=1)).replace(
            minute=0, second=0, microsecond=0
        )
        slice_end = min(next_boundary, end)
        if cursor.hour in hours:
            total += (slice_end - cursor).total_seconds() / 3600.0
        cursor = slice_end
    return total


@dataclass(frozen=True)
class StalenessReport:
    machine_id: str
    machine_name: str
    # None when there was not enough history to judge.
    hours_since_last: float | None
    threshold_hours: float | None
    gaps_seen: int

    @property
    def is_stale(self) -> bool:
        if self.hours_since_last is None or self.threshold_hours is None:
            return False
        return self.hours_since_last > self.threshold_hours

    @property
    def severity(self) -> str | None:
        if not self.is_stale:
            return None
        assert self.hours_since_last is not None and self.threshold_hours is not None
        over = self.hours_since_last / self.threshold_hours
        return "warning" if over < CRITICAL_MULTIPLE else "critical"

    def describe(self) -> str:
        if self.hours_since_last is None:
            return f"not enough history yet ({self.gaps_seen} gaps seen)"
        state = "quiet" if self.is_stale else "ok"
        return (
            f"{state}: {self.hours_since_last:.1f} trading hours since the last "
            f"entry, usually goes at most {self.threshold_hours:.1f}"
        )

    def message(self) -> str:
        assert self.hours_since_last is not None and self.threshold_hours is not None
        return (
            f"{self.machine_name}: nothing recorded for "
            f"{self.hours_since_last:.1f} trading hours, and it usually goes at "
            f"most {self.threshold_hours:.1f}. Sales made and not written down "
            f"leave stock looking fuller than it is."
        )


def percentile(values: list[float], fraction: float) -> float:
    """Nearest-rank percentile.

    No interpolation on purpose: with a handful of gaps, an interpolated
    value invents a gap that never happened, and this number is quoted
    back to a person as "it usually goes at most N hours".
    """
    if not values:
        raise ValueError("no values")
    ordered = sorted(values)
    rank = max(1, min(len(ordered), round(fraction * len(ordered))))
    return ordered[rank - 1]


def gaps_in_hours(
    times: list[datetime.datetime], hours: set[int] | None = None
) -> list[float]:
    """Trading hours between consecutive recorded events, in time order."""
    ordered = sorted(times)
    if hours is None:
        hours = open_hours(ordered)
    return [
        active_hours_between(earlier, later, hours)
        for earlier, later in zip(ordered, ordered[1:])
    ]


def assess_location(
    machine_id: str,
    machine_name: str,
    recorded_at: list[datetime.datetime],
    now: datetime.datetime,
) -> StalenessReport:
    """Has this location gone quiet for longer than it usually does?"""
    ordered = sorted(recorded_at)
    hours = open_hours(ordered)
    gaps = gaps_in_hours(ordered, hours)

    if len(gaps) < MIN_GAPS:
        return StalenessReport(
            machine_id=machine_id,
            machine_name=machine_name,
            hours_since_last=None,
            threshold_hours=None,
            gaps_seen=len(gaps),
        )

    return StalenessReport(
        machine_id=machine_id,
        machine_name=machine_name,
        hours_since_last=active_hours_between(ordered[-1], now, hours),
        threshold_hours=max(percentile(gaps, QUIET_PERCENTILE), MIN_QUIET_HOURS),
        gaps_seen=len(gaps),
    )


def staleness_alerts_to_raise(
    reports: list[StalenessReport], open_alerts: list[dict]
) -> list[dict]:
    """Which quiet locations deserve a new alert.

    Same de-duplication as low stock and maintenance: a location already
    carrying an open gap alert is skipped, because a shop that stays
    quiet all afternoon would otherwise collect an alert per run and
    bury the one that mattered.
    """
    already_open = {
        alert["machine_id"]
        for alert in open_alerts
        if alert.get("alert_type") == STALENESS_ALERT_TYPE and alert.get("machine_id")
    }

    return [
        {
            "alert_type": STALENESS_ALERT_TYPE,
            "severity": report.severity,
            "message": report.message(),
            "machine_id": report.machine_id,
        }
        for report in reports
        if report.severity is not None and report.machine_id not in already_open
    ]
