import numpy as np
import pandas as pd
import pytest
from src import insights
from src.explain import PredictionExplainer
from tests.test_explanations import fixture

def summary(n=200, seed=0):
    rng = np.random.default_rng(seed)
    p = rng.uniform(0, 1, n)
    failed = rng.uniform(0, 1, n) < p
    risk = np.where(p < .2, "LOW", np.where(p < .6, "MEDIUM", "HIGH"))
    return pd.DataFrame({"repository": np.where(np.arange(n) % 2, "repo/a", "repo/b"),
        "started_at": pd.date_range("2026-01-05", periods=n, freq="37min", tz="UTC"),
        "failure_probability": p, "risk_level": risk,
        "actual_outcome": np.where(failed, "Failed", "Passed")})

def test_headline_and_bands_are_consistent():
    s = summary()
    h = insights.headline(s)
    bands = insights.band_table(s)
    assert h["builds"] == len(s) == bands.Builds.sum()
    assert h["failures"] == (s.actual_outcome == "Failed").sum()
    assert bands["Share of all failures"].sum() == pytest.approx(1)
    assert list(bands["Risk band"]) == insights.RISK_ORDER
    # Higher risk bands must show more observed failures in this synthetic setup.
    rates = bands["Observed failure rate"].to_numpy()
    assert rates[0] < rates[1] < rates[2]
    assert h["lift_high_vs_low"] > 1

def test_threshold_sweep_is_monotone_and_matches_point_query():
    s = summary()
    sweep = insights.threshold_tradeoff(s)
    assert sweep.threshold.is_monotonic_increasing
    assert sweep.recall.is_monotonic_decreasing
    assert sweep.alerts_per_100.is_monotonic_decreasing
    row = sweep.iloc[10]
    point = insights.at_threshold(s, row.threshold)
    assert point["caught"] == row.caught and point["alerts"] == row.alerts
    assert point["caught"] + point["missed"] == (s.actual_outcome == "Failed").sum()
    assert point["caught"] + point["false_alarms"] == point["alerts"]

def test_calibration_bins_cover_every_build():
    s = summary(203)
    cal = insights.calibration(s, bins=10)
    assert cal.builds.sum() == len(s) and len(cal) == 10
    assert cal.predicted.is_monotonic_increasing

def test_repository_table_handles_single_class_repositories():
    s = summary()
    s.loc[s.repository == "repo/a", "actual_outcome"] = "Passed"
    table = insights.repository_table(s, min_builds=10).set_index("Repository")
    assert np.isnan(table.loc["repo/a", "ROC-AUC"]) and not table.loc["repo/a", "Enough data"]
    assert 0 <= table.loc["repo/b", "ROC-AUC"] <= 1 and table.loc["repo/b", "Enough data"]

def test_weekly_pattern_counts_all_builds():
    s = summary()
    w = insights.weekly_pattern(s)
    assert w.builds.sum() == len(s)
    assert set(w.Day) <= set(insights.DAY_NAMES)

def test_empty_or_malformed_summary_is_rejected():
    with pytest.raises(ValueError):
        insights.headline(summary().iloc[:0])
    with pytest.raises(ValueError):
        insights.band_table(pd.DataFrame({"x": [1]}))

def test_global_drivers_and_what_if_defaults_use_frozen_engine():
    x, b = fixture()
    class Service:
        lock = __import__("threading").RLock()
        engine = PredictionExplainer(b, x, background_size=8)
    before = b["pipeline"].named_steps["imputer"].statistics_.copy()
    drivers, rows = insights.global_drivers(Service, x, rows=8)
    assert rows == 8 and drivers.share.sum() == pytest.approx(1)
    assert drivers.mean_abs_effect.is_monotonic_decreasing
    defaults = insights.what_if_defaults(Service)
    assert list(defaults) == b["features"]
    np.testing.assert_array_equal(before, b["pipeline"].named_steps["imputer"].statistics_)
    with pytest.raises(ValueError):
        insights.global_drivers(Service, x, rows=0)

def test_labels_and_kinds():
    assert insights.label("lines_added") == "Lines added"
    assert insights.label("missingindicator_lines_added") == "Lines added (missing)"
    assert insights.label("some_new_signal") == "Some new signal"
    assert insights.feature_kind("author_recent_failure_rate") == "rate"
    assert insights.feature_kind("hour_of_day") == "hour"
    assert insights.feature_kind("lines_added") == "count"
