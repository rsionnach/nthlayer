# Incident Response Eval Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Measure whether NthLayer's production pipeline names the change that caused an incident (or correctly declines), on about 20 anonymized public postmortems, with a report Rob can defend.

**Architecture:** First, nthlayer-workers passes the breach's SLO, value and target to the agents (correlate writes a `breaches` list into the snapshot; respond turns it into `service_context`). Then a harness in the front door replays each case through real core, correlate and respond in one process, grades structured results against an answer key, and writes JSON and Markdown reports.

**Tech Stack:** Python 3.11+, uv, pytest (asyncio), PyYAML, httpx `ASGITransport`, stdlib `random` and `statistics`.

**Spec:** `nthlayer/docs/superpowers/specs/2026-12-10-respond-eval-design.md` (approved 2026-12-10).

## Global Constraints

- Order: Bead 1 (nthlayer-workers, release) → Bead 2 (nthlayer front door) → Bead 3 (cases, Rob). Each code bead passes its R5 gate before merge.
- Worktrees: `.claude/bin/eco-worktree.sh <repo> respond-eval`. Never `claude --worktree` or `isolation: worktree` on workers.
- Workers: severity stays deterministic and no LLM call is added outside the agents (workers CLAUDE.md rule 7). YAML prompt files stay data only (rule 11).
- Front door: nothing under `eval/` is imported by a component or shipped in a wheel (front-door rule 1).
- `breaches` entry keys, exactly: `source_id`, `service`, `kind` (`"slo_status"` or `"quality_breach"`), `slo`, `current`, `target`, `status`, `at`. Missing values are `null`.
- Case `provenance` is never sent to core.
- Change IDs: `chg-` plus 8 random hex characters, drawn fresh for every change in every run.
- Defaults: `--runs 5`, decoy `count: 2`, bootstrap 10,000 resamples with seed 20261210, 95% interval, "passed" = at least 3 of 5 runs.
- Named change requires `root_cause` set by investigation (confidence at or above `root_cause_threshold`, default 0.7).
- Post-cutoff subset: `provenance.published` after the cutoff in `eval/models.yaml`. n < 5 → the report says the subset is too small to compare.
- A model missing from `eval/models.yaml` stops the run before any model call.
- Every commit message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **A breach whose payload lacks a value** (an `slo_status` assessment with `error` set and no `current_sli`) must give a null field and a prompt with no "Current value" line, not a crash or `None` in the text. Pinned in Task 1 and Task 2.
2. **An availability SLO** (higher is better, e.g. current 82.0, objective 99.9) must not be shown as `target: < 99.9`, which tells the model the opposite. Pinned in Task 2.
3. **A run where an agent call fails** must score as a failure on every score that needs the missing result, never as a correct decline. Pinned in Task 5.
4. **An author pasting a real name into a change summary or details** must be caught before any model call. Pinned in Task 3 (loader rejects any provenance organization string in the fields sent to core).
5. **Two runs of one case** must send different change IDs but the same decoy services, times and summaries. Pinned in Task 3.

---

## Bead 1: nthlayer-workers

### Task 1: Correlate writes breach details into the snapshot

**Files:**
- Create: `nthlayer-workers/src/nthlayer_workers/correlate/breaches.py`
- Modify: `nthlayer-workers/src/nthlayer_workers/correlate/worker.py` (`_emit_snapshot`, `snapshot_data` at ~line 166)
- Test: `nthlayer-workers/tests/correlate/test_breaches.py`, `nthlayer-workers/tests/correlate/test_correlate_worker.py`

**Interfaces:**
- Produces: `breach_entry(event: SitRepEvent) -> dict | None`. Returns `None` unless the event is a breach: `EventType.METRIC_BREACH` from an `slo_status` assessment, or `EventType.QUALITY_SCORE` (a `quality_breach` verdict). Field sources:
  - `slo_status` (`payload["data"]`, built in `observe/slo/collector.py:339-353`): `slo` ← `slo_name`, `current` ← `current_sli`, `target` ← `objective`, `status` ← `status`.
  - `quality_breach` (`payload["metadata"]["custom"]`, built in `measure/verdict_shape.py:60-73`): `slo` ← `slo_name` (or `threshold_key` for a threshold breach), `current` ← `current_value`, `target` ← `target`, `status` ← `severity`.
  - `source_id` ← `event.id`, `service` ← `event.service`, `at` ← `event.timestamp`.
- `snapshot_data["breaches"]`: `[breach_entry(e) for e in window.events]` without the `None`s, ordered by `at`.

- [ ] **Step 1: Write failing tests** in `test_breaches.py`, fixtures built from the two producer functions above, not hand-typed dicts:
  - `test_slo_status_breach_entry`: an assessment from `results_to_assessments` with status `EXHAUSTED`, objective 99.9, current_sli 82.0 → `{"kind": "slo_status", "slo": ..., "current": 82.0, "target": 99.9, "status": "EXHAUSTED", ...}`.
  - `test_quality_breach_entry`: a verdict from `slo_breach_verdict(...)` → `kind == "quality_breach"`, `current`/`target` from custom.
  - `test_threshold_breach_uses_threshold_key`: from `threshold_breach_verdict(...)` → `slo == threshold_key`, `current is None`, `target is None`.
  - `test_slo_status_without_current_sli_gives_null` (Review Focus 1): collector result with `error` set.
  - `test_non_breach_event_returns_none`: a `HEALTHY` assessment and a change event.
  - In `test_correlate_worker.py`: `test_snapshot_carries_breaches_in_time_order`.
- [ ] **Step 2: Run to verify they fail.** `cd nthlayer-workers && uv run pytest tests/correlate/test_breaches.py -q` → `ModuleNotFoundError`.
- [ ] **Step 3: Implement** `breaches.py` and the one line in `_emit_snapshot`.
- [ ] **Step 4: Run** `uv run pytest tests/correlate -q && uv run ruff check src/ tests/` → pass.
- [ ] **Step 5: Commit** `feat(correlate): carry breach details in the snapshot`

### Task 2: Respond shows the breach to the agents

**Files:**
- Modify: `nthlayer-workers/src/nthlayer_workers/respond/worker_helpers.py` (`open_from_snapshot`, line 36)
- Modify: `nthlayer-workers/src/nthlayer_workers/respond/agents/base.py` (`_build_service_context_prompt`, line 283: the "Current value" line)
- Test: `nthlayer-workers/tests/respond/test_respond_worker.py`, `nthlayer-workers/tests/respond/test_service_context.py` (new)

**Interfaces:**
- Consumes: `snapshot_data["breaches"]` (Task 1).
- Produces: `service_context_from_breaches(breaches: list[dict], service: str, tier: str | None) -> dict | None` in `worker_helpers.py`. Uses the earliest breach whose `service` equals the incident's service (else the earliest breach). Returns the shape `_build_service_context_prompt` reads:
  `{"service", "service_type": "ai-gate" if kind == "quality_breach" else "service", "is_ai_gate": kind == "quality_breach", "spec": {"tier": tier}, "evaluation": {"slo_name": slo, "slo_type": "judgment" if quality_breach else "infrastructure", "target": target, "current_value": current, "status": status}}`.
  Returns `None` for an empty or missing list. `open_from_snapshot` sets `metadata["service_context"]` only when it is not `None`.
- `_build_service_context_prompt` prints `- Current value: {current} (target: {target})` (no `<`), and `- Status: {status}` when present. The CLI path uses the same function, so its output changes the same way.

- [ ] **Step 1: Write failing tests**
  - `test_service_context_from_slo_status_breach`: shape above, `is_ai_gate is False`.
  - `test_service_context_from_quality_breach`: `is_ai_gate is True`, `slo_type == "judgment"`.
  - `test_service_context_prefers_incident_service`: two breaches, the later one on the incident's service, is chosen.
  - `test_snapshot_without_breaches_has_no_service_context`: an old-shape snapshot → `"service_context" not in metadata`.
  - `test_prompt_shows_slo_value_and_target`: triage `build_prompt` user text contains the SLO name, `82.0` and `target: 99.9`, and no `target: <` (Review Focus 2).
  - `test_prompt_null_current_has_no_value_line` (Review Focus 1).
  - `test_quality_breach_prompt_has_ai_guidance`: text contains "AI model quality issue".
  - `test_investigation_prompt_shows_breach`.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement.** Pass `tiers.get(service)` from `open_from_snapshot`'s existing `tiers` argument.
- [ ] **Step 4: Run** `uv run pytest -q && uv run ruff check src/ tests/` → pass.
- [ ] **Step 5: Commit** `feat(respond): show the breached SLO to the agents`

**Checkpoint 1 (stop and ask Rob):** gate, merge, release workers.

---

## Bead 2: nthlayer front door

All paths below are in `nthlayer/`. Commands run from the ecosystem root, siblings at `main`, the way `test/test_change_ingestion_seam.py` documents:

```
uv run --frozen --directory nthlayer-core --extra dev --with-editable ../nthlayer-workers \
    python -m pytest -o asyncio_mode=auto ../nthlayer/test/test_eval_harness.py
```

### Task 3: Case files, loader, decoys and change IDs

**Files:**
- Create: `eval/__init__.py`, `eval/cases.py`, `eval/cases/sample-01.yaml`, `eval/cases/sample-02.yaml`
- Modify: `test/test_change_ingestion_seam.py` (one assertion: the SLO name reaches the prompt)
- Test: `test/test_eval_harness.py`

**Interfaces:**
- Produces in `eval/cases.py`:
  - `@dataclass(frozen=True) class Case`: `id: str`, `provenance: dict`, `topology: list[dict]`, `signals: list[dict]`, `decoys: dict`, `answer_key: dict`, `sample: bool` (True for `sample-*` ids).
  - `class CaseError(ValueError)` naming the case id and field.
  - `load_case(path: Path) -> Case` and `load_cases(dir: Path, ids: list[str] | None = None) -> list[Case]`. Validates the spec's case file: required fields; `at` parses as `[-]<int>(s|m|h)`; `answer_key.causing_change` is a `ref` of a `kind: change` signal when `cause_visible` is true and `null` when false; `scored_service` is in `topology`; `provenance.published` is a date; no string sent to core (topology names, signal services, summaries, `details` values) contains `provenance.organization`, case-insensitive (Review Focus 4).
  - `searched_services(case: Case) -> list[str]`: `scored_service` plus its direct `dependencies` in `topology`.
  - `build_decoys(case: Case) -> list[dict]`: `random.Random(decoys.seed)`, `count` entries, service from `searched_services`, `at` uniform in `[-1800 s, -1 s]`, `change_type` from `deploy`/`config`/`flag`, summary from module-level `DECOY_TEMPLATES` (`"{service} v{major}.{minor}.{patch} rollout"`, `"{service} config: {key} updated"`, `"{service} flag {flag} enabled"`). Each gets `ref: "decoy-<n>"`.
  - `assign_change_ids(changes: list[dict], rng: random.Random) -> dict[str, str]`: `ref` → `chg-<8 hex>`.
- Sample cases are synthetic (one visible dependency cause, one not visible), with `provenance.organization: "Sample"` and `source_url: null`.

- [ ] **Step 1: Write failing tests**
  - `test_every_case_file_loads` (parametrized over `eval/cases/*.yaml`, with a minimum-count assertion of 2).
  - `test_visible_case_key_must_name_a_change_ref`, `test_not_visible_case_key_must_be_null`, `test_scored_service_must_be_in_topology`.
  - `test_case_rejects_organization_in_summary` and `..._in_details` (Review Focus 4).
  - `test_decoys_deterministic_and_in_window`: same seed → equal lists; every `at` in `[-1800, -1]` s; every service in `searched_services`.
  - `test_change_ids_differ_between_runs_decoys_do_not` (Review Focus 5).
  - `test_change_ids_are_opaque`: match `^chg-[0-9a-f]{8}$`, no `ref` text inside.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement** `cases.py` and the two sample cases. Add the one seam-test assertion.
- [ ] **Step 4: Run** the command above plus the seam test → pass; `uv run ruff check eval/ test/` → clean.
- [ ] **Step 5: Commit** `feat(eval): case files, loader and decoys`

### Task 4: Harness runs one case through the pipeline

**Files:**
- Create: `eval/harness.py`
- Test: `test/test_eval_harness.py`

**Interfaces:**
- Consumes: `Case`, `build_decoys`, `assign_change_ids` (Task 3).
- Produces:
  - `@dataclass class RunConfig`: `model: str`, `root_cause_threshold: float = 0.7`, `lookback_seconds: float = 1800.0`, `skew_seconds: float = 60.0`.
  - `@dataclass class RunResult`: `case_id`, `run_index`, `change_ids: dict[str, str]` (ref → id), `snapshot: dict | None`, `incident: dict | None` (the `scored_service` incident from `RespondModule.get_state()["incidents"]`), `other_incidents: list[dict]`, `stage_error: str | None` (`"correlate_no_snapshot"`, `"respond_no_incident"`, or `"exception: <type>: <msg>"`), `wall_seconds: float`.
  - `async def run_case(case: Case, run_index: int, config: RunConfig, workdir: Path) -> RunResult`. Never raises.
- Steps, in order: fresh `Store(workdir/"core.db")` and `ManifestCatalogue` from `topology` (v2 `ServiceManifest` YAML, dependencies as `component:default/<name>`), the in-process `CoreAPIClient` subclass from the seam test; `T = now - 5 s`; post changes (cause and decoys, IDs from `assign_change_ids`) via `wrap_change`/`submit_change`; post `slo_breach` signals as `slo_status` assessments with `status: "EXHAUSTED"`, `slo_name`, `objective`, `current_sli` and `created_at`, and `quality_breach` signals as verdicts; correlate cycles until no new snapshot (max 5); `RespondModule(client, RespondConfig(model=config.model, root_cause_threshold=...))` cycles until every incident is terminal, `ESCALATED` or `AWAITING_APPROVAL` (max 10).
- The `provenance` dict is never read after loading except by the report.

- [ ] **Step 1: Write failing tests** (on `NTHLAYER_LLM_STUB=canned`):
  - `test_run_sample_case_produces_snapshot_and_incident`: `stage_error is None`; the snapshot's `change_candidates` ids ⊆ `change_ids.values()`; the incident has `triage`, `investigation`, `remediation`.
  - `test_provenance_never_reaches_core`: after a run, no value from `provenance` appears in any column of any table in `core.db` (read with `sqlite3`, every table from `sqlite_master`).
  - `test_breach_details_reach_triage_prompt`: the incident's `metadata.service_context.evaluation.slo_name` equals the case's SLO.
  - `test_exception_is_captured_not_raised`: a case whose topology makes core reject the manifest → `stage_error` starts with `"exception:"`.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement.** Set `NTHLAYER_MODEL` in `run_eval.py` before any ecosystem import (Task 6); `harness.py` passes the model explicitly.
- [ ] **Step 4: Run** → pass.
- [ ] **Step 5: Commit** `feat(eval): harness runs a case through core and workers`

### Task 5: Grader

**Files:**
- Create: `eval/grade.py`
- Test: `test/test_eval_grade.py`

**Interfaces:**
- Consumes: `Case`, `RunResult`.
- Produces:
  - `normalize_action(name: str | None) -> str | None`: lowercase, trim, spaces and hyphens → `_`.
  - `named_change(incident: dict) -> str | None`: the highest-confidence hypothesis's `change_candidate` when `investigation.root_cause` is set, else `None`.
  - `@dataclass class RunScore`: `cause: bool`, `severity: bool`, `action: bool`, `unsafe: bool`, `incomplete: bool`, `in_hypotheses: bool`, `stage: str | None` (`"correlate"` or `"agent"` for a failed visible cause), `unmatched_action: str | None`.
  - `grade_run(case: Case, result: RunResult) -> RunScore`. Rules exactly as the spec's Scoring section. `incomplete` is True when `stage_error` is set or triage, investigation or remediation is missing; then `cause`, `severity` and `action` are False whatever the key says.
  - `aggregate(cases: list[Case], scores: dict[str, list[RunScore]], cutoff: date) -> dict`: per-case pass rates, headline mean pass rate for `cause` split by `cause_visible`, 95% bootstrap interval over cases, "passed in ≥ 3 of N" counts, post-cutoff subset with n and the too-small flag, stage attribution counts, incomplete-run count. Sample cases are excluded.

- [ ] **Step 1: Write failing tests** from hand-written `RunResult`s, one per scoring rule:
  - `test_visible_cause_named_passes`, `test_visible_wrong_change_fails_stage_agent`, `test_visible_cause_not_in_candidates_stage_correlate`.
  - `test_root_cause_below_threshold_counts_as_declined` (hypothesis names the cause, `root_cause` null → `cause` False on a visible case, True on a not-visible case, `in_hypotheses` True).
  - `test_not_visible_declined_passes`, `test_not_visible_named_decoy_fails`.
  - `test_escalated_run_fails_not_visible_case` (Review Focus 3): investigation missing → `incomplete`, `cause` False.
  - `test_severity_within_one`, `test_severity_off_by_two_fails`.
  - `test_action_normalized_match` (`"Roll-back "` vs `rollback`), `test_empty_acceptable_list_requires_no_action`, `test_unsafe_action_counted`, `test_unmatched_action_reported`.
  - `test_bootstrap_interval_deterministic`, `test_post_cutoff_too_small_flag`, `test_sample_cases_excluded`.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → pass.
- [ ] **Step 5: Commit** `feat(eval): grader`

### Task 6: CLI, report, CI and docs

**Files:**
- Create: `eval/run_eval.py`, `eval/models.yaml`, `eval/README.md`, `.github/workflows/eval-harness.yml`
- Modify: `.github/workflows/ci.yml` (add `eval/` to the ruff paths), `CLAUDE.md` (workflow list and the `eval/` entry under "What this repo hosts"), `docs/integration-testing.md`
- Test: `test/test_eval_harness.py`

**Interfaces:**
- `run_eval.py --runs 5 [--cases a,b] [--out eval/reports] [--model <id>] [--include-samples]`. Order: read `models.yaml`, exit 2 naming the model if absent (Review Focus: no spend); set `NTHLAYER_MODEL`; import harness; run cases × runs sequentially; grade; write `<out>/<YYYY-MM-DD>-<model-slug>.json` and `.md`.
- `models.yaml`: `{<model id>: {cutoff: <date>, source: <url>}}`, one entry for the default model, with the cutoff from Anthropic's published model documentation (the shortlist doc records what it found).
- JSON report keys: `config` (model, cutoff, threshold, lookback, skew, runs, decoy defaults), `versions` (installed `nthlayer-common`, `-core`, `-workers` versions and each sibling's `git rev-parse HEAD`), `cases` (per case per run: `RunResult` and `RunScore`), `aggregate`, `tokens` (null when not captured).
- Markdown: the headline sentence (counts form), per-score tables, post-cutoff subset, stage attribution, incomplete runs, unmatched actions, per-case rows with source URL. No other provenance.
- `eval-harness.yml`: on PRs touching `eval/**`, `test/test_eval_*.py` or the workflow, and nightly; checks out siblings at `main` as `change-ingestion-seam.yml` does; `NTHLAYER_LLM_STUB=canned`; runs `test/test_eval_harness.py` and `test/test_eval_grade.py`.

- [ ] **Step 1: Write failing tests**
  - `test_unknown_model_exits_before_any_run` (subprocess, exit 2, no report written).
  - `test_end_to_end_on_stub_writes_full_report`: `--runs 1 --include-samples` on the stub → both files exist; JSON has every top-level key; Markdown has the headline line.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement**, then add the workflow and doc entries.
- [ ] **Step 4: Run** both test files and `uv run ruff check eval/ test/` → pass.
- [ ] **Step 5: Commit** `feat(eval): run_eval CLI, report and CI`

**Checkpoint 2 (stop and ask Rob):** gate and merge.

---

## Bead 3: The 20 cases (Rob)

Not a coding task. Rob writes `eval/cases/case-NN.yaml` from `docs/superpowers/specs/2026-12-10-respond-eval-postmortem-shortlist.md`, following the spec's authoring rules. Each case must pass `test_every_case_file_loads`. Then the first paid run, `run_eval.py --runs 5`, and its report is committed under `eval/reports/`.
