# Night Shift

A fictional fleet whose generated incidents run through the real pipeline, so
the Bench has a night of content and a track record to read. Synthetic: it
measures calibration and plumbing, never accuracy. Design:
[`docs/superpowers/specs/2026-12-16-night-shift-design.md`](../docs/superpowers/specs/2026-12-16-night-shift-design.md),
epic opensrm-b845.

## Run a night

From the workspace root, in core's environment with workers and the Bench
installed:

```bash
night_shift() {
  uv run --frozen --project nthlayer-core --extra dev \
      --with-editable nthlayer-workers --with-editable nthlayer-bench \
      python nthlayer/sim/night_shift.py "$@"
}

night_shift plan --incidents 300 --hours 8           # no model, no core
NTHLAYER_LLM_STUB=canned night_shift run --incidents 9   # canned answers, free
night_shift run --incidents 10 --max-usd 5           # PAID: calls the model
night_shift run --resume <run-id>                    # go on with a stopped run
night_shift bench <run-id>                           # look at it in the Bench
```

**Without `NTHLAYER_LLM_STUB=canned`, `run` calls a paid model** with your
`ANTHROPIC_API_KEY`. Run 10 incidents first and read what they cost.

`run` starts its own core on a free local port and stops it at the end. The
night stops at whichever comes first of `--incidents`, `--hours` (of running
time) and the spend cap: `--max-usd`, or `--max-tokens` for a model with no
price in `eval/models.yaml`. The incident in flight is always finished, so a
night can pass the cap by one incident. It also stops after three incidents in
a row in which the model answered no call. `--leave-open` (5) keeps the latest
of the proposals the simulator could decide, for you to decide in the Bench:
what you decide there stands if the run is resumed.

Everything is in `sim-output/<run-id>/`: `report.md` to read, `report.json`,
`incidents/<n>.json` with each incident, its answer key and what the pipeline
made of it, `core.db`, and the logs (`core.log`, `workers.log`).

Ctrl-C, SIGTERM or closing the terminal waits for the model call in flight,
then writes the report and stops the core.

A run can be stopped at any point, `kill -9` included, and resumed with the
settings it began with. One incident can be lost to it: one stopped while its
signals were being posted is reported as failed, not posted again. A run that
began on the stub is refused without it, so a resume cannot start to cost money.
A run killed in the middle of writing a decision can leave that case locked, as
a Bench would: the resume says so and waits, up to 6 minutes, before it goes on.

`run` refuses to start with `RESPOND_APPROVED_ACTIONS` on, since respond would
then run what the simulator approves.

## The parts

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
  functions, as `nthlayer-sim` and under the Bench's decision lease. The decision table, with the rows the build
  added, is in the design's "Changed in the build (opensrm-xjgb.1)".
- `report.py`: `incident_record` (what a run keeps per incident),
  `build_report` (`report.json`) and `render_markdown` (`report.md`, from the
  JSON alone). Its number is calibration: how often the pipeline declined when
  nothing told the changes apart.
- `run_loop.py`: `Night` runs one incident after another and saves how far
  each got, so a run can be resumed. Its docstring lists a run's files and an
  incident's phases.
- `core_process.py`: starts the run's core, and stops the one a killed run
  left behind.
- `meter.py`: counts the tokens of every model call as it returns.
- `night_shift.py`: the commands. `plan` prints the fleet, the night's exact
  mix and the first incidents' clusters.

Tests: `test/test_sim_*.py`, run by `night-shift.yml` with nthlayer-bench
installed beside workers (`--with-editable ../nthlayer-bench`).
