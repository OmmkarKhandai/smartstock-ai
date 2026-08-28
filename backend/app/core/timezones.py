"""The one definition of what a tenant's timezone is.

A sibling of `money.py` and `quantity.py`, and here for the same reason:
one place decides what the value may be, so the model, the schema and
the report cannot drift apart on it.

**IANA names, not offsets.** "Asia/Kolkata", never "+05:30". An offset is
a fact about one instant, not about a place: anywhere observing daylight
saving changes offset twice a year, so a report pinned to one would
silently slide by an hour each spring and hand a shopkeeper two days
that overlap. The name carries the rules; the offset is only ever the
answer for a particular moment.

**UTC is the default**, which is exactly what the takings report did
before tenants had a timezone at all. That is deliberate: nothing moves
for an existing tenant until someone sets their own zone on purpose, so
adding this could not change a number anyone had already seen.

**No tzdata dependency.** `zoneinfo` reads the system tz database, which
is present in `python:3.12-slim` — verified in the image itself, not
assumed, because "works in the venv" is how this project's CI went red
for weeks once already.
"""

import zoneinfo

DEFAULT_TIMEZONE = "UTC"

# Longest IANA name in the database is comfortably under this; the
# column is sized to match so an invalid value cannot be stored even if
# it somehow got past validation.
MAX_TIMEZONE_LENGTH = 64


def is_valid_timezone(name: str) -> bool:
    """Is this a timezone name the system actually knows?

    Checked against the tz database rather than a regex. A name that
    merely *looks* like "Area/City" is not enough — Postgres has to
    recognise it too when the takings report converts with AT TIME ZONE,
    and an unknown name there is an error at query time, which is a
    much worse place to find out.
    """
    if not name or len(name) > MAX_TIMEZONE_LENGTH:
        return False
    try:
        zoneinfo.ZoneInfo(name)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        return False
    return True
