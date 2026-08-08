"""Measuring whether a forecast is any good.

The split is always in time order. Shuffling a time series lets a model
train on the future and score beautifully on a forecast it could never
have made — the single easiest way to fool yourself in forecasting work.

Metrics are reported next to a baseline rather than alone. "MAE 0.42"
means nothing on its own; demand averaging 0.5 units an hour makes 0.42
terrible, and demand averaging 40 makes it excellent. `skill` states the
comparison directly: the fraction of the baseline's error removed, where
0 means no better than the baseline and negative means worse. It reads
`n/a` when the baseline was perfect, because the ratio is then undefined
and a printed 0.0 would look like parity with it.

MAPE is deliberately absent. Demand series are full of zero hours, and
percentage error divides by the actual — so a single quiet hour produces
an infinite score. It is the wrong metric for intermittent demand.
"""

from dataclasses import dataclass

from ml.data import DemandSeries, train_test_split
from ml.models import Forecaster, SeasonalAverageForecaster, default_forecasters


def mean_absolute_error(actual: list[float], predicted: list[float]) -> float:
    if not actual:
        return 0.0
    return sum(abs(a - p) for a, p in zip(actual, predicted)) / len(actual)


def root_mean_squared_error(actual: list[float], predicted: list[float]) -> float:
    if not actual:
        return 0.0
    return (sum((a - p) ** 2 for a, p in zip(actual, predicted)) / len(actual)) ** 0.5


def bias(actual: list[float], predicted: list[float]) -> float:
    """Mean signed error: negative means the model under-forecasts.

    Worth watching separately from MAE, because a model fitted on
    stockout-censored sales is expected to run low, and MAE hides the
    direction.
    """
    if not actual:
        return 0.0
    return sum(p - a for a, p in zip(actual, predicted)) / len(actual)


@dataclass
class ModelScore:
    model: str
    mae: float
    rmse: float
    bias: float
    # None when the baseline scored a perfect zero, which makes the ratio
    # undefined. Reporting 0.0 there would read as "level with the
    # baseline" when the model may be far worse than a perfect one.
    skill_vs_baseline: float | None

    def line(self) -> str:
        skill = (
            "   n/a" if self.skill_vs_baseline is None
            else f"{self.skill_vs_baseline:+6.1%}"
        )
        return (
            f"{self.model:<20} MAE {self.mae:6.3f}  RMSE {self.rmse:6.3f}  "
            f"bias {self.bias:+6.3f}  skill {skill}"
        )


@dataclass
class BacktestReport:
    series_count: int
    train_buckets: int
    test_buckets: int
    mean_demand: float
    zero_fraction: float
    scores: list[ModelScore]

    def best(self) -> ModelScore | None:
        return min(self.scores, key=lambda s: s.mae) if self.scores else None

    def render(self) -> str:
        lines = [
            f"series            {self.series_count}",
            f"train buckets     {self.train_buckets}",
            f"test buckets      {self.test_buckets}",
            f"mean demand/hour  {self.mean_demand:.3f}",
            f"zero-hour share   {self.zero_fraction:.1%}",
            "",
        ]
        lines.extend(score.line() for score in self.scores)
        best = self.best()
        if best is not None:
            lines.append("")
            lines.append(f"best by MAE: {best.model}")
        return "\n".join(lines)


def backtest(
    series_by_key: dict,
    *,
    test_buckets: int,
    forecasters: list[Forecaster] | None = None,
    baseline: Forecaster | None = None,
) -> BacktestReport:
    """Fit every model on each series' past and score it on the held-out tail.

    Each series is fitted separately — one machine's lunch rush says
    little about another's — and the errors are pooled across series so
    the report describes the fleet.
    """
    usable = [s for s in series_by_key.values() if len(s) > test_buckets + 1]
    if not usable:
        raise ValueError(
            "no series long enough to backtest; generate more history "
            f"(need more than {test_buckets + 1} buckets)"
        )

    candidates = forecasters if forecasters is not None else default_forecasters()
    baseline_model = baseline if baseline is not None else SeasonalAverageForecaster()

    actuals: list[float] = []
    predictions: dict[str, list[float]] = {m.name: [] for m in candidates}
    baseline_predictions: list[float] = []

    for series in usable:
        train, test = train_test_split(series, test_buckets)
        actuals.extend(test.quantities)

        baseline_predictions.extend(
            _fresh(baseline_model).fit(train).predict_series(test)
        )
        for model in candidates:
            predictions[model.name].extend(
                _fresh(model).fit(train).predict_series(test)
            )

    baseline_mae = mean_absolute_error(actuals, baseline_predictions)
    scores = [
        ModelScore(
            model=name,
            mae=mean_absolute_error(actuals, predicted),
            rmse=root_mean_squared_error(actuals, predicted),
            bias=bias(actuals, predicted),
            skill_vs_baseline=(
                None
                if baseline_mae == 0
                else 1.0 - mean_absolute_error(actuals, predicted) / baseline_mae
            ),
        )
        for name, predicted in predictions.items()
    ]

    pooled = [q for s in usable for q in s.quantities]
    return BacktestReport(
        series_count=len(usable),
        train_buckets=len(usable[0]) - test_buckets,
        test_buckets=test_buckets,
        mean_demand=sum(pooled) / len(pooled) if pooled else 0.0,
        zero_fraction=(
            sum(1 for q in pooled if q == 0) / len(pooled) if pooled else 0.0
        ),
        scores=sorted(scores, key=lambda s: s.mae),
    )


def _fresh(model: Forecaster) -> Forecaster:
    """A clean instance, so one series' fit cannot leak into the next."""
    return type(model)()
