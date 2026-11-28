# Project analysis and v1.1 improvements

Analysis date: 2026-11-22. Scope: the whole `failure-aware-ci` repository plus the
Review-2 deck. The frozen model, its thresholds and the single held-out test result
were **not** changed. Every new number below comes from the validation partition.

## 1. What the project already does well

| Area | Assessment |
|---|---|
| Leakage control | Strong. History features only count builds that *finished* before the current build *started*; split boundaries are purged; author IDs are never inputs. |
| Experimental discipline | Strong. Six candidates compared on validation AP; model and thresholds frozen before the test set was opened once; SHA-256 checks on model and partitions. |
| Explainability | Strong. Probability-space SHAP with a reconstruction check and a labelled permutation fallback. |
| Integration | Real. GitHub Actions workflow predicts before tests, never skips required checks, records outcomes to SQLite. |
| Testing | 53 tests originally, now 64. |
| Honesty | Limitations are documented clearly (false alarms, uncalibrated scores, mixed TravisTorrent/GHA data). |

## 2. Key findings from the new analysis (validation, 20,409 builds, 31 repos)

1. **The risk bands separate builds well.** Observed failure rate: LOW 1.3%, MEDIUM 5.2%,
   HIGH 18.7%. HIGH builds fail **14.8×** as often as LOW builds.
2. **HIGH concentrates failures.** It holds 10% of builds but 38% of failures. LOW (39% of
   builds) contains only 10% of failures.
3. **Probabilities are reasonably calibrated.** Predicted and observed rates track each other
   across ten equal-size groups. The model slightly over-estimates (top decile: 20.5%
   predicted vs 18.7% observed).
4. **Much of the signal is between projects, not between commits.** Within a single
   repository, build-weighted ROC-AUC is about **0.65**. 10 of 19 repositories with
   ≥100 builds rank below 0.60 (e.g. TensorFlow 0.51, CPython 0.49, NumPy 0.52).
   The pooled 0.76 test ROC-AUC partly reflects that some projects simply fail more.
   This is the most important honest point for the viva.
5. **History dominates.** By mean |SHAP|, project failure rate (21%), author failure rate
   (13%) and recent-10 rates (≈10% each) lead. Commit size (lines added/deleted) adds under 2%.
6. **Threshold trade-off.** At the frozen HIGH cut-off (13.07%), the model raises about 10
   alerts per 100 builds, catches about 38% of failures, and gives about 4.3 false alarms per
   failure caught.

## 3. Gaps between the Review-2 deck and the code

| Deck claim | Status | Note |
|---|---|---|
| Predict the **pipeline stage** likely to fail (build/test/lint/deploy) | Not implemented | The dataset has no per-stage labels. Do not claim this; list it as future work. |
| "Past failure rate of touched files", "test failure frequency" | Not available | The source has no file paths or test-level history. The feature code supports `changed_files`, but it is always missing here. |
| "Build duration trends" | Correctly excluded | The current build's duration is leakage. A *prior-builds* duration trend would be legitimate future work. |
| "Balance classes" (architecture slide) | Not done, by design | The model is selected on AP and thresholds are tuned on validation, which handles imbalance without resampling. Say so explicitly. |
| "Low-risk commits get faster checks" | Advisory only | The implementation never skips tests. That is the safer choice and is explained in the dashboard. |

Recommendation: update the slides to match the delivered system. Examiners reward
consistency more than ambition.

## 4. What v1.1 adds

**Visual identity.** White, deep forest (#0E3B2C) and black only. A Streamlit theme maps
every status colour (success/info/warning/error) into the palette. Charts use an Altair
theme where **black means higher risk and forest green means lower risk**. Fonts (Inter,
Space Grotesk, JetBrains Mono; SIL OFL) are bundled in `static/fonts`, so the app stays
fully offline.

**New views**

| View | Purpose |
|---|---|
| Overview | Landing page: headline lift, failure rate by band, where failures land, 5-step pipeline explainer. |
| What-if simulator | Edit commit size, timing, project and author history; live probability, risk meter, presets (typical, riskiest, safest build), one-signal sensitivity curve, full SHAP explanation. |
| Threshold planner | Slide the warning threshold to see alerts, recall, precision and false alarms per catch, plus weekly triage hours for your build volume. Validation only. |
| Repository insights | Per-repo table and scatter, calibration (reliability) chart, failure-rate heatmap by weekday and hour, and the within-repo AUC finding. |
| Global drivers | Mean absolute SHAP share per signal across a seeded validation sample. |

Existing views were restyled and kept their behaviour. New in them: a risk meter, an
observed-failure-rate tile, row counts per band for CSV uploads, a confusion-matrix heatmap
and ROC-AUC on Model results.

**New code**

- `src/insights.py`: pure, tested analysis functions plus a CLI
  (`python -m src.insights`) that writes `reports/insights_summary.json`. The file is
  tagged with the model hash; the dashboard reuses it only when the hash matches.
- `src/ui.py`: palette, CSS, risk meter, badges, chart theme.
- `tests/test_insights.py` (8 tests) and 3 new dashboard UI tests. **64/64 pass.**

## 5. Suggested next steps (in priority order)

1. **Collect file paths** for new GitHub Actions runs (the collector already supports
   `changed_files`). This is the most direct fix for weak within-repo ranking.
2. **Per-repository baseline features** such as the repo's prior rolling failure rate
   relative to the global rate, evaluated on a *new* held-out period.
3. **Optional calibration layer** (isotonic, fit on validation) and **LightGBM**,
   both judged on a fresh untouched period, never on the existing frozen test set.
4. Grow the CI outcome ledger beyond the single hosted run before making any live-accuracy
   claim.
