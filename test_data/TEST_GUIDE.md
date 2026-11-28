# Manual test guide

Synthetic data only, made for testing. Expected results come from the frozen model.
Risk cut-offs: LOW < 2.56%, MEDIUM < 13.07%, HIGH ≥ 13.07%.

## Before you start

If the dashboard window says the Python environment is not working:

1. Install or repair **Python 3.13** from python.org (tick "Add python.exe to PATH").
2. Double-click **Repair environment.cmd**. It needs internet and takes a few minutes.
3. Double-click **Start dashboard.cmd**. The browser opens at http://127.0.0.1:8501.

## 1. Predict from CSV: valid files

| File | What to check | Expected |
|---|---|---|
| `02_risk_ladder.csv` | Best first test. 7 named scenarios from safe to risky. | Blue note: *Excluded extra columns: scenario*. Counts: LOW 2, MEDIUM 3, HIGH 2. |
| `01_random_builds_50.csv` | 50 random realistic builds. | LOW 3, MEDIUM 32, HIGH 15. Explain any row (1–50). |
| `03_missing_values.csv` | Rows with blanks; row 4 is completely empty. | Accepted. Explaining row 4 shows the "inputs were replaced using training medians" warning. |
| `04_with_change_flags.csv` | Dependency/config/workflow/Docker change flags. | Explain row 3: CI advice gains extra lines, e.g. "Run dependency resolution and compatibility checks early." |

Expected probabilities for `02_risk_ladder.csv`:

| Row | Scenario | Probability | Band |
|---|---|---|---|
| 1 | Tiny docs fix, stable project | 2.5% | LOW |
| 2 | Small change, healthy history | 1.4% | LOW |
| 3 | Typical feature commit | 4.1% | MEDIUM |
| 4 | Large refactor, average project | 9.2% | MEDIUM |
| 5 | New author, new project | 12.1% | MEDIUM |
| 6 | Project currently failing | 22.8% | HIGH |
| 7 | Broken streak + risky author | 49.9% | HIGH |

## 2. Predict from CSV: files that must be rejected

Each must show a clear error, never a crash.

| File | Expected error |
|---|---|
| `bad_01_missing_column.csv` | Missing required columns: lines_added |
| `bad_02_hour_out_of_range.csv` | Column 'hour_of_day' must be an integer from 0 to 23 |
| `bad_03_rate_above_1.csv` | Column 'project_historical_failure_rate' must be between 0 and 1 |
| `bad_04_text_in_number.csv` | Column 'files_changed_total' must contain numbers or empty cells |
| `bad_05_negative_value.csv` | Column 'lines_deleted' cannot be negative |

## 3. What-if simulator (type these in)

Start with **Typical build**, then change only the listed fields:

| Try | Set | Expect |
|---|---|---|
| — | Typical build (no changes) | about 2.8%, MEDIUM |
| A | Failure rate, last 5 builds = 100%, last 10 = 80%, Current failure streak = 5 | about 28.7%, HIGH |
| B | Project failure rate = 1%, Author failure rate = 0% | about 0.6%, LOW |
| C | Lines added = 50,000 | about 15.6%, HIGH: a huge commit alone pushes risk up |
| D | Click **Riskiest validation build**, then **Analyze this build** | HIGH, with black "raises risk" bars |

In **Sensitivity**, choose "Failure rate, last 10 builds": the curve should climb.

## 4. Other views (quick checks)

- **Overview**: 14.8× lift; bars show LOW 1.3%, MEDIUM 5.2%, HIGH 18.7%.
- **Explore builds**: pick repository `denoland/deno` and band `HIGH`, then analyze a build.
- **Threshold planner**: drag to 5% (more alerts, higher recall), then to 30% (fewer alerts, higher precision).
- **Repository insights**: set the minimum to 500; the key-finding box updates.
- **Global drivers**: "Project failure rate (all history)" is the top bar.
- **Session history**: lists every build you analyzed; download it, then clear it.
