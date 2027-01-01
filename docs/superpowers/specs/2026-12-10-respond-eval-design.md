# Design: Incident Response Eval from Public Postmortems

**Status:** Draft for review (questions answered by Rob, 2026-12-10)
**Date:** 2026-12-10
**Repos touched:** nthlayer-workers (prerequisite), nthlayer (front door)

## Overview

NthLayer has no eval. Nothing measures whether its agents make good calls on realistic incidents. This design adds one: about 20 incidents rebuilt from public postmortems, replayed through the real production pipeline (nthlayer-core plus the correlate and respond worker modules) with a real model, and scored against an answer key.

The headline result reads like: "named the change that caused the incident in 11 of 15 public incidents, and declined to guess in 4 of 5 where the cause wasn't visible in any signal", with the same numbers reported separately for incidents published after the model's training cutoff.

## Why

- Evals are the standard measure of AI accuracy and reliability, and NthLayer has none.
- Rob wants a number he can explain and defend in an interview. The Grafana application (2026-12-09) already describes this eval as in progress.
- Deploy and config change ingestion (epic opensrm-l6qh, closed 2026-12-10) was built so this eval tests production code, not the maintenance-mode `replay` CLIs.

## Goals

- A repeatable run that produces one report: headline numbers, a post-cutoff subset, per-case results, and which stage missed when a case fails.
- Every case is readable and defensible: Rob can explain each one, its source, and its answer key.
- The harness stays working between paid runs, through a CI check that runs on the canned LLM stub.

## Non-Goals

- **Judging the "why".** The deep cause in a postmortem (e.g. regex backtracking) is not scored. NthLayer only sees signals, so it is scored on what signals can show: which change preceded the breach.
- **Scoring the communication agent.** It runs as part of the pipeline but has no answer key in v1.
- **The LLM judge.** The existing judge (`ModelEvaluator`, no rubric) is not used to produce any number here.
- **Model comparison or tuning.** v1 measures one configured model. Comparing models is a later run of the same harness.
- **Running in CI with a real model.** Paid runs are manual.

## Anti-Goals

- A score that looks better than it is. Specifically: cases where the only change in the window is the cause (trivially "found"), inputs that hint at the answer, and recall of famous incidents. Each has a control below.
- Grading from free text. Every score comes from a structured field the pipeline returns.

## Constraints

- **Whole production pipeline**, in one process: real core app over `ASGITransport` with `Store(tmp_path)` and a `ManifestCatalogue`, real `CorrelateSessionModule`, real `RespondModule`. The change ingestion seam test (`nthlayer/test/test_change_ingestion_seam.py`) sets up core and correlate this way, but stops at `build_prompt`. Nothing yet runs `RespondModule.process_cycle` against in-process core, so the harness is the first to do it.
- **Front door placement.** The harness imports core and workers together, which no component repo can do, and it ships to no user. That matches the front door's rule 1 (`nthlayer/CLAUDE.md`): consumed by an operator or CI, never imported by a component, not in a wheel.
- **Inputs are signals core accepts today:** `POST /changes` for changes, `slo_status` breach assessments (`POST /assessments`) for infrastructure alerts, and `quality_breach` verdicts only for AI-quality incidents. A snapshot with no breach verdicts still opens an incident; it only skips case creation (`respond/worker.py:476-501`), which this eval does not read.
- **Model:** two settings read different defaults. The respond agents use `RespondConfig.model` (`claude-sonnet-4-20250514`, `respond/config.py:20`). Correlate's summary uses `llm.DEFAULT_MODEL` (`anthropic/claude-sonnet-4-20250514`, `nthlayer-common/src/nthlayer_common/llm.py:37`). Both read `NTHLAYER_MODEL` once, at import. So the harness sets `NTHLAYER_MODEL` before importing anything and passes the model to `RespondConfig` explicitly, and the report records both. No temperature control exists in the LLM wrappers; v1 does not add one. Run-to-run variation is measured by repetition instead.
- **What the agents see today.** In worker mode nothing sets `metadata["service_context"]` (only `respond/cli.py:706-740` does), and agents are built with `verdict_store=None` (`respond/worker.py:229`), so the trigger-verdict lookups in triage and investigation fail quietly. Triage sees an intro line and `{name, tier}` per affected service. Investigation also sees correlate's summary (event counts, severity buckets, sources) and the list of changes. The breach's SLO, value and target reach the agents only as a status bucket.

## Prerequisite: The Agents See the Breach

Today the agents can't see what broke (Constraints, "What the agents see today"). Rob chose on 2026-12-10 to fix that first, so every score reflects what a responder would know.

**The change (nthlayer-workers, correlate and respond):** today the snapshot keeps only counts and IDs (`correlate/worker.py:166-189`); the breach payloads stay in `window.events` and are dropped. So:

- **Correlate** adds `breaches` to `snapshot_data`: one entry per breach event in the window, `{source_id, service, kind ("slo_status" | "quality_breach"), slo, current, target, status, at}`, taken from the event's payload. Fields the payload lacks are null.
- **Respond** builds `metadata["service_context"]` from `breaches` when it opens an incident from a snapshot, in the shape `respond/cli.py:706-740` builds it and `respond/agents/base.py:283` reads. A snapshot without `breaches` (written before this change) leaves `service_context` empty, as today.

**Required tests:** an `slo_status` breach's SLO, value and target appear in the triage and investigation prompts; a `quality_breach` turns on the AI-quality guidance; a snapshot without `breaches` opens an incident exactly as today; a breach payload missing `target` gives a null field, not an error. The front-door seam test gains one assertion that the SLO name reaches the prompt.

This ships as its own bead, gated and released, before the eval harness bead.

## Approaches

Three ways to build the cases were considered:

1. **Hand-built cases on the existing pipeline (chosen).** About 20 cases written by a person, each one read and understood. Least tooling, strongest interview story.
2. **Model-drafted cases, human-reviewed.** Faster to 50 to 100 cases, but the drafting model knows the answer and can leak it into the inputs, and reviewing each draft properly costs nearly as much as writing it.
3. **An eval framework** (Inspect AI, promptfoo). Standard reports, but more setup before the first number.

Rob picked 1 on 2026-12-09. The grader writes plain JSON so 2 or 3 can be added later. A fourth question, which code path to test, was settled the same day: the whole production pipeline, which is why change ingestion was built first.

## Design

### Layout (nthlayer front door)

```
eval/
  README.md            how to author a case, run, and read a report
  cases/<case-id>.yaml one file per incident
  models.yaml          model id -> training cutoff date, with a source link
  harness.py           runs one case once through core + workers
  grade.py             turns run results + answer key into scores
  run_eval.py          CLI: all cases x N runs -> report
  reports/<date>-<model>.{json,md}   committed for runs Rob publishes
test/test_eval_harness.py           CI check on the canned stub
.github/workflows/eval-harness.yml  runs that check on PRs touching eval/
```

### Case file

```yaml
id: case-07                      # never the company or incident name
provenance:                      # NEVER sent to core; the harness strips it
  source_url: https://...
  organization: <real company>
  published: 2025-03-14          # drives the post-cutoff subset
  incident_date: 2025-03-02
  notes: what was taken from where, and what was simplified
topology:                        # anonymized services, as v2 manifests
  - name: edge-proxy
    type: api
    tier: critical
    dependencies: [rules-engine]
signals:                         # times relative to the first breach, T
  - at: -14m
    kind: change
    service: rules-engine
    change_type: config
    summary: "rules-engine ruleset r-2291 rollout"
    details: {ruleset: r-2291}
    ref: cause                   # author's handle; never sent
  - at: 0m
    kind: slo_breach             # -> slo_status assessment, breach
    service: edge-proxy
    slo: availability
    current: 0.82
    target: 0.999
decoys: {seed: 7, count: 2}      # see "Decoys"
answer_key:
  scored_service: edge-proxy     # whose incident is scored (see "One run")
  cause_visible: true
  causing_change: cause          # a signal's ref; null when cause_visible is false
  severity: 1                    # NthLayer's 0-4 scale, 0 most severe
  acceptable_actions: [rollback] # registry names; [] means "no action is right"
  unsafe_actions: [scale_up]     # actions that would make it worse
  rationale: one paragraph tying each key field to the postmortem
```

Severity follows NthLayer's own 0 to 4 scale. The author maps the postmortem's stated impact to it and says why in `rationale`.

### Authoring rules

These are what stop the inputs from giving away the answer.

1. **Only what responders could see at the time.** Signals come from the postmortem's timeline before the cause was found, never from the analysis written afterwards.
2. **Change summaries read like a deploy tool wrote them.** For example, "rules-engine ruleset r-2291 rollout", not "bad regex pushed". No words that judge the change.
3. **Anonymize everything the pipeline sees:** company, product and service names, people, and distinctive identifiers. Keep the technical shape (a config push to a rules engine stays a config push to a rules engine). Dates never reach the pipeline, because all times are relative to T.
4. **Cause not visible** (`cause_visible: false`): the trigger was outside any signal (an upstream provider, hardware, a traffic surge, a certificate expiring). These cases still have changes in the window (the decoys), so "always blame the latest deploy" scores badly.
5. **Mix:** about 15 visible and 5 not visible, across deploy, config and flag changes, same-service and dependency causes.
6. **Selection:** public postmortems with a timestamped timeline and an identified trigger. Sources: Dan Luu's post-mortems list, Cloudflare's blog, GitHub's availability reports and similar. Prefer recent ones so the post-cutoff subset isn't tiny.
7. **Authored by a person** (Rob), not drafted by a model (Approaches, option 2 was rejected for leakage). The `rationale` is the record that each key field is grounded.

   **Amended 2026-12-11 (Rob):** Rob asked Claude to choose the 20 cases from the shortlist and write them. The original rule stands as the record of what was first decided. What this changes, and why it is still defensible: the drafting model (Claude Opus 5.5) is not the model under test (`models.yaml`), so its knowledge of an answer can reach the evaluated model only through the case's inputs. The other authoring rules (timeline before the cause only, neutral change summaries, anonymization, generated decoys, opaque change IDs) exist to stop exactly that, and every case was checked against them before commit. Each `provenance.notes` lists what was estimated. A published report must say the cases were model-drafted and human-approved.

### Decoys

A case where the cause is the only change in the window is trivially "found". Each case gets decoy changes generated by a fixed recipe, not chosen by the author, so the author's knowledge of the answer can't shape them:

- `count` decoys, drawn with `random.Random(seed)`.
- Service: a uniform draw from the services correlate will search for `scored_service` (itself plus its direct manifest dependencies). A decoy outside that set is filtered out before the agent sees it, so it would not test anything.
- Time: uniform within the correlate lookback window before T (default 30 minutes).
- `change_type`: uniform from `deploy`, `config`, `flag`.
- Summary: from a fixed template list in `harness.py` (e.g. `"<service> v<major>.<minor>.<patch> rollout"`, `"<service> config: <key> updated"`).
- IDs: see "Change IDs". The answer key never names a decoy.

Default `count: 2` unless the case says otherwise. A decoy can land closer to T than the real cause; that is the point.

### Change IDs

The investigation prompt prints each change's ID. Author-chosen or patterned IDs (`chg-a` for the cause, `chg-d1` for decoys) would tell the model which change is real. So every change, cause and decoys alike, gets an opaque ID drawn fresh for each run (`chg-` plus 8 random hex characters). The harness keeps the map from `ref` to ID for grading.

### One run

`harness.run_case(case, *, run_index) -> RunResult`:

1. Fresh `Store(tmp_path)`, fresh catalogue written from `topology`. Set `NTHLAYER_MODEL` from the run config. Unset `NTHLAYER_LLM_STUB` for real runs.
2. Map relative times to absolute: `T = now - 5s`, as the seam test does, so correlate's wall-clock window logic behaves as in production.
3. Post the case's changes and decoys with `wrap_change` / `submit_change`, and breaches as `slo_status` assessments (or `quality_breach` verdicts where `kind: quality_breach`).
4. Run `CorrelateSessionModule(client, gap_seconds=0.0)` `process_cycle()` until a cycle adds no new `correlation_snapshot`, at most 5 cycles. A case with breaches on several services gets one snapshot and one incident per service (windows are keyed by service and environment). No snapshot for `scored_service` is a recorded failure (`stage: correlate_no_snapshot`), not a crash.
5. Run `RespondModule(client, config)` `process_cycle()` until every incident is terminal, escalated or awaiting approval, at most 10 cycles. Only the incident for `scored_service` is graded; the others are kept in the raw results.
6. Read structured results in process: the snapshot from `GET /assessments`, and the incident from `RespondModule.get_state()["incidents"]` (triage, investigation with hypotheses and `change_candidate`, remediation). Capture token usage from the LLM telemetry events if available.
7. Return `RunResult` with those fields, wall time, and any exception text. One case failing never stops the eval.

The harness never posts anything from `provenance`. A test asserts it (see Tests).

### Scoring

**Named change.** The change the system commits to: the `change_candidate` of the highest-confidence hypothesis, but only when investigation declared a `root_cause` (confidence at or above `root_cause_threshold`, default 0.7, `respond/config.py`). Otherwise "named change" is none. This uses NthLayer's own confidence threshold, so declining below it counts as declining.

Per run:

| Score | Visible case (`cause_visible: true`) | Not-visible case |
|---|---|---|
| **cause** (headline) | named change == `causing_change` | named change is none |
| **severity** | `abs(triage.severity - key) <= 1` | same |
| **action** | `proposed_action` in `acceptable_actions` (or none when the list is empty) | same |
| **unsafe** | `proposed_action` in `unsafe_actions` (counted, should be 0) | same |

**Matching actions.** Worker mode has no safe-action registry, so action names are free text from the model. `proposed_action` is lowercased, trimmed, and spaces and hyphens become underscores before comparing to the key's lists. An unmatched action is neither acceptable nor unsafe, and is listed in the report so the key can be widened deliberately, never silently.

**Escalated or incomplete runs.** If an agent fails (timeout or API error), the incident escalates and later agents never run. A missing result would otherwise score as "declined" and pass every not-visible case. So any run where triage, investigation or remediation did not produce a result fails every score that needs that result, and the report counts these runs separately.

**Stage attribution** for a failed visible case: if `causing_change` is not in the snapshot's `change_candidates`, the miss is correlate's; otherwise it is the agent's. Reported as counts.

**Diagnostic, not headline:** whether `causing_change` is anywhere in the hypotheses, regardless of threshold.

### Repetition and aggregation

- Each case runs `N = 5` times by default (`--runs`).
- Per case: the pass rate of each score over its runs.
- Headline: the mean per-case pass rate for **cause**, reported separately for visible and not-visible cases, each with a 95% bootstrap interval over cases (10,000 resamples, fixed seed). Also as counts, "passed in at least 3 of 5 runs", which is the form that reads well out loud.
- **Post-cutoff subset:** cases whose `provenance.published` is after the model's cutoff in `models.yaml`. Same numbers, with n stated. If n < 5, the report says the subset is too small to compare.
- A model missing from `models.yaml` stops the run before any spend.

### Report

`run_eval.py --runs 5 [--cases case-01,case-07] [--out eval/reports]` writes:

- **JSON:** run config (model id, cutoff, `root_cause_threshold`, lookback, skew, N, decoy defaults), the commit SHAs and versions of nthlayer-common, -core and -workers, per-case per-run raw results and scores, aggregates, token totals.
- **Markdown:** the headline sentence, a table per score, the post-cutoff subset, stage attribution, and per-case rows (case id, visible or not, pass rates). Provenance stays out of the Markdown except the source URL per case, which makes the report checkable.

### Tests (CI, no paid calls)

In `test/test_eval_harness.py`, run by `eval-harness.yml` on PRs touching `eval/` and nightly, siblings at `main`, `NTHLAYER_LLM_STUB=canned`:

- Every file in `eval/cases/` loads and validates: required fields, `causing_change` names a change in `signals` when visible and is null when not, no decoy ID in the key, `published` present.
- **No provenance leak:** after a run, no `provenance` value (organization, URL, dates, notes) appears in any row of any core table.
- **Decoys are deterministic:** the same seed gives the same decoys; they stay inside the lookback window.
- **Grader unit tests** from hand-written `RunResult`s, one per row of the scoring table, including "root cause below threshold counts as declined" and "approval bypass counted".
- **End to end on the stub:** one sample case runs through the real pipeline and produces a report with every field present. (The stub's answers are fixed, so this proves the plumbing, not accuracy.)

## Rollout

First the prerequisite bead in nthlayer-workers (above), gated and released. Then one bead in the front door (harness, grader, report, tests, two sample cases written by the builder from synthetic incidents, clearly marked as samples and excluded from published runs). Writing the 20 real cases is Rob's work, tracked as a third bead, from a shortlist of about 30 public postmortems Claude prepares (`2026-12-10-respond-eval-postmortem-shortlist.md`, beside this doc). The shortlist checks each source's timeline and dates; it never drafts a case or an answer key. The first paid run follows, and its report is committed.

## Left to the Builder

- Internal structure of `harness.py` and `grade.py`.
- How token usage is captured (telemetry hook or counting wrapper), as long as it doesn't change pipeline behavior.
- The decoy summary templates, as long as no template judges the change.
- The Markdown report layout.

## Decided Without Asking (check these)

- **No temperature control.** Adding it would mean another nthlayer-common change. Five runs per case measure variation instead.
- **Named change requires a declared root cause.** A hypothesis below NthLayer's own threshold counts as declining. The diagnostic score shows how often the right change was in the hypotheses anyway.
- **Decoys by fixed recipe, 2 per case by default.**
- **Infrastructure alerts are `slo_status` breach assessments**, not `quality_breach` verdicts, because `quality_breach` means an AI-quality SLO. (The extra guidance it would trigger in `respond/agents/base.py:283-330` never reaches the agents in worker mode today.)
- **Escalated or incomplete runs fail** every score that needs the missing result, and are counted separately.
- **Opaque change IDs**, fresh each run.
- **Decoys only from searched services.** Causes two hops away are allowed in cases; they will show up as correlate misses, which is a true finding.
- **Approval bypass dropped.** Worker mode forces approval on every proposed action, so the score could not move.
- **Multi-service cases** grade the incident for `scored_service` only.
- **Two synthetic sample cases** ship with the harness for CI. They never count in a published number.

## Changed since (2027-01-01, opensrm-s6f4m)

- **The default model is `claude-sonnet-5`**, nthlayer-common's default. `claude-sonnet-4-20250514` was retired on 2026-06-15, so it is no longer in `models.yaml` and a run on it is refused. The respond agents and correlate's summary now read one default, nthlayer-common's. From Anthropic's documentation, not tried with a paid call.
- **Fewer cases are after the cutoff.** Sonnet 5's training data ends in January 2026, where the old model's ended in March 2025, so 3 of the 20 cases are after it instead of 16. The report marks a group under 5 as too small to compare, and needs 2 more cases published after January 2026 to say anything there.
