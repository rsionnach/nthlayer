# Night Shift

A fictional fleet whose generated incidents run through the real pipeline, so
the Bench has a night of content and a track record to read. Synthetic: it
measures calibration and plumbing, never accuracy. Design:
[`docs/superpowers/specs/2026-12-16-night-shift-design.md`](../docs/superpowers/specs/2026-12-16-night-shift-design.md),
epic opensrm-b845.

Built so far: the generator and the plan (opensrm-ukja), the simulated
operator and the morning report (opensrm-xjgb.1).

- `fleet.py`: clusters of 3 or 4 services (`head -> mid -> leaf`, one
  `ai-gate`), no dependency across clusters, written as v2 manifests with a
  runbook, a documentation pointer and an availability SLO with an indicator
  query.
- `recipes.py`: an incident's shape (own-deploy, dependency-config,
  dependency-flag, out-of-reach, no-cause, ai-quality, cascade) and clarity
  (clear, contested, absent), in the eval's case schema. One function words
  every change, cause or decoy.
- `schedule.py`: the idle-longest free cluster goes next; no cluster runs
  inside lookback + skew + 60 s of its last change.
- `simulated_operator.py`: `decide_all` judges each proposal by the answer
  key alone, leaving what the key cannot judge for a person, and
  `apply_decision` writes an approve or a reject through the Bench's own
  functions, as `nthlayer-sim`. The decision table, with the rows the build
  added, is in the design's "Changed in the build (opensrm-xjgb.1)".
- `report.py`: `incident_record` (what a run keeps per incident),
  `build_report` (`report.json`) and `render_markdown` (`report.md`, from the
  JSON alone). Its number is calibration: how often the pipeline declined when
  nothing told the changes apart.
- `night_shift.py plan`: the fleet, the night's exact mix and the first
  incidents' clusters, with no model call and no core.

```bash
# From the workspace root, in core's environment with workers installed
uv run --frozen --directory nthlayer-core --extra dev \
    --with-editable ../nthlayer-workers \
    python ../nthlayer/sim/night_shift.py plan --incidents 300 --hours 8
```

The run loop, which drives a night and calls the operator and the report, is
opensrm-xjgb.2. Tests: `test/test_sim_*.py`, run by `night-shift.yml` with
nthlayer-bench installed beside workers (`--with-editable ../nthlayer-bench`).
