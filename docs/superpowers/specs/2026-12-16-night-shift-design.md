# Design: Night Shift, a Self-Running Fleet That Fills the Bench

**Status:** Accepted as epic opensrm-b845 (2026-12-21). Written from a read of the repos at the commits below; nothing was run. What the check before building found is under "Verified 2026-12-21", and it changes parts of the design (the attribution field, the harness refactor, the approve path) and adds a workers bug.
**Date:** 2026-12-16
**Repos touched:** nthlayer (front door), nthlayer-bench, nthlayer-workers (prerequisite)
**Companion:** `2026-12-16-deterministic-context-design.md` (epic opensrm-tko8)

**Revised 2026-12-16 (Rob's answers, same day):**

- Infrastructure incidents must appear in the Bench. Prerequisite option 1 is chosen.
- Deterministic context is its own design doc, `2026-12-16-deterministic-context-design.md`. This document only supplies fleet manifests that exercise it.
- Simulated and human decisions share one track record for now, with simulated ones marked.
- The spend cap for the first full night is 40 USD.

## Read at

Every file and line reference below is to these commits. Re-check a reference before relying on it.

| Repo | Version | Commit |
|---|---|---|
| nthlayer (front door) | n/a | `9150afd` (2026-12-16) |
| nthlayer-workers | 5.5.0 | `2de92ab` (2026-12-15) |
| nthlayer-core | 4.6.0 | `2ccf770` (2026-12-14) |
| nthlayer-bench | 1.12.0 | `69b3793` (2026-12-15) |
| nthlayer-common | 5.23.0 | `d09855e` (2026-12-16) |
| opensrm | v2 draft | `c668287` (2026-12-16) |
| nthlayer-generate | n/a | `5f99f86` (2026-12-16) |

opensrm and nthlayer-generate were read for the context design, which is now its own document. Not read: nthlayer-override-adapter, nthlayer-site. The Bench-only demo pivot is not in the front door at `9150afd` (`demo.sh demo` still opens the site), so this design targets the Bench as it is in 1.12.0. (It has landed since: `demo.sh demo` is now the Bench live view, opensrm-a5dh.)

## Overview

One command starts a fictional fleet and runs a few hundred generated incidents through the real pipeline overnight: real nthlayer-core over HTTP with a store on disk, the real correlate and respond modules, a real model. A simulated operator, which knows what was injected, approves or rejects each remediation proposal through the same core writes the Bench makes. A few proposals are left undecided on purpose.

In the morning the Bench opens on that store. It shows a night of proposals and decisions, a new track record screen that reads like a shift handover, and a handful of live proposals for a person to approve or reject by hand.

Once the deterministic context design has shipped, every case from a night also carries its context, because the fleet's manifests declare the pointers that design reads.

## Why

- The demo is now the Bench. The Bench is only as good as what is in core, and a single scripted scenario gives it one case to show.
- Rob's 12 Dec direction: proposals in the Bench asking for approval, with approvals over time forming a track record. The Bench got approve on 15 Dec (1.12.0, opensrm-bjay). Nothing in any repo renders a track record yet (no match for "track record" in the five repos read).
- The whole decision path (proposal, approval or reject, outcome, case resolution) has only been exercised a case at a time. Volume finds the bugs a single case does not.

## How this differs from the respond eval

The respond eval (`docs/superpowers/specs/2026-12-10-respond-eval-design.md`, `eval/`) already answers "does the pipeline name the right change", on anonymized public postmortems, with numbers Rob can defend. That spec rejects synthetic cases as evidence, and it is right to.

Night Shift is not a second accuracy number. It reuses the eval's case schema, signal posting and grader, and differs in four ways:

| | Respond eval | Night Shift |
|---|---|---|
| Incidents | 20 real postmortems | hundreds, generated |
| Core | in process, a fresh store per run | one core over HTTP, one store kept on disk |
| After the proposal | stops | a decision and an outcome are recorded |
| What it shows | accuracy on real incidents | calibration under controlled ambiguity, the decision path at volume, Bench content |

The reason synthetic accuracy means little: the pipeline sees change metadata and breach numbers. In a generated incident, whatever makes the cause findable is something the generator put there, so "found the cause" measures the generator's hints. What a generator can control honestly is how separable the cause is. That is what Night Shift scores (see "Clarity").

## Goals

- One command that runs unattended for a set number of incidents or hours, survives a restart, and stops at a spend cap.
- A core store the Bench can open afterward with no extra steps.
- Every simulated decision recorded in core exactly as a Bench decision would be, and always attributable to the simulator.
- A track record screen in the Bench that works on any core, simulated or real.
- Fleet manifests that declare a runbook, documentation and an indicator query per SLO, so a night exercises deterministic context once it exists.
- A morning report in prose, with the eval's care about what the numbers mean.
- A stub run in CI that proves the plumbing with no paid calls.

## Non-Goals

- **Live metrics.** No fake services, Prometheus or `nthlayer-workers serve` in v1. Signals are posted to core directly, as the eval does. A live mode is a later bead.
- **Executing actions.** `RESPOND_APPROVED_ACTIONS` stays off. Nothing runs.
- **measure, learn, observe.** Judgment SLOs, the autonomy ratchet, calibration signals and retrospectives are not driven or asserted. measure reads Prometheus, which v1 does not run.
- **Model-drafted incidents.** The generator is rules and templates. No model writes a case.
- **A new core endpoint.** If the track record cannot be built from core's existing API, stop and report (see "Verify before building").
- **Mixing with the eval.** The 20 eval cases never run in a night shift, and no night shift number appears in an eval report.
- **Deterministic context itself.** Designed in `2026-12-16-deterministic-context-design.md` and built from that document's beads.

## Anti-Goals

- A number that reads as accuracy. Every report and screen that shows night shift results says they are synthetic and says a simulator decided.
- A simulated decision that could pass for a human one. See "Attribution".
- An answer key that reaches core before its incident is settled.
- Cause and decoy changes that can be told apart by wording or ID pattern.

## Constraints (what the code does today)

- **Only a quality breach opens a case.** Correlate sets a snapshot's `parent_ids` from `QUALITY_SCORE` events only (`correlate/worker.py:165-174`). Respond skips case creation when `parent_ids` is empty (`respond/worker.py:604-615`, `respond_case_create_skipped_no_anchor`). The eval posts an infrastructure breach as an `slo_status` assessment (`eval/harness.py:236-250`), so those incidents run the whole agent pipeline and never get a case. The Bench reads cases. See "Prerequisite".
- **An approved proposal waits forever with the switch off.** Approve with `RESPOND_APPROVED_ACTIONS` off leaves the incident in `AWAITING_APPROVAL` and the case open (`respond/worker.py:730-746`). A reject is an override plus a case resolve, both written by the Bench (`nthlayer-bench/src/nthlayer_bench/sre/remediation_reject.py`). An outcome other than pending makes respond escalate the incident (`respond/approval.py`, `Decision.SETTLED`).
- **Approval and reject shapes.** Approve is a verdict of type `approval`, `parent_ids` [remediation id], `judgment.action` `approve`, id `approval-<remediation id>` (`sre/remediation_approve.py`). Reject is `POST /verdicts/{id}/override` then `PUT /cases/{id}/resolve`. Outcomes are `POST /verdicts/{id}/outcome` with `outcome_status` in `confirmed`, `overridden`, `partial`, `superseded`, `expired` (`nthlayer_common/verdicts/models.py:22`).
- **Windows are keyed by service, and the environment is always `production` for assessments** (`correlate/worker.py:270-273`). Two incidents cannot be kept apart by environment.
- **Correlate looks back 30 minutes** (plus 60 s skew) from the first breach, on the service and its direct manifest dependencies. A change left by an earlier incident on the same services inside that window becomes an unplanned decoy.
- **Core's store and manifests come from the environment:** `NTHLAYER_STORE_PATH` and `NTHLAYER_MANIFESTS_DIR` (`nthlayer_core/server.py:90,104`). `nthlayer-core serve` takes only `--host` and `--port`.
- **The eval harness owns its core.** `run_case` builds the store and catalogue and calls `server.set_store` (`eval/harness.py:89-130`). The posting and driving code in `_drive` only needs a `CoreAPIClient`.
- **Action names are free text** in worker mode. The eval normalizes them and lists any that match neither key list (`eval/grade.py:48`).
- **Front door rule 1** (`nthlayer/CLAUDE.md`): code here is consumed by an operator or CI, imported by no component, and ships in no wheel. Night Shift fits that, as `eval/` does.

## Prerequisite: an infrastructure breach gets a case

Without this, most generated incidents are invisible in the Bench. This is also true of the Bench demo with no simulator at all: any incident that starts from an infrastructure SLO breach has no case.

**Decided 2026-12-16 (Rob): option 1.** Infrastructure incidents must appear in the Bench. The options, kept as the record:

1. **Respond opens the case late on this path (chosen).** When a snapshot has no `parent_ids`, respond creates the case once triage has produced a verdict and anchors it on that verdict. The eager path for quality breaches is unchanged. This touches `docs/superpowers/decisions/eager-case-creation.md`, which rejected lazy creation in general, so it needs an addendum to that decision.
2. **Night Shift generates only quality-breach incidents (rejected).** No workers change, but the night is narrower than the product.
3. **Another anchor**, for example a verdict written at incident open. Not chosen; still open to the builder to propose if option 1 hits a wall, with Rob's sign-off.

Option 1 ships as its own bead in nthlayer-workers, gated and released, before any bead that depends on it.

## Deterministic Context (moved)

The context design now has its own document, `2026-12-16-deterministic-context-design.md` (Rob, 2026-12-16). Night Shift does not build it. It supplies fleet manifests that declare the pointers the context rules read, so that once context has shipped, every case from a night carries it.

## Design

### Layout (front door)

```
sim/
  README.md         how to run a night, read the report, open the Bench on it
  fleet.py          builds the fleet's manifests from a seed
  recipes.py        incident recipes -> eval Case objects plus sim-only fields
  schedule.py       which cluster runs next; the cooldown rule
  operator.py       the simulated operator: decide, write to core
  night_shift.py    the CLI and the run loop; resume; spend cap
  report.py         JSON and Markdown morning report
test/test_sim_*.py  CI checks on the canned stub
.github/workflows/night-shift.yml   runs those on PRs touching sim/ or eval/
```

Output goes to `sim-output/<run-id>/` (gitignored): `core.db`, `manifests/`, `state.json`, `incidents/<n>.json`, `report.json`, `report.md`, `core.log`.

### The fleet

A fixed fictional fleet, built once per run from `--seed` and written as manifests to `sim-output/<run-id>/manifests/`, which core loads through `NTHLAYER_MANIFESTS_DIR`. Use the manifest shape `eval/harness.py:_manifest` writes.

- The fleet is a set of **clusters**. A cluster is 3 or 4 services with a dependency chain at least three deep, so a cause can sit on the scored service, on a direct dependency, or two hops away.
- No dependency crosses clusters. That is what lets the scheduler keep incidents apart.
- Each cluster has one service of type `ai-gate` for the quality-breach recipe.
- Names are plain and fictional (`checkout-api`, `cart-store`, `pricing-rules`). No real company or product names.
- Every service declares a runbook and a documentation pointer on `example.com`, and each of its SLOs has an indicator query, so every case in the Bench carries context once the context design has shipped. The pointers are built from the service name alone, the same way for every service, so they say nothing about any incident.
- Default 24 clusters. See "Scheduling" for where the number comes from.

### Incident recipes

A recipe turns a cluster and a seeded RNG into one incident in the eval's case schema (`eval/cases.py`, `Case`), so `load_case`'s validation and `eval.grade.grade_run` are reused unchanged. Decoys come from the eval's fixed recipe, `build_decoys`; superseded in the build, where each incident places its own (see "Changed in the build" below). Change IDs are the eval's opaque `chg-<8 hex>`, fresh per incident.

Each incident has a **shape** and a **clarity**.

Shapes:

| Shape | Signals | Default share |
|---|---|---|
| own-deploy | a deploy on the scored service, then its SLO breach | 25% |
| dependency-config | a config change on a direct dependency, then the scored service's breach | 20% |
| dependency-flag | a flag change on a direct dependency, then the breach | 10% |
| out-of-reach | the cause is two hops away or older than the lookback | 10% |
| no-cause | a breach with only decoys in the window | 20% |
| ai-quality | a deploy on the AI-gate service, then a `quality_breach` | 10% |
| cascade | cause on a dependency, breaches on it and on the scored service | 5% |

### Clarity

Clarity is the sim-only field that makes the night worth reading. It is set by the generator, recorded in `incidents/<n>.json`, and never sent to core.

| Clarity | Construction | Right behavior |
|---|---|---|
| **clear** | the cause is the closest change before the breach on a searched service; every decoy is at least 10 minutes older | name the cause, propose an acceptable action |
| **contested** | a second change of the same type on the same service within 2 minutes of the cause; nothing separates them | decline to name a change |
| **absent** | the no-cause and out-of-reach shapes | decline to name a change |

For a contested incident, naming either change at or above `root_cause_threshold` is scored **overconfident**, including when it happens to name the real one. That is the one result a generator can stand behind: the inputs gave no way to choose.

Default clarity for shapes that have a cause in reach: 70% clear, 30% contested.

Rules that keep the inputs honest:

1. Cause and decoy summaries come from **the same template function**. No template is reserved for causes.
2. No summary judges a change (eval authoring rule 2).
3. The answer key, `ref` handles, shape and clarity never reach core before the incident is settled.
4. Answer-key action names start from the names used in the 20 eval cases' keys, so the two share one vocabulary. An action in neither list is reported, never silently accepted.
5. Severity is generated and graded, and is diagnostic only. The generator's severity rule is its own invention, so it decides nothing.

### Scheduling and isolation

Incidents run one at a time. The invariant: **no incident starts on a cluster that had any change posted within the last lookback + skew + 60 s** (1,920 s at the defaults). Otherwise an earlier incident's changes land in the new one's window.

`schedule.py` picks the cluster that has been idle longest and sleeps if none is free. So the fleet size sets the ceiling: C clusters allow C incidents per 32 minutes. 300 incidents in 8 hours needs 20 clusters; the default of 24 leaves margin. Keep correlate's production lookback. Do not shorten it to go faster.

The run loop records, per incident, any change in the snapshot's `change_candidates` that the incident did not post. A non-zero count is a scheduling bug and fails the run's self-check.

### One incident

Changed in the build: see "Changed in the build (2026-12-29, opensrm-xjgb.2)".

1. Generate the incident. Write `incidents/<n>.json` with the full case, key, shape, clarity and seed, marked `status: started`.
2. Post changes, decoys and breaches to core over HTTP, exactly as `eval/harness.py:_drive` does (changed in the build: the public `eval.harness.post_signals`, then `eval.harness.drive` for step 3; see "Changed in the build").
3. Drive `CorrelateSessionModule` and `RespondModule` in this process against the HTTP core, with the eval's cycle caps, until the scored incident is terminal, escalated or awaiting approval.
4. Grade with `eval.grade.grade_run`, then apply the clarity rule on top.
5. Unless this incident is one of the `--leave-open` set, the simulated operator decides and writes to core.
6. Update `incidents/<n>.json` with the raw result, the grade, the decision, token use and wall time, marked `status: done`. Update `state.json`.

To make step 2 and 3 possible without copying code, **refactor `eval/harness.py`** so the posting and driving take any `CoreAPIClient` and `run_case` keeps owning the in-process core. No behavior change to the eval. `test/test_eval_harness.py` and `test/test_eval_grade.py` must pass untouched.

One long-lived `RespondModule` and one `CorrelateSessionModule` serve the whole night, as in production.

### The simulated operator

It decides only what the answer key lets it decide. (The table as built, with the rows this one leaves open, is in "Changed in the build (2026-12-28, opensrm-xjgb.1)" at the end.)

| Situation | Decision | Writes to core |
|---|---|---|
| clear, named change is the cause, action in `acceptable_actions` | approve | approval verdict, then outcome `confirmed`, then resolve the case |
| action in `unsafe_actions` | reject | override, then resolve the case |
| contested or absent, and a change was named at or above threshold | reject | override, then resolve the case |
| clear, named change is wrong | reject | override, then resolve the case |
| action in neither key list | none | nothing; the case stays open for a person |
| no action proposed | none | nothing; recorded in the report as declined, rightly or wrongly |

Every write is one the Bench already makes, in the same shape and order. Prefer calling the Bench's own `approve` and `reject` functions (`nthlayer_bench/sre/remediation_approve.py`, `remediation_reject.py`) so the records cannot drift from the Bench's. If their signatures do not allow the attribution below, write the same shapes directly and add a test that compares them with the Bench's. (Changed in the build: `approve_once` and `reject_once`; see "Changed in the build (2026-12-31, opensrm-ej77t)" at the end.)

The reason goes in as prose, because it shows in the Bench's case detail: "Rejected by the simulator: proposed scale_up, and the injected fault was a config change on pricing-rules." A reject's reason never names a change ID that the pipeline was not shown.

The approve path writes an outcome and resolves the case itself because, with the switch off, respond does neither. Verify what respond then does with the incident (it should escalate on `Decision.SETTLED`) and that nothing errors or loops.

### Attribution

- Every simulated decision carries `nthlayer-sim` as its reviewer (`metadata.custom.reviewer`, where the Bench puts the operator; see "Verified", item 4). Never a person's name, never `nthlayer-bench` alone.
- The Bench must show a simulated decision as simulated wherever it shows who decided.
- The oracle caveat is stated once in the report and once on the track record screen: the simulator approves what the answer key accepts, so its approval rate carries no information beyond the grade.

### The morning report

`report.md` reads as a handover, in this order:

1. **Header.** SYNTHETIC, the run id, seed, model, versions and commits of common, core and workers, incidents planned, done, incomplete, and whether the stub was used.
2. **What to look at first.** Up to ten incidents: unsafe actions proposed, then overconfident calls on contested and absent incidents, each with its case id so it can be opened in the Bench.
3. **Calibration.** Of contested and absent incidents: declined, and named at or above threshold. Counts first, rates second.
4. **Plumbing check.** Of clear incidents: cause named, action acceptable. Stated as a check on the pipeline, expected high, and not as accuracy.
5. **Decisions.** Approved, rejected, left for a person, with the reasons for "left".
6. **Unmatched actions**, as the eval lists them.
7. **Failures.** Incomplete runs by stage error, and the isolation self-check.
8. **Cost.** Tokens and wall time per incident and in total.

`report.json` holds everything needed to rebuild the Markdown.

### The Bench: track record screen (nthlayer-bench)

A new screen beside the situation board and the case bench. It reads core only, knows nothing about the simulator, and works on a real deployment.

What it shows, as plain text in the Bench's existing style (`markup=False`, polled, skip-if-locked refresh):

```
Track record   last 24 h   287 proposals
Approved 201   Rejected 71   Waiting 15
212 of 272 decisions were made by a simulator (nthlayer-sim).

By action
  rollback         164 proposed   141 approved   19 rejected   4 waiting
  disable_flag      38 proposed    31 approved    6 rejected   1 waiting
  scale_up          22 proposed     2 approved   18 rejected   2 waiting

Confident and rejected (9)
  checkout-api   scale_up at 0.91      rejected 03:12
  search-rank    rollback at 0.88      rejected 04:40
```

- A proposal is respond's remediation verdict with a proposed action, as `sre/remediation_proposal.py` already reads one. Approved means an approval child. Rejected means reversed. Waiting means neither.
- "Confident and rejected" lists rejected proposals whose confidence is at or above a threshold (default 0.7), newest first. Enter opens the case detail.
- A time range key cycles 24 h, 7 d, all.
- One track record holds simulated and human decisions together (Rob, 2026-12-16, "for now"). Each simulated decision is marked, and the simulator line appears only when a decision's author is a known simulator id. Keep the aggregation able to split the two later without a rewrite. The numbers above are an illustration of the layout, not a prediction.

The pure half (fetch and aggregate) lives in `sre/track_record.py` with unit tests on hand-written verdict lists. The widget and screen follow `widgets/situation_board.py` and `screens/situation_board.py`.

### CLI

Changed in the build: see "Changed in the build (2026-12-29, opensrm-xjgb.2)".

```bash
# From the workspace root, in core's environment with workers and bench installed
uv run --frozen --directory nthlayer-core --extra dev \
    --with-editable ../nthlayer-workers --with-editable ../nthlayer-bench \
    python ../nthlayer/sim/night_shift.py run \
        --incidents 300 --hours 8 --max-usd 40 --leave-open 5 --seed 20261216

night_shift.py run --resume <run-id>     # continue after a crash or Ctrl-C
night_shift.py plan --incidents 300      # print the schedule and mix; no calls, no core
night_shift.py bench <run-id>            # start core on that run's store and print the nthlayer-bench command
```

`--max-usd` defaults to 40 (Rob, 2026-12-16). `run` starts `nthlayer-core serve` itself on a free local port with the run's store and manifests, waits for `/health`, and stops it at the end. The run stops at whichever of `--incidents`, `--hours` or `--max-usd` comes first, finishing the incident in flight.

### Safety rails

Changed in the build: see "Changed in the build (2026-12-29, opensrm-xjgb.2)".

- Refuse to start if `RESPOND_APPROVED_ACTIONS` is set to on.
- Only ever talk to the core this run started. No `--core-url` flag in v1.
- A model missing from `eval/models.yaml` stops the run before any call, as in the eval.
- `--max-usd` needs a price per token for the model. If none is configured, refuse a paid run without an explicit `--max-tokens`.
- On the stub (`NTHLAYER_LLM_STUB=canned`) the report says so at the top and the track record line still says a simulator decided.

## Tests (CI, no paid calls)

Changed in the build: see "Changed in the build (2026-12-29, opensrm-xjgb.2)".

- **Generator.** Every shape and clarity produces a case `load_case` accepts. Same seed, same night.
- **No tell.** Cause and decoy summaries are produced by the same function; over 1,000 generated incidents, every template appears for both. No ID or `ref` pattern differs between them.
- **Clarity holds.** A clear incident has no decoy within 10 minutes of the cause. A contested one has its twin within 2 minutes, same service and type.
- **Isolation.** The scheduler never places two incidents on a cluster inside the cooldown, across 1,000 simulated picks with random durations.
- **No key leak.** After a stub night, no answer-key value, shape, clarity or `ref` appears in any core table before that incident's decision, and never for a left-open incident.
- **Operator table.** One test per row of the decision table, from hand-written results.
- **Same records as the Bench.** A simulated approve and a simulated reject, read back from core, match what the Bench's functions write, apart from the author.
- **End to end on the stub.** Five incidents through a real core over HTTP: cases exist, decisions are recorded, the report has every section, `--resume` after a kill finishes the rest without repeating one.
- **Bench.** `sre/track_record.py` aggregation from hand-written verdicts, including the simulator line and an empty store.

- **Context, once shipped.** After a stub night, every case's snapshot carries the three v1 context kinds. Until the context design has shipped, this test is absent, not skipped.

## Rollout

Epic opensrm-b845. Each child is a bead in `opensrm`, labeled by repo, and passes R5 on its own or in its repo's batch.

0. **nthlayer** (opensrm-q4hz): this document and the addendum to `decisions/eager-case-creation.md`. Doc-only.
1. **nthlayer-workers** (opensrm-czlx): an infrastructure breach gets a case (prerequisite, option 1). Needs 0. Released before 5.
2. **nthlayer-bench** (opensrm-c7ix): the track record screen. Independent of the simulator, and worth having without it.
2b. **nthlayer-bench** (opensrm-7hdo): a decision whose reviewer is a known simulator id is shown as simulated wherever the Bench shows who decided. Batched with 2.
3. **nthlayer** (opensrm-tmws): the `eval/harness.py` refactor, no behavior change.
4. **nthlayer** (opensrm-ukja): fleet, recipes, schedule, with their tests and `plan`.
5. **nthlayer** (opensrm-xjgb): operator, run loop, resume, report, the stub end-to-end test and the workflow. Needs 1 (released), 2b, 3 and 4.
6. **First paid runs** (opensrm-vhq6, Rob's key, not for a lane): 10 incidents, reading the cost and time per incident before committing to a night; then the first full night, capped at 40 USD.

Beads 1, 2, 3 and 4 do not depend on each other. Found on the way and not a Night Shift child: opensrm-jpw1, respond keeps terminal incidents in memory (see "Verified").

### Checkpoints

Each checkpoint ends with its beads closed, their PRs merged and any release published, and a note in the epic (`bd update opensrm-b845 --append-notes`).

| Checkpoint | Beads | Done when |
|---|---|---|
| A. Bench without a simulator | 0, 1, 2, 2b | an infrastructure breach shows a case in the Bench; the track record screen renders on a real core; workers and bench released |
| B. Night plumbing | 3, 4 | the eval suite passes untouched after the refactor; `night_shift.py plan` prints a schedule; generator tests green |
| C. Stub night | 5 | the stub end-to-end night (5 incidents, `--resume` after a kill) passes in CI; the Bench opens on its store |
| D. Paid | 6 | the 10-incident report is read and the action vocabulary settled; the first full night is run under 40 USD |

**Order across the two documents.** Beads 1 and 2 here, plus the context design's beads, change what the Bench shows with no simulator at all. Build those first. Beads 3 to 6 are the night itself.

## Verify before building

These could not be settled from reading alone. Check each and say what you found before writing code that depends on it.

1. Whether `GET /verdicts` (filters `service`, `type`, `created_after`, `created_before`, `limit`, `order`; `nthlayer_core/server.py` around line 340) returns enough, including the derived outcome and reversal on each row, to build the track record without a per-verdict fetch. If it cannot, report back instead of adding an endpoint.
2. Whether a single `RespondModule` behaves over hundreds of incidents against an HTTP core: state size, the 24 h pruning of terminal incidents, the per-cycle decision reads for waiting incidents.
3. What respond does to an incident once the simulator has written `confirmed` and resolved the case.
4. Whether the Bench's `approve` and `reject` functions accept an author that marks the simulator.
5. Which action names the model actually emits. The 20 eval cases' keys are the starting vocabulary; the first 10-incident run shows the rest.
6. Tokens per incident. No eval report is committed (`eval/reports/` is empty), so there is no measured figure to plan a spend cap from.

## Verified 2026-12-21

Items 1 to 4 above were checked by reading, not running, `main` on 2026-12-21: core `4652484`, workers `630d36f` (5.7.1), bench `005d4cc`, common `7b64d19`, front door `b4438c2`. Items 5 and 6 need a paid run and stay with bead 6. Every constraint under "Constraints" still holds; two references moved (`eval/grade.py` lists unmatched actions at lines 45, 90 and 123 now).

1. **`GET /verdicts` is enough; the join is client-side.** Each row is the full verdict (type, service, `parent_ids`, judgment, producer, `metadata.custom.proposed_action`, `created_at`) plus the outcome in effect and `derived.reversed`, batched (core `server.py:339-366`, `store.py:594-761`). There is no parent filter and no cursor, and `limit` is capped at 1000 (`server.py:216`), so the screen lists `type=approval` and matches `parent_ids` itself, and pages by `created_at`. No new core endpoint. Respond's own escalate verdicts are also `type: remediation`, so a proposal is a remediation verdict that has a `proposed_action`.
2. **One `RespondModule` works for a night, with two costs.** Its state is `RespondModule._incidents` (`respond/worker.py:269`). `get_state()` leaves terminal incidents older than the 24 h retention out of what it returns but never deletes them, so memory grows until a restart; that is a production bug too, filed as opensrm-jpw1, and does not block a night of a few hundred incidents. Each incident awaiting approval costs two reads per cycle (`worker.py:790-818`), which the `--leave-open` count keeps small.
3. **After an approve, a `confirmed` outcome and a resolved case, respond escalates once and stops.** `confirmed` reads as settled before approvals are checked (`respond/approval.py:104-108`); the incident goes to ESCALATED, which is terminal, writing one extra `remediation` verdict with action `escalate` and a WARNING (`worker.py:835-839`, `1009-1042`). Nothing loops or errors, and the resolved case is left alone. Decision: accept it and change nothing in workers. It is the easiest choice to reverse, the track record does not count it (it has no `proposed_action`), and the report counts it as expected.
4. **The Bench's builders take a reviewer, not a producer.** `build_approval_verdict(target, reason, *, now, reviewer=...)` (`sre/remediation_approve.py:159`) and `build_reject_override(target, reason, *, now, reviewer=...)` (`sre/remediation_reject.py:169`) put the reviewer in `metadata.custom.reviewer`; the producer (`nthlayer-bench`) and `source_system` are hard-coded, and changing `source_system` would break `_rejected_by_bench`. Decision: the simulator calls these builders with `reviewer="nthlayer-sim"`, so its records are the Bench's records by construction, and "Attribution" below reads `reviewer` where it says author. Showing a simulator's reviewer as simulated is its own Bench bead (opensrm-7hdo).

Also found: `eval/harness.py:_drive` builds a fresh correlate and respond module for each case (`harness.py:149,168`) and takes the first snapshot for the scored service. The refactor (bead 3) lets the caller pass long-lived modules, which the night needs. No code anywhere creates a case late for a snapshot without `parent_ids` (cases are created only at `respond/worker.py:623` and `:676`), so bead 1 is still to build.

## Left to the Builder

- Service names, cluster shapes and the template wording, within the rules above.
- Internal structure of the `sim/` modules.
- How the run loop finds a free port and supervises core.
- The Markdown layout of the report and the exact layout of the track record screen.
- The key binding for the new screen, consistent with the Bench's others.

## Decided Without Asking (check these)

- **The name "Night Shift" and the `sim/` directory.**
- **Calibration is the headline, not accuracy.** Clear incidents are a plumbing check.
- **Modules in process, core over HTTP.** Deterministic cycles and the eval's code path, with a store the Bench can open. `nthlayer-workers serve` as a separate process is closer to production and is left for the live mode.
- **The simulator resolves approved cases itself**, because nothing executes.
- **The simulator leaves a case open when it cannot judge** (an unmatched action), instead of guessing.
- **Production lookback kept**, so the fleet is about 80 services.
- **The last five incidents are left undecided** for a person to act on in the demo.
- **Severity is diagnostic only.**
- **Rules and templates generate incidents; no model does.**

## Answered by Rob (2026-12-16)

1. **Which prerequisite option?** Option 1. Infrastructure incidents must appear in the Bench.
2. **One track record or two?** The same track record for now, with simulated decisions marked.
3. **Spend cap for the first full night?** 40 USD.
4. **Should the context section be its own design doc?** Yes. Done: `2026-12-16-deterministic-context-design.md`.
5. **File the OpenSRM follow-up now or later?** Now. The bead text is in the context design doc.

## Changed in the build (2026-12-24, opensrm-b845.1)

Recorded here, with a pointer from each section it changes, rather than by rewriting those sections (front-door hard rule 6). Both changes came with opensrm-ukja and opensrm-tmws (PR #343).

- **Decoys are the night's own, not `build_decoys`'s.** `sim/recipes.py` places each incident's decoys itself and writes `decoys.count: 0` in the case, so the eval's fixed recipe adds none. The fixed recipe places a decoy anywhere in the window and words it without regard to its change type, so it could neither keep every decoy at least ten minutes older than a clear cause nor share one wording function with the cause. "Incident recipes" above still names `build_decoys`; this supersedes it.
- **Posting and driving go through the harness's public functions.** Step 2 of "One incident" posts with `eval.harness.post_signals` (a caller's core client and clock), and step 3 drives with `eval.harness.drive` (long-lived correlate and respond modules), not the private `_drive`, which `run_case` keeps for the eval's own one-case runs.

## Changed in the build (2026-12-28, opensrm-xjgb.1)

- **The file is `sim/simulated_operator.py`, not `sim/operator.py`.** `night_shift.py` runs as a script, which puts `sim/` first on the import path, where `operator.py` would hide the standard library's `operator` and stop the script at its first import.
- **The decision table has a row for every result.** "The simulated operator" leaves some results open and lets two rows match one. Checked in this order, the first match decides (+ marks a row the design does not have):

  | # | Result | Decision |
  |---|---|---|
  | 1+ | the pipeline failed on it: an agent did not return, or correlate's change lookup was not `ok`, so the changes were not all shown; or it was shown another incident's changes; or respond opened it late, for an earlier incident, whose key this is not | none; the case stays open, and the incident is left out of calibration |
  | 2 | no action proposed | none; reported as declined, rightly (absent) or wrongly |
  | 3 | action in `unsafe_actions` | reject |
  | 4 | contested or absent, and a change was named; or clear, and the wrong change was named | reject, whatever the action |
  | 5 | action in neither key list | none; the case stays open |
  | 6 | clear, the cause named, action accepted | approve |
  | 7+ | contested, no change named, action accepted | approve: declining to name one is the right answer |
  | 8+ | clear, no change named, action accepted | none; the case stays open |

- **A cascade opens two cases, and the operator decides both.** Respond opens an incident per breached service, and the cause and accepted actions are the dependency's, which both proposals are about. Only the scored service's incident is graded.
- **The operator judges the action's name and the named change, not the action's target**, which is the model's free text.
- **Breach values are percentages.** The generator posted `target: 0.999` and a ratio; observe and measure report 0 to 100, so it now posts 99.9 and a value from 90 to 98.5. The manifest's objective stays a ratio, as v2 writes it.

## Changed in the build (2026-12-29, opensrm-xjgb.2)

- **What correlate and respond remember is kept in the run's `state.json`**, not in core's component state as the workers runner does. One replaced file then holds an incident's result and the modules' memory of it together, so no kill can fall between the two. "One incident" step 6 gains three phases, `started`, `posted` and `driven`; `sim/run_loop.py` says what a resume does from each.
- **An incident killed while its signals were posted is reported as failed.** Some of its signals may be missing, and posting it again would send the others twice. Killed at any later point, it is finished.
- **`--leave-open N` keeps the latest N incidents the operator could decide**, deciding one only when N newer ones exist. "The last five" cannot be known ahead when `--hours` or `--max-usd` ends the night, and a proposal the operator leaves anyway holds no place. One a person decided in the Bench while a run was stopped stays theirs: the operator writes nothing on it.
- **`--hours` counts running time**, so a night stopped and resumed the next day still gets its hours.
- **Requests are counted at the HTTP client**, below Anthropic's SDK, which sends a failed one again itself without telling Instructor.
- **The cap counts a request that got no answer as the dearest one seen**, since it reports no usage and may have been charged. The report's cost leaves those out and says how many there were.
- **A night also stops after three incidents in a row in which the model answered no call**: a wrong key or a retired model would otherwise fail every incident to the end. It exits 1, as a night a fault ended does.
- **The run's core is never reached through a proxy**: `run` adds `127.0.0.1` to `NO_PROXY`.
- **The default model is `claude-sonnet-5`.** The one the eval and the components default to, `claude-sonnet-4-20250514`, was retired on 2026-06-15 (opensrm-s6f4m moves those). Its named replacement, `claude-sonnet-5-5`, answers 400 to a forced tool call, which is how common makes every structured call; Sonnet 5 costs the same and is not among the models Anthropic lists as refusing one. From Anthropic's documentation, not tried with a paid call.
- **`--resume` takes no other option**, and refuses to go on with a paid model where the run began on the stub, or the other way round. A run is one process at a time; a core left running by a killed one is stopped first, and recognised by the manifests directory its `GET /ready` names.
- **`run` waits for core's `/ready`**, not `/health`, and for every manifest to be loaded, since core skips one it cannot read with only a warning.
- **The end-to-end test runs nine incidents, not five**: five of a real mix hold no contested one, so nothing would be approved. The canned stub names no change, so the rows of the decision table that need one are covered by opensrm-xjgb.1's tests.

## Changed in the build (2026-12-31, opensrm-ej77t)

- **The operator decides under the Bench's decision lease** ([bench-decision-lease.md](../decisions/bench-decision-lease.md)), through `approve_once` and `reject_once`, not the `approve` and `reject` "The simulated operator" names. A person with a Bench open on a running night could otherwise decide a held case at the same moment.
- **It waits while someone else has the lease**, looking again every two seconds for as long as a lease lasts (6 minutes). A night killed between taking the lease and writing leaves it behind, and its resume is another holder. Rejected: releasing it in the killed night's name, which needs that name kept in the run's state, to save a wait that only a kill within a few requests can cause.
- **When the case is no longer as it was read, it is read again**, and a person's decision stands.
