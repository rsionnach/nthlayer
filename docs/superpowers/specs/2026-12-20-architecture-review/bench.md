# nthlayer-bench 1.12.1: architecture review

## Summary
The operator writes are carefully engineered: fixed ids, identical replays, a per-case in-flight claim, a modal confirm, and a reject that resumes from core's state. The read side and the operator's session are weaker.
1. One case id that is not a valid Textual identifier (core accepts any id, for example `case-svc.v2`) crashes the whole TUI on the first refresh (verified).
2. The operator's name is self-asserted with no authentication, defaulting to the shared label `operator`, so approvals and rejects in core name whoever the flag says.
3. Degraded and offline behaviour is partial: queued notes live in memory only (09d3); the connection indicator is hidden and the case list is rebuilt every 5 s (8545); a stale list keeps its rows with no "as of" time.

## Sound, keep
- Polling at 5 s with skip-if-locked on every poller (`widgets/case_bench.py:101-104`, `app.py:286-291`, `sre/write_queue.py:105-108`) is right for one operator against a single-node core. Server push (SSE or a websocket) is not warranted until core has a change feed. The proposed workers-event-triggered-reconcilers decision adds one, and bench could subscribe to it later.
- Every operator write is idempotent:
  - The approval id is fixed per proposal (`sre/remediation_approve.py:79-81`, `:198`), and 409 is read as already approved (`:227-230`).
  - The reject body is built once and replayed exactly (`screens/case_detail.py:242-245`, `:256`).
  - Note ids are fixed at enqueue time, with 409 dropped (`sre/write_queue.py:466-471`).
  - This is the idempotency-key pattern, and it makes common's retry of a POST on 5xx safe.
- Double-submit guard: one per-case claim held at app level across both decision kinds (`screens/case_detail.py:59-70`, `:185-194`). It is claimed again after the modal closes (`:238`, `:310`), and released on unmount if the read never started (`:177-183`).
- Explicit confirm: a modal that shows the proposal and its effect, with Esc writing nothing (`screens/approve_proposal.py`, `screens/reject_proposal.py`). Model text is shown with `markup=False`.
- The two-step reject (override, then resolve) is a saga that resumes from core's state. On the next `x` it re-reads the chain, and `override_recorded` turns it into a resolve-only step (`screens/case_detail.py:210-216`, `sre/remediation_reject.py:1-29`). There is no local state to drift, which is the right call.
- Eligibility is re-read from core on each key press, not taken from the cached view (`screens/case_detail.py:201`, `:281`).
- Fail-closed rendering: severity and age become None rather than an invented value (CLAUDE.md rules 5 and 7). The first escalation poll sets a baseline and returns nothing (`sre/escalation.py:150-156`).
- Every action outcome reaches core as a verdict or override, which is the durable audit trail. Each attempt is also logged locally (`sre/remediation_approve.py:257-264`).
- Reconnect backoff on the health poll (`app.py:60-73`).

## Findings
| # | Area | Practice | Current (file:line) | Gap | Severity | Recommendation | Known bead |
|---|---|---|---|---|---|---|---|
| 1 | Refresh robustness | Validate external data at the boundary; one bad row must not take down the UI | `widgets/case_bench.py:141`: `item_id = f"case-{case.case_id}"` used as the Textual widget id; core's `post_case` accepts any id (`nthlayer-core server.py:887-917`) | Textual allows only letters, digits, `_` and `-` in ids. One case whose id holds `.`, `:` or `/` raises `BadIdentifier` in the refresh callback, which `_do_refresh` does not catch (`:106-114`), and the app exits with code 1. It happens again on every relaunch while the case is open. Verified. | high | Key list items by an index or a sanitized token, and keep the case id in the `_items_by_id` map. Catch unexpected exceptions per refresh, render them as an inline error, and keep running. | none (8545 covers the same rebuild code, not this crash) |
| 2 | Operator identity | Authenticated principal for audit; non-repudiation | `sre/operator_identity.py:526-547`, `cli.py:643-657`: name from `--operator` or `$NTHLAYER_OPERATOR`, default `operator`; core takes it verbatim (`sre/remediation_approve.py:191-192`) | Anyone can approve or reject as anyone, and the default records every unnamed operator as the same `operator`. The approval's `producer.instance` is the literal `"operator"` (`:190`). This matches core's no-auth posture, so it is not a defect at a single-operator stage. It does block multi-operator production use, and respond acts on these records. | medium | At minimum, refuse `a` and `x` while the operator is the default label (notes may stay). When core gains auth, take identity from the token and stop sending a reviewer field. | none (core auth not filed) |
| 3 | Offline writes | Durable local queue, or warn before discarding | `sre/write_queue.py:355-357`: in memory only; `app.py:150-152`: `q` quits with no check of `len(write_queue)` | Notes typed during an outage are silently lost on quit. A non-409 4xx stays queued forever with no way to clear it (`:472-477`). | medium | Confirm before quitting when the queue is not empty (cheap), then persist it later as the bead plans. Drop permanent 4xx entries and toast them. | 09d3, 055e |
| 4 | UI state on refresh | Diff updates and keep the selection; show data age | `widgets/case_bench.py:128`: `list_view.clear()` then a full rebuild every 5 s; `_render_error` (`:150-152`) clears the status line but leaves the stale rows | The cursor resets each tick. During an outage the old list stays on screen under "Core unreachable" with no timestamp, so it is hard to tell how old it is. | medium | Update rows in place by key and restore the highlighted case. Show "as of HH:MM:SS" and dim the list after a failed refresh. | 8545 |
| 5 | Degraded visibility | Make connection state visible | `app.py:235-245`: `ConnectionStatus` sits on the base screen, and `on_mount` pushes the queue over it (`:260`) | The health poller runs but its result is never seen. | medium | Move it to a Header/Footer element shared by all screens, or a screen-independent widget. | 8545 |
| 6 | Concurrency between operators | Leases / optimistic locking for human actions | Actions do not take the case lease (`nthlayer-common api_client.py:364-371` exists but is unused in `src/`) | Two operators can act on one case at once. Core settles it (409 on the second override, a fixed approval id), and respond lets a reject win, so data is safe. Operators can still race, approve and reject at the same time, and see confusing toasts. | low | Take the lease on opening a decision dialog and release it on close or timeout. | o6c5 |
| 7 | Slow core | Timeouts sized to the caller | `app.py:216`: `CoreAPIClient(base_url=...)` with common's defaults: 30 s timeout, 3 retries (`api_client.py:50-54`) | Against a blackholed core one call can take about 127 s (4 x 30 s plus backoff). Panels show nothing new, and a decision stays in flight that long before "did not confirm". Skip-if-locked stops pile-up but not staleness. | low | A bench-specific client with about a 5 s timeout and 1 retry for reads. Keep retries for the idempotent writes. | none |
| 8 | Escalation coverage | Do not miss events under bursts | `sre/escalation.py:50`, `:97-99`: newest 20 `quality_breach` per 5 s poll | More than 20 breaches between polls are never toasted. `_seen_ids` grows without bound (`:141-147`, acknowledged). Fine at demo scale. | low | Poll with `created_after` = the last seen `created_at` (common already supports it, `api_client.py:203`), then prune `_seen_ids` by age. | none |
| 9 | Truncation | Pagination, or show truncation | `sre/case_bench.py:77`, `:87`: `limit=100` | With more than 100 open cases the rest are silently hidden, and the status counts look complete. | low | Show "showing 100 of N+" when a full page comes back, as `sre/situation_board.py:184` already does for thresholds. | none |
| 10 | Local logs | Structured logs that persist | No logging handler anywhere in `src/` (grep for `basicConfig`/`addHandler` finds nothing); the docs say bench does not configure logging | The "every outcome is logged" lines (`sre/remediation_reject.py:299-306`) go nowhere durable while the TUI owns the terminal. Core's records stay the audit trail, so this is low. | low | `--log-file` with a rotating JSON file handler, holding case_id, remediation_id and outcome. | none |
| 11 | Dependency hygiene | Bound majors of fast-moving deps | `pyproject.toml`: `"textual>=1.0"`, `"httpx>=0.27"` with no ceiling | Textual ships breaking majors often, so a fresh install can pick up an untested major. The repo's own rule 11 applies to common only. | low | Add a ceiling at the next major for textual (and httpx), matching rule 11. | none |

## Verified by running
Published `nthlayer-bench==1.12.1` driven headlessly (`App.run_test`, script outside the package, `python -I`) against `nthlayer-core==4.6.1` on 127.0.0.1:18751. Data is under `run/bench/`. Core was killed by PID afterwards.
```
$ curl -X POST /cases -d '{"id":"case-ok",...}'        -> {"id":"case-ok","priority":"P1"} HTTP 201
$ curl -X POST /cases -d '{"id":"case-svc.v2",...}'    -> {"id":"case-svc.v2","priority":"P1"} HTTP 201
$ uvx --from nthlayer-bench==1.12.1 python -I drive.py http://127.0.0.1:18751
BadIdentifier: 'case-case-svc.v2' is an invalid id; identifiers must contain
only letters, numbers, underscores, or hyphens, and must not begin with a number.
final return_code: 1
```
Read in source only: the rest, including the claim and replay logic, the in-memory queue, the hidden indicator, the client timeouts, the escalation window and the unconfigured logging.

## Proposed decisions
**Operator identity for decisions.** Decide what "who approved" means before respond's `RESPOND_APPROVED_ACTIONS` is turned on anywhere that matters. Recommended interim rule: bench refuses approve and reject under the default label, and core's eventual auth supplies the principal, so the reviewer field becomes advisory. The alternative is to keep self-assertion and lean on host access control (whoever can run bench on the box is trusted). That is acceptable for single-operator use but leaves no non-repudiation.

No decision is needed for polling vs subscription now. Revisit it when the core change feed from the workers-event-triggered-reconcilers decision lands.

## Sources
- nthlayer-bench (main checkout, 1.12.1): `src/nthlayer_bench/app.py`, `cli.py`, `screens/case_detail.py`, `screens/approve_proposal.py`, `screens/reject_proposal.py`, `widgets/case_bench.py`, `widgets/reasoning_capture.py`, `sre/write_queue.py`, `sre/operator_identity.py`, `sre/remediation_approve.py`, `sre/remediation_reject.py`, `sre/escalation.py`, `sre/case_bench.py`, `sre/situation_board.py`, `pyproject.toml`, `CLAUDE.md`
- nthlayer-common: `src/nthlayer_common/api_client.py:40-182`, `:198-230`, `:347-371`
- nthlayer-core: `src/nthlayer_core/server.py:887-917`
- nthlayer-workers: `src/nthlayer_workers/respond/approval.py:93-117`
- nthlayer front door: `docs-site/runtime/bench.md`
- Beads: opensrm-8545, opensrm-o6c5, opensrm-09d3, opensrm-055e
