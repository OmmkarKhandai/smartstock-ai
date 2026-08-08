"""Calendar features.

Vending demand is driven almost entirely by *when* it is: the hour of the
day and whether it is a weekday. So the features are calendar facts about
a bucket, not lagged sales.

Hour and day-of-week are encoded as sine/cosine pairs rather than plain
integers. Hour 23 and hour 0 are adjacent in reality but 23 apart as
numbers, and a model given the integer has to waste capacity learning
that midnight wraps. A pair of circular coordinates makes it obvious.
"""

import datetime
import math

FEATURE_NAMES = (
    "hour_sin",
    "hour_cos",
    "dow_sin",
    "dow_cos",
    "is_weekend",
    "is_working_hours",
)


def features_for(moment: datetime.datetime) -> list[float]:
    """The feature row for a single bucket."""
    hour_angle = 2 * math.pi * (moment.hour + moment.minute / 60.0) / 24.0
    dow_angle = 2 * math.pi * moment.weekday() / 7.0
    return [
        math.sin(hour_angle),
        math.cos(hour_angle),
        math.sin(dow_angle),
        math.cos(dow_angle),
        1.0 if moment.weekday() >= 5 else 0.0,
        1.0 if 8 <= moment.hour < 18 else 0.0,
    ]


def feature_matrix(moments: list[datetime.datetime]) -> list[list[float]]:
    return [features_for(moment) for moment in moments]
