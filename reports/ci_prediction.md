# Failure-aware CI

Estimated failure risk: 12.8% (MEDIUM).

All mandatory checks remain required.

Top signals:
- author history count: +1.98 percentage points
- missingindicator author historical failure rate: +1.47 percentage points
- history build count: +1.11 percentage points

CI advice:
- Run fast unit checks early.
- Run the remaining required checks in the normal pipeline.
- Run dependency resolution and compatibility checks early.

History is a bounded observed window; this model has not been validated for this live repository.
