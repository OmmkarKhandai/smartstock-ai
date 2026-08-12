"""When a location is actually open, and how to measure across it.

Both M11 jobs need this and neither owns it. `staleness` asks how long a
counter has been quiet; `estimate` asks how much it sold in that time.
Both have to skip the hours the shop was shut, and both were walking the
clock hour by hour to do it — the same loop, written twice, with the two
copies free to disagree about what a trading hour is.

The walk is hour by hour rather than arithmetic on the total because a
gap can begin mid-hour, cross a closing time, and end mid-hour several
days later. There is no closed form for that which stays readable.
"""

import datetime
from collections import Counter
from typing import Iterator

# An hour of the day counts as open if it carries at least this share of
# the busiest hour's entries. Without a floor, one 3am delivery would
# make 3am a trading hour forever; with too high a floor, the quiet end
# of the day drops out and closing time looks like silence.
OPEN_HOUR_SHARE = 0.10


def open_hours(times: list[datetime.datetime]) -> set[int]:
    """Which hours of the day this location is normally active in."""
    counts = Counter(moment.hour for moment in times)
    if not counts:
        return set()
    busiest = max(counts.values())
    return {
        hour for hour, count in counts.items() if count >= busiest * OPEN_HOUR_SHARE
    }


def walk_open_hours(
    start: datetime.datetime, end: datetime.datetime, hours: set[int]
) -> Iterator[tuple[int, float]]:
    """Yield (hour of day, fraction of that hour) for open hours only.

    Closed hours are skipped rather than yielded as zero, so a caller
    cannot accidentally count them by forgetting to check.
    """
    if end <= start or not hours:
        return

    cursor = start
    while cursor < end:
        boundary = (cursor + datetime.timedelta(hours=1)).replace(
            minute=0, second=0, microsecond=0
        )
        slice_end = min(boundary, end)
        if cursor.hour in hours:
            yield cursor.hour, (slice_end - cursor).total_seconds() / 3600.0
        cursor = slice_end


def active_hours_between(
    start: datetime.datetime, end: datetime.datetime, hours: set[int]
) -> float:
    """Hours between two moments, counting only open hours of the day."""
    return sum(fraction for _hour, fraction in walk_open_hours(start, end, hours))
