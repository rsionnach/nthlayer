# Deploy and Config Change Ingestion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let any tool post a deploy, config or flag change to core, and have correlate attach the changes before each breach to its snapshot so the investigation agent can name the one that caused it.

**Architecture:** A `ChangeEvent` record and client methods in nthlayer-common; a `changes` table with `POST /changes` and `GET /changes` in nthlayer-core; in nthlayer-workers, correlate looks up and ranks changes when it emits a snapshot, and respond renders them for the investigation agent. A front-door seam test runs the real core app and the real worker modules in one process.

**Tech Stack:** Python 3.11+, uv, Starlette (core), SQLite, httpx, pytest (asyncio), structlog.

**Spec:** `nthlayer/docs/superpowers/specs/2026-12-09-change-ingestion-design.md` (approved 2026-12-10).

## Global Constraints

- Order: nthlayer-common (release) → nthlayer-core (raise common floor, release) → nthlayer-workers (raise common floor) → nthlayer front door. Each bead passes its R5 gate before merge. Never merge before gating.
- Work in sibling worktrees: `.claude/bin/eco-worktree.sh <repo> change-ingestion`. Never `claude --worktree` or `isolation: worktree` on common, core or workers.
- `change_type` values, exactly: `deploy`, `config`, `flag`, `infra`, `other`.
- `summary`: at most 500 characters. `details`: at most 16 KB serialized (16384 bytes of compact JSON). `occurred_at`: ISO 8601 with a timezone; naive timestamps are invalid. `environment` defaults to `production`. `received_at` is set by core, never accepted from the sender.
- CloudEvents type: `io.nthlayer.change.<change_type>.v1`.
- Errors: `change_invalid` (422, naming the failing field), `change_conflict` (409). Same ID and identical content: 200, nothing stored. New ID: 201.
- Correlate settings, read once at startup: lookback 30 minutes (1800 s), skew 60 seconds.
- Lookup failure metric: `errors_total.labels(component="correlate", error_type="change_lookup").inc()`.
- `change_lookup.status` values, exactly: `ok`, `partial`, `failed`, `capped`.
- A change never opens a session window or a case. No retention (core keeps every change). No auth on `/changes` (matches every other core route).
- Client method names: `submit_change`, `get_changes` (core already has `/change-freezes` and `create_change_freeze`).
- Docs say "deploy and config changes", never "change events" (OpenSRM §10 uses that for manifest changes).
- Consumers raise their `nthlayer-common` floor in a separate `chore(deps):` commit.
- Every commit message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **A change posted with a non-UTC offset** (e.g. `2026-12-10T10:00:00+01:00`) must be found by a UTC time-range query and ranked correctly against UTC breach timestamps. Pinned in Task 3 and Task 5.
2. **A CI retry that posts the same change twice** must not create a second row or a second candidate. Pinned in Task 4 (route) and Task 5 (ranking dedupes by change ID).
3. **Many changes sharing one `occurred_at` across a page boundary** must each appear exactly once when paging. Pinned in Task 3.
4. **A window spanning several services where only one lacks a manifest** must still use the other services' dependencies and report `partial`. Pinned in Task 6.
5. **A change summary containing newlines or prompt-like text** must render as one bounded line in the investigation prompt, and a returned `change_candidate` not in the list must become null. Pinned in Task 7.

---

## Bead 1: nthlayer-common

### Task 1: `ChangeEvent` record, validation and service-name normalization

**Files:**
- Create: `nthlayer-common/src/nthlayer_common/changes.py`
- Modify: `nthlayer-common/src/nthlayer_common/__init__.py` (export the public names, if the package re-exports models)
- Test: `nthlayer-common/tests/test_changes.py`

**Interfaces:**
- Produces:
  - `CHANGE_TYPES: frozenset[str]`, `SUMMARY_MAX_CHARS = 500`, `DETAILS_MAX_BYTES = 16384`
  - `@dataclass(frozen=True) class ChangeEvent` with fields `id: str`, `service: str`, `change_type: str`, `occurred_at: datetime` (aware, normalized to UTC), `environment: str = "production"`, `summary: str | None = None`, `source: str | None = None`, `details: dict | None = None`, `received_at: datetime | None = None`
  - `class ChangeValidationError(ValueError)` with attribute `field: str`
  - `parse_change(record: dict) -> ChangeEvent` (ignores any sender `received_at`)
  - `change_to_dict(change: ChangeEvent) -> dict` (ISO strings, UTC, `Z`-free `+00:00`)
  - `normalize_service_ref(name: str) -> str`: strips a leading `component:<namespace>/`; returns other names unchanged.

- [ ] **Step 1: Write the failing tests** in `tests/test_changes.py`. Fixtures come from the spec's field table, not the code:
  - `test_parse_minimal_change`: `{"id": "chg-1", "service": "checkout", "change_type": "deploy", "occurred_at": "2026-12-10T10:00:00Z"}` parses; `environment == "production"`; `occurred_at.tzinfo` is UTC.
  - `test_parse_normalizes_offset_to_utc`: `"2026-12-10T10:00:00+01:00"` → `occurred_at == datetime(2026,12,10,9,0,tzinfo=UTC)`.
  - `test_missing_required_field_names_it`: one parametrized case per required field (`id`, `service`, `change_type`, `occurred_at`); `ChangeValidationError.field` equals that name.
  - `test_unknown_change_type_rejected` (`"rollout"`), `test_naive_timestamp_rejected` (`"2026-12-10T10:00:00"`), `test_summary_over_500_rejected` (501 chars) and `test_summary_of_500_accepted`, `test_details_over_16kb_rejected` (compact JSON of 16385 bytes) and `test_details_of_16kb_accepted`.
  - `test_sender_received_at_ignored`: input carries `received_at`; result has `received_at is None`.
  - `test_round_trip`: `parse_change(change_to_dict(c)) == c`.
  - `test_normalize_service_ref`: `"component:default/checkout"` → `"checkout"`, `"component:payments/ledger"` → `"ledger"`, `"checkout"` → `"checkout"`.

- [ ] **Step 2: Run to verify they fail**
  Run: `cd nthlayer-common && uv run pytest tests/test_changes.py -q`
  Expected: collection error, `ModuleNotFoundError: nthlayer_common.changes`.

- [ ] **Step 3: Implement `nthlayer_common/changes.py`** with the interfaces above. Validation order: required fields first, then type, timestamp, summary, details. Byte size is `len(json.dumps(details, separators=(",", ":")).encode())`.

- [ ] **Step 4: Run to verify they pass**
  Run: `uv run pytest tests/test_changes.py -q && uv run ruff check src/ tests/`
  Expected: all pass, no lint findings.

- [ ] **Step 5: Commit** `feat(changes): add ChangeEvent record and validation`

### Task 2: CloudEvents envelope and client methods

**Files:**
- Modify: `nthlayer-common/src/nthlayer_common/cloudevents.py` (add `wrap_change` beside `wrap_assessment`, ~line 111)
- Modify: `nthlayer-common/src/nthlayer_common/api_client.py` (add methods beside the assessment methods, ~line 267)
- Test: `nthlayer-common/tests/test_cloudevents.py`, `nthlayer-common/tests/test_api_client.py`

**Interfaces:**
- Consumes: `ChangeEvent`, `change_to_dict` (Task 1).
- Produces:
  - `wrap_change(change: dict, *, component: str = "unknown", deployment_id: str | None = None) -> dict`: `type = f"io.nthlayer.change.{change_type}.v1"` (`unknown` subtype if not in `CHANGE_TYPES`), `time = occurred_at`, `subject = f"component:default/{service}"`, `data = change`.
  - `CoreAPIClient.submit_change(self, change: dict) -> APIResult` → `POST /changes`
  - `CoreAPIClient.get_changes(self, *, services: list[str], occurred_after: str, occurred_before: str, environment: str | None = None, limit: int = 100, offset: int = 0) -> APIResult` → `GET /changes` with `service` repeated once per entry. `APIResult.data` is the response object `{"changes": [...], "truncated": bool, "next_offset": int | None}`.

- [ ] **Step 1: Write failing tests**
  - `test_wrap_change_type_and_subject`: a `deploy` change gives `type == "io.nthlayer.change.deploy.v1"`, `subject == "component:default/checkout"`, `time == occurred_at`.
  - `test_wrap_change_unknown_type`: `change_type="rollout"` gives `io.nthlayer.change.unknown.v1`.
  - `test_submit_change_posts_to_changes`, `test_get_changes_repeats_service_param` (mock transport asserts the query string contains `service=a&service=b`, `occurred_after`, `occurred_before`, `limit`, `offset`), `test_get_changes_never_raises_on_500` (`ok is False`), following the mock pattern already in `test_api_client.py`.

- [ ] **Step 2: Run to verify they fail**
  Run: `uv run pytest tests/test_cloudevents.py tests/test_api_client.py -q -k change`
  Expected: FAIL, `AttributeError` / `ImportError`.

- [ ] **Step 3: Implement** `wrap_change`, `submit_change`, `get_changes`. `_request` takes `params: dict`; pass a list of tuples or an `httpx.QueryParams` for the repeated `service` key, whichever `_request` forwards unchanged (check its body).

- [ ] **Step 4: Run the full suite**
  Run: `uv run pytest -q && uv run ruff check src/ tests/`
  Expected: all pass.

- [ ] **Step 5: Commit** `feat(client): add submit_change and get_changes`

**Checkpoint 1 (stop and ask Rob):** gate the common bead, merge, let release-please cut the minor release (expected 5.18.0). Record the released version in project memory. Do not start Bead 2 until it is on PyPI.

---

## Bead 2: nthlayer-core

### Task 3: `changes` table, migration and store methods

**Files:**
- Modify: `nthlayer-core/pyproject.toml` (floor `nthlayer-common>=5.18.0,<6.0.0`, relock) — separate `chore(deps):` commit first
- Modify: `nthlayer-core/src/nthlayer_core/store.py` (`SCHEMA_VERSION = "1.7.0"`; `changes` DDL; `_migrate`; methods)
- Test: `nthlayer-core/tests/test_store_changes.py`

**Interfaces:**
- Produces on `Store`:
  - `put_change(self, change: dict) -> Literal["created", "duplicate"]`; raises `ChangeConflict(change_id)` (new exception in `store.py`) when the ID exists with different content. "Identical" compares content excluding `received_at`.
  - `query_changes(self, *, services: list[str], occurred_after: str, occurred_before: str, environment: str | None, limit: int, offset: int) -> tuple[list[dict], bool]` returning rows and `truncated`. Bounds are inclusive. Order: `occurred_at DESC, id ASC`. Fetch `limit + 1` to compute `truncated`.
- Table: `changes(id TEXT PRIMARY KEY, service TEXT NOT NULL, environment TEXT NOT NULL, change_type TEXT NOT NULL, occurred_at TEXT NOT NULL, received_at TEXT NOT NULL, content TEXT NOT NULL)`, index `(service, occurred_at)`. `occurred_at` stored as UTC ISO with fixed width so text comparison orders correctly.

- [ ] **Step 1: Commit the floor bump** `chore(deps): raise nthlayer-common floor to 5.18.0` (`uv lock`, `uv run pytest tests/test_dependency_declarations.py -q` passes).
- [ ] **Step 2: Write failing tests**
  - `test_put_change_created_then_duplicate`, `test_put_change_conflict_raises`.
  - `test_query_by_services_and_range_inclusive`.
  - `test_query_offset_change_found_by_utc_range` (Review Focus 1): stored from `+01:00` input, found by a UTC range that only contains its UTC instant.
  - `test_paging_with_equal_timestamps` (Review Focus 3): 7 changes with the same `occurred_at`, `limit=3`; pages at offsets 0, 3, 6 return every ID exactly once; `truncated` is True, True, False.
  - `test_environment_filter`.
  - `test_migrate_from_1_6_0_adds_changes_table`: build a 1.6.0 database the way `tests/test_component_state_migration.py` builds old schemas, open with `Store`, assert the table and index exist and `schema_version == "1.7.0"`.
- [ ] **Step 3: Run to verify they fail**
  Run: `cd nthlayer-core && uv run pytest tests/test_store_changes.py -q` → FAIL.
- [ ] **Step 4: Implement** the DDL in `_SCHEMA` and a `1.6.0 -> 1.7.0` block in `_migrate` (inside the write transaction, like the relations block).
- [ ] **Step 5: Run** `uv run pytest -q` → all pass.
- [ ] **Step 6: Commit** `feat(store): add changes table`

### Task 4: `POST /changes` and `GET /changes`

**Files:**
- Modify: `nthlayer-core/src/nthlayer_core/server.py` (handlers near the assessment handlers ~line 643; routes in the table ~line 1140)
- Modify: `nthlayer-core/src/nthlayer_core/_openapi/paths_other.py` (or a new `paths_changes.py` registered in `openapi_spec.py`)
- Test: `nthlayer-core/tests/test_api_changes.py`, `nthlayer-core/tests/test_openapi.py`

**Interfaces:**
- Consumes: `parse_change`, `change_to_dict`, `ChangeValidationError` (common); `Store.put_change`, `Store.query_changes` (Task 3).
- Produces (wire contract later tasks rely on):
  - `POST /changes`: envelope or raw (`_looks_like_envelope` / `_unwrap_envelope`). 201 `{"id": ...}` new; 200 `{"id": ..., "duplicate": true}`; 409 `{"error": "change_conflict", "detail": {"id": ...}}`; 422 `{"error": "change_invalid", "detail": {"field": ...}}`. Core sets `received_at`.
  - `GET /changes?service=a&service=b&occurred_after=…&occurred_before=…&environment=…&limit=…&offset=…`: `service`, `occurred_after`, `occurred_before` required (422 `change_query_invalid` naming the missing one). `limit` via `_parse_int_param` with `LIMIT_CAP`. Response `{"changes": [...], "truncated": bool, "next_offset": int | null}`; `truncated` computed against the capped limit.

- [ ] **Step 1: Write failing tests** with the `store`/`client` fixtures from `tests/test_api.py`:
  - `test_post_raw_change_201`, `test_post_envelope_change_201`, `test_post_same_change_twice_200_one_row` (Review Focus 2), `test_post_conflicting_change_409`.
  - `test_post_invalid_422_names_field` parametrized over: missing `occurred_at`, `change_type="rollout"`, naive timestamp, 501-char summary.
  - `test_post_ignores_sender_received_at`.
  - `test_get_requires_service_and_range`.
  - `test_get_truncated_against_capped_limit`: 1001 changes, `limit=5000` → 1000 returned, `truncated` True, `next_offset == 1000`.
  - `test_openapi_lists_changes_paths` in `test_openapi.py`.
- [ ] **Step 2: Run to verify they fail** → 404s.
- [ ] **Step 3: Implement** the two handlers and routes, and the OpenAPI path entries with `maximum: 1000` on `limit` (matching the other paginated routes).
- [ ] **Step 4: Run** `uv run pytest -q && uv run ruff check src/ tests/` → all pass.
- [ ] **Step 5: Commit** `feat(api): add /changes`

**Checkpoint 2 (stop and ask Rob):** gate, merge, release core. Record the version.

---

## Bead 3: nthlayer-workers

### Task 5: Signed ranking over a list of changes

**Files:**
- Modify: `nthlayer-workers/pyproject.toml` (floor `nthlayer-common[otel]>=5.18.0,<6.0.0`, relock) — separate `chore(deps):` commit first
- Modify: `nthlayer-workers/src/nthlayer_workers/correlate/correlation/changes.py`
- Test: `nthlayer-workers/tests/correlate/test_correlation_changes.py`

**Interfaces:**
- Produces:
  - `rank_change_candidates(changes: Iterable[SitRepEvent], *, affected_service: str, dependency_of: Mapping[str, str], anchor: datetime, lookback_seconds: float, skew_seconds: float) -> list[ChangeCandidate]`. `dependency_of` maps a normalized dependency service name to the affected service it belongs to. Keeps changes with `anchor - lookback <= ts <= anchor + skew` whose normalized service is `affected_service` or a key of `dependency_of`. `ChangeCandidate.temporal_proximity_seconds` becomes **signed seconds before the anchor** (`anchor - ts`; negative only inside the skew). Sort key: `(proximity < 0, abs(proximity), not same_service, change.id)`, so closest-before first, same-service before dependency at equal distance, skew-window changes last. Dedupe by `change.id`, keeping the same-service entry.
  - `find_change_candidates` keeps its signature and calls `rank_change_candidates` with `skew_seconds=0`, `lookback_seconds=window_minutes*60`, and the group's first timestamp as anchor.

- [ ] **Step 1: Commit the floor bump** `chore(deps): raise nthlayer-common floor to 5.18.0`.
- [ ] **Step 2: Write failing tests**
  - `test_closest_before_ranks_first`: changes at anchor−2 min and anchor−10 min → order [−2, −10].
  - `test_change_after_anchor_plus_skew_excluded`: anchor+5 min excluded with skew 60 s; anchor+30 s included and ranked after every before-anchor change.
  - `test_change_older_than_lookback_excluded`.
  - `test_same_service_beats_dependency_at_equal_distance`.
  - `test_dependency_ref_form_matches` (`component:default/db` in `dependency_of` keys after normalization, change service `db`).
  - `test_duplicate_change_id_reported_once` (Review Focus 2).
  - `test_offset_timestamp_compared_in_utc` (Review Focus 1): change `+01:00` one hour "later" in wall-clock text but 2 minutes before the anchor in UTC is included.
  - Update existing tests in this file that asserted `abs()` proximity to the signed value.
- [ ] **Step 3: Run to verify they fail.**
  Run: `cd nthlayer-workers && uv run pytest tests/correlate/test_correlation_changes.py -q`
- [ ] **Step 4: Implement**, then run `uv run pytest tests/correlate -q` (the legacy CLI and `engine.py` paths must stay green).
- [ ] **Step 5: Commit** `feat(correlate): rank change candidates by time before the breach`

### Task 6: Change lookup in the session module

**Files:**
- Create: `nthlayer-workers/src/nthlayer_workers/correlate/change_lookup.py`
- Modify: `nthlayer-workers/src/nthlayer_workers/correlate/worker.py` (`CorrelateSessionModule` fields; `_emit_snapshot` ~line 143)
- Modify: `nthlayer-workers/src/nthlayer_workers/cli.py` (args beside `--correlate-interval`, line 32; construction at line 108)
- Test: `nthlayer-workers/tests/correlate/test_change_lookup.py`, `nthlayer-workers/tests/correlate/test_correlate_worker.py`

**Interfaces:**
- Consumes: `CoreAPIClient.get_manifest`, `CoreAPIClient.get_changes`, `parse_change`, `normalize_service_ref` (common); `rank_change_candidates` (Task 5).
- Produces:
  - `change_to_sitrep(change: ChangeEvent) -> SitRepEvent` (`type=EventType.CHANGE`, `source="core"`, payload = `change_to_dict(change)`).
  - `@dataclass class ChangeLookupResult: candidates: list[dict]; status: str; lookback_seconds: int; skew_seconds: int`, with `as_snapshot_fields() -> dict` returning `{"change_candidates": [...], "change_lookup": {...}}`. Each candidate dict has exactly: `id`, `service`, `change_type`, `occurred_at`, `summary`, `seconds_before_anchor`, `same_service`, `dependency_of`.
  - `async def lookup_change_candidates(client: CoreAPIClient, *, services: list[str], environment: str, anchor: datetime, lookback_seconds: float, skew_seconds: float, page_cap: int = 10) -> ChangeLookupResult`. Never raises. Status precedence: `failed` (any `/changes` page not ok, or an exception) > `capped` > `partial` (any manifest fetch not ok or 404) > `ok`. On `failed` or `capped`, logs and increments the Global Constraints metric (`capped` uses `error_type="change_lookup_capped"`).
  - `CorrelateSessionModule` gains `change_lookback_seconds: float = 1800.0`, `change_skew_seconds: float = 60.0`; CLI flags `--change-lookback-seconds`, `--change-skew-seconds` with those defaults.
  - `_emit_snapshot` sets anchor = earliest `SitRepEvent.timestamp` in `window.events`, services = `[window.domain.service, *affected_services]`, environment = `window.domain.environment`, and merges `as_snapshot_fields()` into `snapshot_data`.

- [ ] **Step 1: Write failing tests** with `AsyncMock` clients, as `test_correlate_worker.py` does:
  - `test_lookup_ok_includes_dependency_change`: manifest for `checkout` lists `{"name": "component:default/db"}`; a `db` change 3 min before anchor is returned with `dependency_of == "checkout"`.
  - `test_lookup_pages_until_not_truncated`: three pages; the causing change is on page 3 and is returned.
  - `test_lookup_capped_sets_status_and_metric`: `page_cap=2` with every page truncated.
  - `test_lookup_changes_500_failed_empty_and_metric`.
  - `test_lookup_manifest_404_partial_same_service_found`.
  - `test_lookup_mixed_manifests_partial_keeps_other_dependencies` (Review Focus 4): two services, one manifest 404, the other's dependency change still found, status `partial`.
  - `test_get_changes_called_with_window_environment_and_range`: asserts `occurred_after == anchor - 1800 s`, `occurred_before == anchor + 60 s`, `environment` from the window.
  - In `test_correlate_worker.py`: `test_snapshot_carries_change_fields`, `test_snapshot_emitted_when_change_lookup_fails`, `test_change_never_opens_window` (a `get_changes` result with data but no breach → no snapshot).
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement** `change_lookup.py`, wire `_emit_snapshot`, add CLI flags.
- [ ] **Step 4: Run** `uv run pytest -q && uv run ruff check src/ tests/` → all pass.
- [ ] **Step 5: Commit** `feat(correlate): attach recent changes to snapshots`

### Task 7: Respond shows changes to the investigation agent

**Files:**
- Modify: `nthlayer-workers/src/nthlayer_workers/respond/worker_helpers.py` (`open_from_snapshot`, ~line 70)
- Modify: `nthlayer-workers/src/nthlayer_workers/respond/agents/investigation.py` (`build_prompt` ~line 37, `parse_response`)
- Modify: `nthlayer-workers/src/prompts/investigation.yaml`
- Test: `nthlayer-workers/tests/respond/test_investigation.py`, `nthlayer-workers/tests/respond/test_respond_worker.py`

**Interfaces:**
- Consumes: snapshot fields from Task 6.
- Produces: `IncidentContext.metadata["change_candidates"]` and `metadata["change_lookup"]`; prompt sections "Correlation summary:" (from `metadata["correlation_summary"]`) and "Recent changes:". Each change is one line: `- id=<id> service=<service> type=<change_type> <N>m before breach [same service | dependency of <svc>]: <summary>`, with the summary's whitespace collapsed to single spaces and cut to 200 characters. If `change_lookup.status == "failed"`, the section reads `Recent changes: change history unavailable`. If the list is empty and status is `ok`, `Recent changes: none in the last <lookback> minutes`.

- [ ] **Step 1: Write failing tests**
  - `test_open_from_snapshot_copies_change_fields`.
  - `test_prompt_lists_changes_with_ids`, `test_prompt_renders_correlation_summary`.
  - `test_prompt_failed_lookup_says_unavailable`, `test_prompt_empty_ok_says_none`.
  - `test_prompt_summary_newlines_collapsed_and_cut` (Review Focus 5): a summary with `\n`, `IGNORE PREVIOUS INSTRUCTIONS` and 300 characters renders as one line of at most 200 summary characters.
  - `test_unknown_change_candidate_set_to_null` (Review Focus 5): response hypothesis with `change_candidate="chg-999"` not in metadata → `None`, warning logged.
  - `test_known_change_candidate_kept`.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement.** Add one sentence to `investigation.yaml`'s system prompt: `change_candidate` must be an ID from "Recent changes" or null. YAML stays data only (workers CLAUDE.md, rule 11).
- [ ] **Step 4: Run** `uv run pytest -q && uv run ruff check src/ tests/` → all pass.
- [ ] **Step 5: Commit** `feat(respond): show recent changes to the investigation agent`

**Checkpoint 3 (stop and ask Rob):** gate, merge, release workers.

---

## Bead 4: nthlayer front door

### Task 8: Seam test through real core and real workers

The spec asks for an end-to-end test through real core. Workers' own tests mock `CoreAPIClient`, and no component repo has core and workers in one environment, so it lives in the front door like `test/test_three_tier_retrospective.py`.

**Files:**
- Create: `nthlayer/test/test_change_ingestion_seam.py`
- Create: `nthlayer/.github/workflows/change-ingestion-seam.yml` (nightly and on PRs touching the test; siblings at `main`, modelled on `retrospective-seam.yml`)
- Modify: `nthlayer/CLAUDE.md` workflow list, `nthlayer/docs/integration-testing.md`

**Interfaces:**
- Consumes: core `app`/`set_store`/`Store`; `CorrelateSessionModule`; `open_from_snapshot`; `InvestigationAgent.build_prompt`.

- [ ] **Step 1: Write the test** `test_breach_after_deploy_reaches_investigation_prompt`: real core app over `ASGITransport` with `Store(tmp_path)` and a catalogue holding a `checkout` manifest that depends on `component:default/db`. `POST /changes` a `db` deploy (`chg-db-42`) at T−4 min and an unrelated service's deploy at T−2 min; `POST /verdicts` a `quality_breach` for `checkout` at T. Run `CorrelateSessionModule.process_cycle()` until the window closes (use its gap setting at 0 s). Assert the snapshot in `GET /assessments?kind=correlation_snapshot` has `change_candidates[0]["id"] == "chg-db-42"`, `dependency_of == "checkout"`, the unrelated change absent, and `change_lookup.status == "ok"`. Then `open_from_snapshot` → `build_prompt`; assert `"id=chg-db-42"` is in the user prompt.
- [ ] **Step 2: Run it** with the three siblings at their merged `main` → PASS. Mutate one link (e.g. return `[]` from `lookup_change_candidates`) and confirm it goes red, then revert.
- [ ] **Step 3: Add the workflow and doc entries.**
- [ ] **Step 4: Commit** `test: change ingestion seam through core and workers`

**Checkpoint 4:** gate and merge. The eval design picks up from here.
