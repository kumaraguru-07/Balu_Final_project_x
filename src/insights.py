"""Read-only analysis helpers for the dashboard.

Every function here works on the VALIDATION partition (or on user-supplied
what-if inputs). Nothing opens test targets, refits a model or changes the
frozen thresholds. Results are exploratory views of an already-frozen model.
"""
import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, roc_auc_score

RISK_ORDER = ["LOW", "MEDIUM", "HIGH"]
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

# Plain-language names for the model's feature contract. Unknown names fall back
# to a tidy version of the column name, so synthetic test fixtures still work.
FEATURE_LABELS = {
    "files_changed_total": "Files changed",
    "lines_added": "Lines added",
    "lines_deleted": "Lines deleted",
    "total_churn": "Total churn (lines)",
    "day_of_week": "Day of week",
    "hour_of_day": "Hour of day (UTC)",
    "project_historical_failure_rate": "Project failure rate (all history)",
    "recent_5_build_failure_rate": "Failure rate, last 5 builds",
    "recent_10_build_failure_rate": "Failure rate, last 10 builds",
    "consecutive_failures": "Current failure streak",
    "time_since_last_failure_hours": "Hours since last failure",
    "author_historical_failure_rate": "Author failure rate (all history)",
    "author_recent_failure_rate": "Author failure rate, last 10",
    "history_build_count": "Prior builds in project",
    "author_history_count": "Prior builds by author",
}

def label(feature):
    if feature.startswith("missingindicator_"):
        return label(feature.removeprefix("missingindicator_")) + " (missing)"
    return FEATURE_LABELS.get(feature, feature.replace("_", " ").capitalize())

def _check(summary):
    need = {"risk_level", "failure_probability", "actual_outcome"}
    if not need.issubset(summary):
        raise ValueError(f"Summary needs columns {sorted(need)}")
    if summary.empty:
        raise ValueError("Summary is empty")
    return (summary.actual_outcome == "Failed").astype(int).to_numpy()

def headline(summary):
    """Top-line numbers for the Overview view."""
    y = _check(summary)
    high = summary.risk_level.eq("HIGH").to_numpy()
    low = summary.risk_level.eq("LOW").to_numpy()
    base = y.mean()
    high_rate = y[high].mean() if high.any() else np.nan
    low_rate = y[low].mean() if low.any() else np.nan
    return {"builds": int(len(y)), "failures": int(y.sum()), "failure_rate": float(base),
        "high_share": float(high.mean()),
        "failures_in_high": float(y[high].sum() / y.sum()) if y.sum() else np.nan,
        "failures_missed_in_low": float(y[low].sum() / y.sum()) if y.sum() else np.nan,
        "high_failure_rate": float(high_rate), "low_failure_rate": float(low_rate),
        "lift_high_vs_low": float(high_rate / low_rate) if low_rate and np.isfinite(high_rate) else np.nan,
        "repositories": int(summary.repository.nunique()) if "repository" in summary else None}

def band_table(summary):
    """Builds, share of all failures and observed failure rate per risk band."""
    y = _check(summary)
    frame = pd.DataFrame({"band": summary.risk_level.to_numpy(), "failed": y})
    rows = []
    for band in RISK_ORDER:
        part = frame[frame.band == band]
        rows.append({"Risk band": band, "Builds": len(part),
            "Share of builds": len(part) / len(frame),
            "Observed failure rate": part.failed.mean() if len(part) else np.nan,
            "Share of all failures": part.failed.sum() / max(frame.failed.sum(), 1)})
    return pd.DataFrame(rows)

def threshold_tradeoff(summary, points=60):
    """Precision/recall/alert volume for a sweep of warning thresholds.

    Validation only: this is an exploration aid, never a re-selection of the
    frozen threshold (which would require a fresh held-out period).
    """
    y = _check(summary)
    p = summary.failure_probability.to_numpy(dtype=float)
    hi = float(np.quantile(p, 0.995))
    grid = np.unique(np.round(np.linspace(0, max(hi, 1e-3), points), 5))[1:]
    rows = []
    for t in grid:
        warn = p >= t
        tp = int((warn & (y == 1)).sum())
        rows.append({"threshold": float(t), "alerts_per_100": 100 * warn.mean(),
            "precision": tp / warn.sum() if warn.sum() else np.nan,
            "recall": tp / y.sum() if y.sum() else np.nan,
            "alerts": int(warn.sum()), "caught": tp, "missed": int(y.sum() - tp)})
    return pd.DataFrame(rows)

def at_threshold(summary, threshold):
    y = _check(summary)
    p = summary.failure_probability.to_numpy(dtype=float)
    warn = p >= float(threshold)
    tp = int((warn & (y == 1)).sum())
    fp = int((warn & (y == 0)).sum())
    return {"alerts": int(warn.sum()), "caught": tp, "false_alarms": fp,
        "missed": int(y.sum() - tp), "precision": tp / warn.sum() if warn.sum() else np.nan,
        "recall": tp / y.sum() if y.sum() else np.nan, "alert_rate": float(warn.mean())}

def calibration(summary, bins=10):
    """Mean predicted vs observed failure rate across equal-count bins."""
    y = _check(summary)
    p = summary.failure_probability.to_numpy(dtype=float)
    q = pd.qcut(pd.Series(p).rank(method="first"), q=min(bins, len(p)), labels=False)
    frame = pd.DataFrame({"bin": q, "p": p, "y": y})
    out = frame.groupby("bin").agg(predicted=("p", "mean"), observed=("y", "mean"), builds=("y", "size")).reset_index()
    out["bin"] = out["bin"].astype(int) + 1
    return out

def repository_table(summary, min_builds=30):
    """Per-repository behaviour. Ranking metrics need both classes present."""
    _check(summary)
    rows = []
    for repo, part in summary.groupby("repository"):
        y = (part.actual_outcome == "Failed").astype(int).to_numpy()
        p = part.failure_probability.to_numpy(dtype=float)
        both = 0 < y.sum() < len(y)
        rows.append({"Repository": repo, "Builds": len(part),
            "Observed failure rate": y.mean(), "Mean predicted risk": p.mean(),
            "High-risk share": part.risk_level.eq("HIGH").mean(),
            "Failures caught (HIGH)": (part.risk_level.eq("HIGH").to_numpy() & (y == 1)).sum() / y.sum() if y.sum() else np.nan,
            "ROC-AUC": roc_auc_score(y, p) if both else np.nan,
            "Average precision": average_precision_score(y, p) if both else np.nan,
            "Enough data": len(part) >= min_builds and both})
    return pd.DataFrame(rows).sort_values("Builds", ascending=False).reset_index(drop=True)

def weekly_pattern(summary):
    """Observed failure rate and build volume by UTC weekday and hour."""
    _check(summary)
    t = pd.to_datetime(summary.started_at, utc=True)
    frame = pd.DataFrame({"day": t.dt.dayofweek, "hour": t.dt.hour,
        "failed": (summary.actual_outcome == "Failed").astype(int)})
    out = frame.groupby(["day", "hour"]).agg(builds=("failed", "size"), failure_rate=("failed", "mean")).reset_index()
    out["Day"] = out.day.map(dict(enumerate(DAY_NAMES)))
    return out

def what_if_defaults(service):
    """Starting values for the simulator: the training medians the model imputes with."""
    bundle = service.engine.bundle
    stats = service.engine.imputer.statistics_
    return {f: float(v) for f, v in zip(bundle["features"], stats)}

def feature_kind(feature):
    if feature.endswith("failure_rate"):
        return "rate"
    if feature == "hour_of_day":
        return "hour"
    if feature == "day_of_week":
        return "day"
    return "count"

def global_drivers(service, features, rows=150, seed=42):
    """Mean absolute SHAP contribution on a seeded validation sample.

    Uses the same verified explainer and training background as per-build
    explanations, so global and local views are consistent.
    """
    if not 1 <= rows <= 500:
        raise ValueError("rows must be between 1 and 500")
    sample = features.sample(n=min(rows, len(features)), random_state=seed)
    engine = service.engine
    x = np.asarray(engine.imputer.transform(sample[engine.bundle["features"]]), dtype=np.float32)
    with service.lock:
        values = np.asarray(engine.explainer(x, check_additivity=False).values)[:, :, 1]
    out = pd.DataFrame({"feature": engine.names, "mean_abs_effect": np.abs(values).mean(axis=0),
        "mean_effect": values.mean(axis=0)})
    out["label"] = out.feature.map(label)
    out = out[out.mean_abs_effect > 0].sort_values("mean_abs_effect", ascending=False).reset_index(drop=True)
    out["share"] = out.mean_abs_effect / out.mean_abs_effect.sum()
    return out, len(sample)

def main():
    from src.dashboard_data import DashboardService, validation_data, PROJECT_ROOT
    p = argparse.ArgumentParser(description="Write the validation-only insight summary")
    p.add_argument("--output", type=Path, default=Path("reports/insights_summary.json"))
    p.add_argument("--driver-rows", type=int, default=150)
    a = p.parse_args()
    service = DashboardService(PROJECT_ROOT)
    features, summary = validation_data(PROJECT_ROOT, service)
    drivers, n = global_drivers(service, features, a.driver_rows)
    report = {"scope": "validation partition only; frozen model and test evaluation unchanged",
        "model_sha256": service.manifest["model_sha256"],
        "headline": headline(summary),
        "bands": band_table(summary).to_dict(orient="records"),
        "calibration": calibration(summary).to_dict(orient="records"),
        "repositories": repository_table(summary).to_dict(orient="records"),
        "global_drivers": {"rows": n, "all": drivers.to_dict(orient="records")}}
    a.output.write_text(json.dumps(report, indent=2, default=float), encoding="utf-8")
    print(json.dumps(report["headline"], indent=2))

if __name__ == "__main__":
    main()
