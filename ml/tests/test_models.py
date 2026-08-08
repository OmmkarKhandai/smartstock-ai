"""Tests for the forecasters and the backtest harness."""

import datetime
import math
import random

from ml.backtest import backtest, bias, mean_absolute_error, root_mean_squared_error
from ml.data import DemandSeries, SeriesKey
from ml.features import FEATURE_NAMES, features_for
from ml.models import (
    GradientBoostingForecaster,
    MeanForecaster,
    SeasonalAverageForecaster,
)

HOUR = datetime.timedelta(hours=1)
# A Monday, so weekday/weekend behaviour is predictable.
BASE = datetime.datetime(2026, 8, 3, 0, 0, tzinfo=datetime.timezone.utc)


def daily_shape_series(days: int = 14) -> DemandSeries:
    """Hourly demand with a clean lunch peak and a quiet night.

    Noise-free, so the seasonal baseline can reproduce it exactly. That
    makes it useful for testing that a model *learns the shape*, and
    useless for testing skill ratios — see noisy_series below.
    """
    quantities = []
    for hour_index in range(days * 24):
        moment = BASE + hour_index * HOUR
        peak = 10.0 if 11 <= moment.hour <= 13 else 2.0
        weekend = 0.3 if moment.weekday() >= 5 else 1.0
        quantities.append(peak * weekend)
    return DemandSeries(SeriesKey("m1", "p1"), BASE, HOUR, quantities)


def noisy_series(days: int = 14, seed: int = 11) -> DemandSeries:
    """The same shape with noise, so no model scores a perfect zero.

    Skill is a ratio against the baseline's error, so it is only defined
    when that error is non-zero — which real data always guarantees and
    a synthetic series does not.
    """
    rng = random.Random(seed)
    base = daily_shape_series(days)
    return DemandSeries(
        base.key,
        base.start,
        base.bucket,
        [max(0.0, q + rng.gauss(0.0, 1.5)) for q in base.quantities],
    )


# --- features -----------------------------------------------------------


def test_a_feature_row_matches_the_declared_names():
    assert len(features_for(BASE)) == len(FEATURE_NAMES)


def test_midnight_and_23h_are_adjacent_in_feature_space():
    """The reason hour is encoded as sine/cosine instead of an integer."""
    midnight = features_for(BASE)
    eleven_pm = features_for(BASE + 23 * HOUR)
    midday = features_for(BASE + 12 * HOUR)

    def distance(a, b):
        return math.dist(a[:2], b[:2])

    assert distance(midnight, eleven_pm) < distance(midnight, midday)


def test_weekend_and_working_hours_flags():
    saturday_night = features_for(BASE + (5 * 24 + 22) * HOUR)
    monday_midday = features_for(BASE + 12 * HOUR)

    assert saturday_night[4] == 1.0 and saturday_night[5] == 0.0
    assert monday_midday[4] == 0.0 and monday_midday[5] == 1.0


# --- metrics ------------------------------------------------------------


def test_metrics_on_a_perfect_forecast_are_zero():
    actual = [1.0, 2.0, 3.0]

    assert mean_absolute_error(actual, actual) == 0.0
    assert root_mean_squared_error(actual, actual) == 0.0
    assert bias(actual, actual) == 0.0


def test_bias_is_negative_when_under_forecasting():
    assert bias([10.0, 10.0], [8.0, 8.0]) == -2.0


def test_rmse_punishes_large_errors_more_than_mae():
    actual, predicted = [0.0, 0.0, 0.0, 10.0], [0.0, 0.0, 0.0, 0.0]

    assert root_mean_squared_error(actual, predicted) > mean_absolute_error(
        actual, predicted
    )


def test_metrics_on_empty_input_are_zero():
    assert mean_absolute_error([], []) == 0.0
    assert root_mean_squared_error([], []) == 0.0


# --- forecasters --------------------------------------------------------


def test_the_mean_forecaster_predicts_one_number():
    model = MeanForecaster().fit(daily_shape_series())

    predictions = model.predict([BASE, BASE + 12 * HOUR])

    assert predictions[0] == predictions[1]


def test_the_seasonal_model_learns_the_lunch_peak():
    model = SeasonalAverageForecaster().fit(daily_shape_series())

    midday = model.predict([BASE + 12 * HOUR])[0]
    small_hours = model.predict([BASE + 3 * HOUR])[0]

    assert midday > small_hours * 3


def test_the_seasonal_model_learns_that_weekends_are_quieter():
    model = SeasonalAverageForecaster().fit(daily_shape_series())

    weekday_lunch = model.predict([BASE + 12 * HOUR])[0]
    weekend_lunch = model.predict([BASE + (5 * 24 + 12) * HOUR])[0]

    assert weekend_lunch < weekday_lunch


def test_an_unseen_slot_falls_back_to_the_mean_not_zero():
    weekdays_only = DemandSeries(
        SeriesKey("m", "p"), BASE, HOUR, [5.0] * 24  # one Monday
    )
    model = SeasonalAverageForecaster().fit(weekdays_only)

    saturday = model.predict([BASE + (5 * 24 + 12) * HOUR])[0]

    assert saturday == 5.0


def test_forecasts_are_never_negative():
    """Demand cannot be negative, whatever the model extrapolates."""
    declining = DemandSeries(
        SeriesKey("m", "p"), BASE, HOUR, [0.0] * 48
    )
    for model in (MeanForecaster(), SeasonalAverageForecaster()):
        predictions = model.fit(declining).predict([BASE + 100 * HOUR])
        assert all(p >= 0 for p in predictions)


def test_gradient_boosting_learns_the_shape_too():
    model = GradientBoostingForecaster().fit(daily_shape_series())

    midday = model.predict([BASE + 12 * HOUR])[0]
    small_hours = model.predict([BASE + 3 * HOUR])[0]

    assert midday > small_hours * 2


def test_gradient_boosting_falls_back_on_a_constant_series():
    """A constant target makes the fit meaningless, so don't pretend."""
    flat = DemandSeries(SeriesKey("m", "p"), BASE, HOUR, [4.0] * 48)

    model = GradientBoostingForecaster().fit(flat)

    assert model.predict([BASE + 50 * HOUR]) == [4.0]


# --- backtest -----------------------------------------------------------


def test_backtest_scores_every_model_against_the_baseline():
    report = backtest({SeriesKey("m1", "p1"): daily_shape_series()}, test_buckets=24)

    names = {score.model for score in report.scores}
    assert names == {"mean", "seasonal_average", "gradient_boosting"}


def test_the_seasonal_baseline_beats_the_mean_on_seasonal_data():
    report = backtest({SeriesKey("m1", "p1"): daily_shape_series()}, test_buckets=24)
    scores = {s.model: s for s in report.scores}

    assert scores["seasonal_average"].mae < scores["mean"].mae


def test_skill_of_the_baseline_against_itself_is_zero():
    report = backtest({SeriesKey("m1", "p1"): noisy_series()}, test_buckets=24)
    seasonal = next(s for s in report.scores if s.model == "seasonal_average")

    assert abs(seasonal.skill_vs_baseline) < 1e-9


def test_a_worse_model_gets_negative_skill():
    report = backtest({SeriesKey("m1", "p1"): noisy_series()}, test_buckets=24)
    mean_score = next(s for s in report.scores if s.model == "mean")

    assert mean_score.skill_vs_baseline < 0


def test_skill_is_undefined_rather_than_zero_when_the_baseline_is_perfect():
    """A printed 0.0 would read as parity with a baseline that made no error."""
    report = backtest({SeriesKey("m1", "p1"): daily_shape_series()}, test_buckets=24)
    scores = {s.model: s for s in report.scores}

    assert scores["seasonal_average"].mae == 0.0
    assert scores["mean"].mae > 0.0
    assert all(score.skill_vs_baseline is None for score in report.scores)
    assert "n/a" in scores["mean"].line()


def test_scores_are_sorted_best_first():
    report = backtest({SeriesKey("m1", "p1"): daily_shape_series()}, test_buckets=24)

    maes = [score.mae for score in report.scores]
    assert maes == sorted(maes)
    assert report.best().model == report.scores[0].model


def test_the_report_describes_the_data_it_used():
    report = backtest({SeriesKey("m1", "p1"): daily_shape_series()}, test_buckets=24)

    assert report.series_count == 1
    assert report.test_buckets == 24
    assert report.train_buckets == 14 * 24 - 24
    assert report.mean_demand > 0


def test_too_short_a_series_is_refused_rather_than_scored():
    short = DemandSeries(SeriesKey("m", "p"), BASE, HOUR, [1.0] * 10)

    try:
        backtest({SeriesKey("m", "p"): short}, test_buckets=24)
    except ValueError as error:
        assert "long enough" in str(error)
    else:  # pragma: no cover
        raise AssertionError("expected ValueError")


def test_pooling_across_series_covers_the_whole_fleet():
    report = backtest(
        {
            SeriesKey("m1", "p1"): daily_shape_series(),
            SeriesKey("m2", "p1"): daily_shape_series(),
        },
        test_buckets=24,
    )

    assert report.series_count == 2


def test_each_series_is_fitted_fresh():
    """One machine's fit must not leak into the next."""
    busy = daily_shape_series()
    quiet = DemandSeries(SeriesKey("m2", "p1"), BASE, HOUR, [0.0] * (14 * 24))

    report = backtest(
        {busy.key: busy, quiet.key: quiet}, test_buckets=24
    )

    # If state leaked, the quiet series would inherit the busy one's
    # averages and the pooled error would be far larger.
    seasonal = next(s for s in report.scores if s.model == "seasonal_average")
    assert seasonal.mae < 1.0


def test_the_rendered_report_mentions_the_models():
    report = backtest({SeriesKey("m1", "p1"): daily_shape_series()}, test_buckets=24)

    rendered = report.render()
    assert "seasonal_average" in rendered
    assert "best by MAE" in rendered
