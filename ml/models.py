"""Forecasting models.

Three of them, on purpose:

`MeanForecaster` predicts the training mean, forever. It is not meant to
be good — it is the floor. Any model that cannot beat it has learned
nothing at all.

`SeasonalAverageForecaster` predicts the average of matching
(day-type, hour) buckets. For demand driven by opening hours and lunch
breaks this is a genuinely strong model, and it is the one to beat.

`GradientBoostingForecaster` fits scikit-learn on calendar features. It
can express interactions the seasonal average cannot, at the cost of
needing enough history and being far slower to fit.

Reporting all three is the point. A single model with a plausible error
number tells you nothing; the comparison is what says whether the
complexity earned its place.
"""

from __future__ import annotations

import datetime
from collections import defaultdict

from ml.data import DemandSeries
from ml.features import feature_matrix


class Forecaster:
    """Common interface: fit on a series, predict for future moments."""

    name = "abstract"

    def fit(self, series: DemandSeries) -> "Forecaster":  # pragma: no cover
        raise NotImplementedError

    def predict(
        self, moments: list[datetime.datetime]
    ) -> list[float]:  # pragma: no cover
        raise NotImplementedError

    def predict_series(self, series: DemandSeries) -> list[float]:
        return self.predict(series.moments())

    @staticmethod
    def _clip(values: list[float]) -> list[float]:
        """Demand cannot be negative, whatever the maths says."""
        return [max(0.0, value) for value in values]


class MeanForecaster(Forecaster):
    """The floor: one number, repeated."""

    name = "mean"

    def __init__(self) -> None:
        self._mean = 0.0

    def fit(self, series: DemandSeries) -> "MeanForecaster":
        self._mean = series.mean
        return self

    def predict(self, moments: list[datetime.datetime]) -> list[float]:
        return self._clip([self._mean] * len(moments))


class SeasonalAverageForecaster(Forecaster):
    """Average demand for this kind of hour.

    Buckets are grouped by (is_weekend, hour). Weekday and weekend are
    kept apart because a Tuesday lunch and a Sunday lunch are different
    events; using the exact weekday instead would split the data seven
    ways and leave too few samples per bucket on a short history.

    Unseen combinations fall back to the overall mean, so a forecast for
    a Sunday never seen in training returns something sane rather than
    zero.
    """

    name = "seasonal_average"

    def __init__(self) -> None:
        self._by_slot: dict[tuple[bool, int], float] = {}
        self._fallback = 0.0

    @staticmethod
    def _slot(moment: datetime.datetime) -> tuple[bool, int]:
        return (moment.weekday() >= 5, moment.hour)

    def fit(self, series: DemandSeries) -> "SeasonalAverageForecaster":
        grouped: dict[tuple[bool, int], list[float]] = defaultdict(list)
        for moment, quantity in zip(series.moments(), series.quantities):
            grouped[self._slot(moment)].append(quantity)

        self._by_slot = {
            slot: sum(values) / len(values) for slot, values in grouped.items()
        }
        self._fallback = series.mean
        return self

    def predict(self, moments: list[datetime.datetime]) -> list[float]:
        return self._clip(
            [self._by_slot.get(self._slot(m), self._fallback) for m in moments]
        )


class GradientBoostingForecaster(Forecaster):
    """scikit-learn gradient boosting on calendar features.

    scikit-learn is imported lazily so the rest of the package — the
    baselines, the data handling, the alert logic — stays usable and
    testable without it installed.
    """

    name = "gradient_boosting"

    def __init__(self, **kwargs: object) -> None:
        # Shallow trees and few of them: the signal is a smooth daily
        # shape, and a deep forest on a few hundred rows memorises noise.
        self._params = {
            "n_estimators": 150,
            "max_depth": 3,
            "learning_rate": 0.08,
            "random_state": 0,
            **kwargs,
        }
        self._model = None
        self._fallback = 0.0

    def fit(self, series: DemandSeries) -> "GradientBoostingForecaster":
        from sklearn.ensemble import GradientBoostingRegressor

        self._fallback = series.mean
        rows = feature_matrix(series.moments())
        if len(set(series.quantities)) <= 1:
            # A constant target makes the fit meaningless; fall back.
            self._model = None
            return self

        self._model = GradientBoostingRegressor(**self._params)
        self._model.fit(rows, series.quantities)
        return self

    def predict(self, moments: list[datetime.datetime]) -> list[float]:
        if self._model is None:
            return self._clip([self._fallback] * len(moments))
        return self._clip(list(self._model.predict(feature_matrix(moments))))


def default_forecasters() -> list[Forecaster]:
    """The models a report compares, cheapest first."""
    return [MeanForecaster(), SeasonalAverageForecaster(), GradientBoostingForecaster()]
