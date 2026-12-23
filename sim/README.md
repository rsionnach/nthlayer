# Night Shift

A fictional fleet whose generated incidents run through the real pipeline, so
the Bench has a night of content and a track record to read. Synthetic: it
measures calibration and plumbing, never accuracy. Design:
[`docs/superpowers/specs/2026-12-16-night-shift-design.md`](../docs/superpowers/specs/2026-12-16-night-shift-design.md),
epic opensrm-b845.

Built so far (opensrm-ukja): the generator and the plan.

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
- `night_shift.py plan`: the fleet, the night's exact mix and the first
  incidents' clusters, with no model call and no core.

```bash
# From the workspace root, in core's environment with workers installed
uv run --frozen --directory nthlayer-core --extra dev \
    --with-editable ../nthlayer-workers \
    python ../nthlayer/sim/night_shift.py plan --incidents 300 --hours 8
```

The run loop, the simulated operator and the morning report are
opensrm-xjgb. Tests: `test/test_sim_*.py`, run by `night-shift.yml`.
