# Respond eval

Measures whether NthLayer's production pipeline names the change that caused
an incident, or correctly declines to name one, on anonymized public
postmortems. Each case runs through the real nthlayer-core and the real
nthlayer-workers correlate and respond modules in one process, and every
score comes from a structured field the pipeline returns.

Spec (the contract for everything here):
`docs/superpowers/specs/2026-12-10-respond-eval-design.md`.

## Layout

| Path | What it is |
|---|---|
| `cases/<case-id>.yaml` | one incident per file; `sample-*` are synthetic and never count |
| `cases.py` | loads and validates a case; decoys; opaque change IDs |
| `harness.py` | runs one case once: `run_case(case, run_index, config, workdir)` |
| `grade.py` | scores a run (`grade_run`) and a set of runs (`aggregate`) |
| `run_eval.py` | the CLI: every case N times, one JSON and one Markdown report |
| `models.yaml` | model id to training cutoff, with its source, and its price (read by Night Shift only) |
| `reports/` | the default output; gitignored, so a published report is added with `git add -f` |

## Writing a case

Copy `cases/sample-01.yaml`. The file name is the case id (`case-07.yaml`,
`id: case-07`), never the company or incident name. Then follow the spec's
"Authoring rules":

1. Only what responders could see at the time, from the postmortem's
   timeline before the cause was found.
2. Change summaries read like a deploy tool wrote them ("rules-engine ruleset
   r-2291 rollout", not "bad regex pushed").
3. Anonymize everything the pipeline sees. The loader refuses a case whose
   topology or signals contain `provenance.organization`, in any case.
4. A not-visible case (`cause_visible: false`, `causing_change: null`) still
   gets decoy changes, so "blame the latest deploy" scores badly.

Field notes:

- `at` is relative to the first breach, T: `-14m`, `0m`, `-90s`, `-1h`.
- `kind` is `change`, `slo_breach` (an infrastructure SLO, sent as a breached
  `slo_status` assessment) or `quality_breach` (an AI-quality SLO, sent as
  measure's verdict).
- `current` and `target` are percentages, 0 to 100, as everywhere in
  NthLayer: availability 82.0 against 99.9.
- Every change needs a `ref`, the author's handle for it. Refs never reach
  the pipeline; each run gives every change, cause and decoys alike, a fresh
  `chg-<8 hex>` ID. `decoy-*` refs are reserved.
- `decoys: {seed, count}` (count defaults to 2). Decoys come from a fixed
  recipe: a service correlate searches (the scored service and its direct
  dependencies), a time in the 30 minutes before the scored service's first
  breach (where correlate looks back from), a neutral summary.
- `answer_key.severity` is NthLayer's 0 to 4 scale, 0 most severe.
  `acceptable_actions` and `unsafe_actions` are compared after lowercasing,
  trimming, and turning spaces and hyphens into underscores, so `roll-back`
  is `roll_back`, not `rollback`. An action in neither list is listed in the
  report so the key can be widened on purpose.
- `rationale` ties each key field to the postmortem.
- A visible cause can sit where correlate does not search: two hops away,
  older than the 30-minute lookback, or on a sibling service. Keep it there
  if that is where the postmortem puts it; a correlate miss is a true
  finding, and the visible headline counts it. List the case in
  `CAUSES_OUT_OF_CORRELATE_REACH` in `test/test_eval_harness.py` and say why
  in its notes. Today that is case-01, case-08, case-09 and case-15, so the
  visible cases can find at most 11 of 15 causes.

## Running

From the ecosystem root, in core's environment with workers installed (the
environment CI uses; `--frozen` here keeps a local run on core's lockfile):

```bash
# The tests, on the canned stub (no model is called):
uv run --frozen --directory nthlayer-core --extra dev --with-editable ../nthlayer-workers \
    python -m pytest -o asyncio_mode=auto \
    ../nthlayer/test/test_eval_harness.py ../nthlayer/test/test_eval_grade.py

# A paid run: every case 5 times with the default model.
ANTHROPIC_API_KEY=... uv run --frozen --directory nthlayer-core --extra dev \
    --with-editable ../nthlayer-workers \
    python ../nthlayer/eval/run_eval.py --runs 5
```

Options: `--cases case-01,case-07`, `--model <id>` (it must be in
`models.yaml`, or the run stops before any call), `--out <dir>`, and
`--include-samples` (samples run but are never counted). Do not set
`NTHLAYER_LLM_STUB` for a paid run; a report written on the stub says so at
the top.

## Reading a report

`<UTC time>-<model>.json` holds the config, the version and commit of
nthlayer-common, -core and -workers, every run's raw result and score, the
aggregates, and `context_cases`. `<UTC time>-<model>.md` is the readable form:

- **Headline**: cases where a change caused the incident and the pipeline
  named it in a majority of runs, and cases where none did and it declined.
  The named change is the top hypothesis's change, only when investigation
  declared a root cause at or above its threshold.
- **Manifest context**: the cases in which a run's snapshot carried a
  runbook, documentation or SLO query from the manifest, which respond's
  agents may be shown (opensrm-tko8). The eval's manifests declare none, so this
  says "none"; a case that ever does is named, since its runs are not
  comparable with runs without context.
- **Cause**: the mean per-case pass rate, visible and not-visible apart, each
  with a 95% bootstrap interval over cases.
- **Published after the model's cutoff**: the same numbers for cases the
  model cannot have seen; under 5 cases it is marked too small to compare.
- **Where visible causes were missed**: correlate (the cause never reached
  the agents) or the agent (it was in front of them).
- **Incomplete runs**: the pipeline did not finish (a stage error such as
  `correlate_no_snapshot`, or an agent did not return); such a run fails every score
  that needs the missing result instead of passing as a decline.
