# Design: Deploy and Config Change Ingestion for the Worker Pipeline

**Status:** Approved by Rob, 2026-12-10
**Date:** 2026-12-09
**Repos touched:** nthlayer-common, nthlayer-core, nthlayer-workers (in that order)

## Overview

The production pipeline (core plus workers) never sees deploys, config pushes or flag flips. The correlate worker only reads quality breaches, autonomy changes, SLO status and drift from core (`nthlayer-workers/src/nthlayer_workers/correlate/worker.py:100-142`). Core has no endpoint for changes. Change matching (`correlate/correlation/changes.py:18`, `find_change_candidates`) exists, but only the legacy `correlate replay` and `serve` commands use it, and those run in maintenance mode (`nthlayer/docs/superpowers/decisions/legacy-cli-maintenance-mode.md`).

Even if a snapshot carried changes, the investigation agent would not see them in worker mode. `open_from_snapshot` copies the NL summary into `metadata["correlation_summary"]` (`respond/worker_helpers.py:70-79`), but `InvestigationAgent.build_prompt` (`respond/agents/investigation.py:37-80`) only renders triage, correlation verdicts from a local verdict store (absent in worker mode), `metadata["service_context"]` (via `_build_service_context_prompt`, `agents/base.py:283-288`) and topology. It never renders the correlation summary.

So "what changed before this broke?" cannot be answered today by the system as it runs.

## Why Now

1. An incident tool that can't see deploys has a gap any SRE would spot. Most incidents follow a change.
2. A planned eval (separate design, to follow) scores whether NthLayer names the change that caused an incident. It needs this path to exist so it tests production code, not the legacy CLI.

## Goals

- Any tool can send a deploy, config or flag change to core with one HTTP call.
- When correlate closes a session window, the snapshot lists the changes that happened shortly before it on the affected services and their dependencies, ranked by time.
- The investigation agent sees those changes, with their IDs, and can name one as `change_candidate`.
- No change is silently dropped between core and correlate.

## Non-Goals

- **Adapters for specific tools** (PagerDuty Change Events, GitHub deployments, Argo CD). Later beads. The generic endpoint is the only door in v1.
- **Changes opening incidents.** A change on its own never opens a session window or a case. Changes are context for breaches, not triggers.
- **Remediation using the change** (e.g. proposing a rollback of the named change). Worth doing next, but it touches the safe-action registry and approval rules.
- **OpenSRM manifest change events** (`opensrm/OPENSRM-CORE-v2.md` §10). Those are changes to manifests. This design is about changes to running systems. The two must stay separate (see Naming).

## Anti-Goals

- A change that was sent and accepted but never reaches correlate. That is the failure this feature exists to prevent, and the reason assessments were rejected as storage (see Approaches).
- Making correlation slower or less reliable when the changes query fails. A failed lookup must degrade to "no changes found" with a logged error and a failure metric, never block the snapshot.

## Constraints

- Workers talk to core only over HTTP through `CoreAPIClient` (nthlayer-workers CLAUDE.md, rule 1).
- Core accepts CloudEvents v1.0 envelopes or raw dicts, auto-detected (`server.py:643-680` is the pattern). Type names follow `io.nthlayer.<category>.<subtype>.v1` (`nthlayer_common/cloudevents.py:24`).
- Core schema changes go through `Store._migrate` and bump `SCHEMA_VERSION` (currently `1.6.0`, `nthlayer-core/src/nthlayer_core/store.py:41`).
- Cross-repo work gates and releases nthlayer-common first, then core, then workers (ecosystem CLAUDE.md, "Cross-repo beads"). Each consumer raises its `nthlayer-common` floor (workers CLAUDE.md, "A declared dependency range must admit exactly the versions tested").
- Assessments vs verdicts: a change is an observation, not a judgment (`verdict-assessment-taxonomy-boundary.md`). It gets its own resource for the query reason below, not because it fails that test.

## Approaches

1. **New `/changes` resource in core (chosen).** Own table, `POST /changes` and `GET /changes` filtered by service and time range. Correlate queries the window before each snapshot. Costs code in three repos.
2. **A new assessment kind, `change`.** Least code, and consistent with the taxonomy. Rejected because `GET /assessments` has no time filter and correlate already documents that anything past 100 per poll is "silently missed" (`correlate/worker.py:114-118`). A burst of deploys could drop the one that caused the incident.
3. **Run the existing `WebhookIngester` inside the worker.** Rejected: breaks the HTTP-only rule, and changes would be lost on restart.

Rob picked approach 1 on 2026-12-09.

## Naming

Use "change" for the resource and code (`/changes`, `ChangeEvent`, `io.nthlayer.change.<subtype>.v1`), and always say "deploy and config changes" in docs, never "change events", to avoid confusion with OpenSRM §10 manifest change events. Correlate's existing `EventType.CHANGE` already means this kind of change, so no rename there. Core already has `/change-freezes` (`server.py:1150-1152`) and the client has `create_change_freeze` (`api_client.py:326`). Name the new client methods `submit_change` and `get_changes` so they don't read as freeze operations.

## Design

### Change record (nthlayer-common)

A new model in nthlayer-common, used by the client, core and workers.

| Field | Type | Required | Notes |
|---|---|---|---|
| `id` | str | yes | Sender-supplied. Re-sending the same ID is idempotent (see core). |
| `service` | str | yes | Service name as used in manifests. |
| `change_type` | enum | yes | `deploy`, `config`, `flag`, `infra`, `other`. |
| `occurred_at` | ISO 8601 str | yes | When the change took effect, not when it was sent. Timezone required. |
| `environment` | str | no | Defaults to `production`. |
| `summary` | str | no | One line, human-written (e.g. "checkout v2.14.0"). Max 500 chars. |
| `source` | str | no | Sending tool (e.g. `github-actions`). |
| `details` | object | no | Free-form (version, commit, config key, from/to). Max 16 KB serialized. |
| `received_at` | ISO 8601 str | set by core | Never accepted from the sender. |

CloudEvents type: `io.nthlayer.change.<change_type>.v1`. Add `wrap_change()` next to `wrap_assessment()`.

`CoreAPIClient` gains `submit_change(change)` and `get_changes(*, services, occurred_after, occurred_before, environment=None, limit=...)`. Same `APIResult` contract as the other methods: never raises.

### Core: storage and routes (nthlayer-core)

- New table `changes` (`id` primary key, `service`, `environment`, `change_type`, `occurred_at`, `received_at`, `content` JSON), with an index on `(service, occurred_at)`. Added in `_migrate`, `SCHEMA_VERSION` bumped.
- `POST /changes`: envelope or raw dict. Presence of required fields uses the existing `_validate_required` (`server.py:182-201`), which only checks presence. The enum, timezone-required timestamp, and the 500-char and 16 KB limits need new validation, all returning `change_invalid` with the failing field named. Same ID with identical content returns 200 and stores nothing new. Same ID with different content returns 409 `change_conflict`. New ID returns 201.
- `GET /changes`: filters `service` (repeatable, so correlate can ask for a service and its dependencies in one call), `environment`, `occurred_after`, `occurred_before`, `limit` (capped by the existing `LIMIT_CAP`). Ordered by `occurred_at` descending.
- **No silent truncation.** If more rows match than `limit`, the response says so (e.g. a `truncated: true` field or a `Link`/next cursor; builder's choice, but it must be explicit) so the caller can page or log. `LIMIT_CAP` silently lowers an oversized `limit` (`server.py:209-213`), so truncation is computed against the capped limit, not the requested one.
- Both routes appear in the OpenAPI spec (`openapi_spec.py`, `_openapi/`).
- Retention: none in v1. Core keeps every change (Rob, 2026-12-10). Pruning is a later bead if the table grows.

### Correlate: attach changes to snapshots (nthlayer-workers)

`CorrelateSessionModule` today has no topology: it holds only `client`, `gap_seconds` and `max_duration_seconds` (`correlate/worker.py:30-44`), built as `CorrelateSessionModule(client=client)` (`nthlayer_workers/cli.py:108`). `SessionWindow` has `opened_at` and `last_event_at` but no close time; `_emit_snapshot` uses `now` (`correlate/session.py:37-42`, `worker.py:157`).

In `CorrelateSessionModule._emit_snapshot` (`correlate/worker.py:143`), before building `snapshot_data`:

1. **Anchor time.** `anchor` = the timestamp of the earliest event in `window.events` (the first breach). Not `opened_at`, not `now`.
2. **Services to look up.** `window.domain.service` and every service in `affected_services`, plus their direct dependencies. Dependencies come from each service's manifest via `GET /manifests/{service}`, the same source respond uses for tiers (`respond/worker.py:656`, `_resolve_tiers`). Fetch per snapshot (snapshots are rare; no cache in v1). If a manifest fetch fails or a service has none, look up that service's own changes only and set `change_lookup.status` to `partial`.
3. **Name normalization.** Manifest dependencies are refs like `component:default/{name}` (`nthlayer-common/src/nthlayer_common/manifest/v1_compat.py:187,297-299`), while a change's `service` is the bare service name. Correlate strips the `component:<namespace>/` prefix from dependency refs before querying. A change posted with a ref-form `service` is matched the same way (strip on both sides). Put the normalization in one helper in nthlayer-common so core, correlate and the eval agree.
4. **Time range.** Candidates are changes with `anchor - lookback <= occurred_at <= anchor + skew`. `lookback` is a new setting, default 30 minutes (matching `find_change_candidates`'s default). `skew` is a new setting, default 60 seconds, to absorb clock skew between the deploy tool and the metrics. Both read once at startup. A change after `anchor + skew` is not a candidate: an effect cannot precede its cause.
5. **Environment.** Filter by `window.domain.environment`. Changes default to `production`, as windows do today.
6. Call `get_changes`. Page until not truncated, up to a hard cap (builder sets it). Hitting the cap sets `status: "capped"`, logs, and counts.
7. **Ranking.** Closest before the anchor first, by signed distance (`anchor - occurred_at`), not the current `abs()` (`correlate/correlation/changes.py:49`), which ranks a change 5 minutes after a breach the same as one 5 minutes before. Same-service changes rank above dependency changes at equal distance. Refactor the matching in `correlate/correlation/changes.py` into a function over a list of `SitRepEvent(type=CHANGE)`; map each `ChangeEvent` onto that type (`EventType.CHANGE` exists, `correlate/types.py:12`) so `ChangeCandidate` and the legacy CLI and `engine.py` callers keep working. The legacy store path (`store.get_recent_changes`, `correlate/store/sqlite.py:355-362`) calls the new function. Changing the legacy CLI's ranking from `abs` to signed is acceptable and intended; update its tests.
8. Add to `snapshot_data`:
   ```
   "change_candidates": [
     {"id", "service", "change_type", "occurred_at", "summary",
      "seconds_before_anchor", "same_service": bool, "dependency_of": str | null}
   ],
   "change_lookup": {"status": "ok" | "partial" | "failed" | "capped",
                     "lookback_seconds": int, "skew_seconds": int}
   ```
   `seconds_before_anchor` is negative only within the skew allowance. On failure of `GET /changes`: empty list, `status: "failed"`, a log line, and `errors_total(component="correlate", error_type="change_lookup").inc()`. This is the same fail-open shape `generate_summary` uses (`correlate/summary.py:166-167`): never block the snapshot.
9. `generate_summary` may mention changes; not required.

A change never opens a session window. `_poll_events` is unchanged.

### Respond: show changes to the agents (nthlayer-workers)

- `open_from_snapshot` (`respond/worker_helpers.py:36`) copies `change_candidates` and `change_lookup` into `IncidentContext.metadata`.
- `InvestigationAgent.build_prompt` renders a "Recent changes" section from `metadata["change_candidates"]`: ID, service, type, summary, minutes before the window, same service or dependency. It also renders `metadata["correlation_summary"]`, which it ignores today. If `change_lookup.status` is `failed`, say so in the prompt ("change history unavailable") so the agent doesn't read an empty list as "nothing changed".
- The investigation prompt YAML says `change_candidate` must be one of the listed IDs or null. `parse_response` sets any ID not in the list to null and logs a warning, the same way the remediation path treats hallucinated actions (workers CLAUDE.md, rule 10).
- Triage may also receive the list; builder's call.

### Tests (must exist, per the R5 provenance pass)

- Fixtures for the change record and `POST /changes` are derived from the field table above, not from the implementation.
- An end-to-end test through real core (`Store(tmp_path)`), not stubs: post a breach and a change, run the session module to close a window, and assert the snapshot's `change_candidates` contains the change ID. Then assert the investigation prompt contains it.
- A burst test: more matching changes than one page, and the causing change still reaches the snapshot.
- A failure test: core returns 5xx for `/changes`, the snapshot is still emitted with `status: "failed"`, and the metric increments.
- A change older than the lookback, a change after the anchor plus skew, and a change on an unrelated service are all excluded.
- A change on a dependency declared as `component:default/<name>` in the manifest is found and reported with `dependency_of`.
- A manifest fetch failure gives `status: "partial"` and still finds same-service changes.
- A hallucinated `change_candidate` ID becomes null.

## Rollout

Three beads, gated and merged in order: common (model, envelope helper, client methods; release), core (table, routes, OpenAPI; raise common floor; release), workers (correlate lookup, respond prompt; raise common floor). The workers change can ship behind no flag: with no changes posted, snapshots carry an empty list and behavior is unchanged.

## Left to the Builder

- Exact pagination shape for `GET /changes` (cursor or offset), as long as truncation is explicit.
- The paging hard cap in correlate.
- Whether triage also sees changes.
- Prompt wording for the "Recent changes" section.
- Whether `generate_summary` mentions changes.


## Decided Without Asking (check these)

- **Only changes before the breach count**, with a 60-second skew allowance, measured from the first breach event in the window. Ranking switches from absolute distance to "closest before".
- **Dependencies come from manifests in core**, fetched per snapshot, same as respond's tier lookup. Without a manifest, only the service's own changes are checked (`status: "partial"`).
- **Service names are normalized** by stripping `component:<namespace>/` refs, in one shared helper.
- **Environment filter on**, using the window's environment.
- **`ChangeEvent` maps onto the existing `SitRepEvent(type=CHANGE)`** so the legacy CLI keeps its ranking code path.

- **Auth:** core's routes have no authentication today (no auth code in `nthlayer-core/src/nthlayer_core/server.py`). `POST /changes` matches them. Anything that can reach core can post a change, which is no worse than `POST /verdicts`.
