# Bench

`nthlayer-bench` is the operator's terminal UI, built on [Textual](https://textual.textualize.io/). It shows the queue of open cases, a situation board, and for each case a paging brief, the operator's notes and a post-incident review. From a case you can reject (`x`) or approve (`a`) the remediation that respond proposed. Bench talks only to [core](core.md), over its HTTP API. It never opens the store, never calls workers or a model, and never runs an action itself: a reject is recorded as an override, an approval as a verdict that respond reads.

## Install and start

Bench needs a running core (`nthlayer-core serve`); see [Core](core.md) or [Run the stack locally](../getting-started/run-locally.md).

```bash
pip install nthlayer-bench
nthlayer-bench --core-url http://localhost:8000 --operator alice
```

Or with no install:

```bash
uvx --from nthlayer-bench==1.16.0 nthlayer-bench --core-url http://127.0.0.1:18431 --operator alice
```

`q` on the case queue quits.

## Configuration

| Flag or variable | Default | What it does |
|---|---|---|
| `--core-url URL` | `http://localhost:8000` | Core's base URL. |
| `--case-id ID` | none | Open that case's detail screen on launch, on top of the queue. An id containing `/`, `?`, `#` or starting with `..` is refused at startup. |
| `--operator NAME` | `$NTHLAYER_OPERATOR`, else `operator` | Who you are on a core without tokens: the author of your notes and the reviewer of your rejects and approvals. The default, `operator`, may write notes but not reject or approve. Not used when core knows you by a token. A name with a non-printable character (a tab, a no-break space) is refused at startup. |
| `NTHLAYER_OPERATOR` | unset | Used when `--operator` is not given. |
| `--plaintext-operator` | off | Record your name in core as given. Without it, core gets the SHA-256 hex of the name. The role label `operator` is never hashed. Not used when core knows you by a token. |
| `NTHLAYER_CORE_TOKEN` | unset | The token Bench sends to a core that runs with a tokens file. Read when Bench starts. |
| `-V`, `--version` | | Print the version. |

The header of every screen shows the connection to core, then the operator:

```
NthLayer Bench — Connected to core · operator: alice (hashed)
```

The connection reads `Checking core`, `Connected to core`, `Degraded core, data may be stale` (core answered `/health` with an error) or `No connection to core`; the title changes colour for the last two. Bench asks every 5 seconds, and backs off to 60 seconds while core does not answer.

### Who core says you are

Bench asks core who you are (`GET /whoami`) when it connects, every 30 seconds after that, and at each `x` or `a`. The answer decides the name in the header, the name core records, and whether you may reject or approve:

| Core | You give | Header | Recorded as | `x` reject | `a` approve |
|---|---|---|---|---|---|
| no tokens file | nothing | `operator: operator` | `operator` | no | no |
| no tokens file | `--operator alice` | `operator: alice (hashed)` | a hash of `alice` | yes | yes |
| tokens file | a token with the `operator` role | `operator: alice`, the token's principal | the principal | yes | yes |
| tokens file | a token with the `writer` role | the token's principal | the principal | yes | no |
| tokens file | a token with the `reader` role | the token's principal | nothing: core takes no writes from it | no | no |
| tokens file | no token, or one core does not know | `operator: not accepted by core` | nothing: core refuses its reads and writes | no | no |

While core does not answer, or answers with an error, both keys are refused too, whatever name you gave.

Where the answer is no, the key opens no dialog, sends nothing and says why:

```
TOAST [warning] : A decision needs a name: restart the Bench with --operator NAME, or set NTHLAYER_OPERATOR. Nothing was sent. Notes need no name.
```

```
TOAST [warning] : Core did not say who you are: it needs a token in NTHLAYER_CORE_TOKEN, read when the Bench starts. Nothing was sent.
```

`(hashed)` means core gets a hash of the name, not the name. The hash is unsalted and of the name exactly as typed, the same hash the [override adapter](override-adapter.md) uses, so one person shows up the same way in both only if they give the same string. A token's principal is recorded as it is, because core stores it on every record anyway.

## Screens and keys

Every panel polls core every 5 seconds. Textual's own keys also work (arrows, `tab`, `ctrl+p` for the command palette, `ctrl+q` to quit).

| Screen | Reached by | Keys |
|---|---|---|
| Case queue (home) | launch | `up`/`down` to move, `enter` to open a case, `s` situation board, `q` quit |
| Situation board | `s` from the queue | `escape` or `q` back |
| Case detail | `enter` on a case, or `--case-id` | `x` reject proposal, `a` approve proposal, `r` review, `escape` or `q` back |
| Reject or approve dialog | `x` or `a` | type an optional reason, `enter` to confirm, `escape` to cancel (nothing is written) |
| Post-incident review | `r` from case detail | `escape` or `q` back |

The screen text below was captured from published bench 1.12.1 against published core 4.6.1, driven headlessly with Textual's test driver, with two cases posted to core by hand. Bench has no screenshot mode of its own.

### Case queue

Open cases (`GET /cases?state=pending`), grouped under `P0` to `P3` (anything else under `Other`), oldest first within a group:

```
Active cases
P1: 2
P1
  case-1  checkout-api  [pending]  age=9m — checkout-api availability breached
  case-2  checkout-api  [pending]  age=9m — checkout-api availability breached
```

The list refreshes in place: the cursor stays on its case when others arrive or close.

With nothing open it says `No active cases.`; with core down, `Core unreachable — retrying.`

### Situation board

Four sections: the newest `portfolio_status` assessment (healthy, warning, critical and exhausted counts), recent `quality_breach` verdicts, the newest evaluation of each [judgment SLO](../concepts/judgment-slos.md) threshold (up to 500 read per refresh; not-evaluable and stale ones are listed with their reason, never hidden), and the queue size by priority. On an empty core:

```
# Situation board

## Portfolio
- Waiting for portfolio data.

## Recent quality breaches
- No recent quality breaches.

## Judgment thresholds
- No threshold evaluations yet.

## Active queue
- No active cases.
```

### Case detail

Two panes. On the left, the case id and the operator notes: type a note and press `enter` to post it to core as an `operator_note` verdict. On the right, the paging brief, built from the case's verdict chain with no model call: severity, summary, likely cause, blast radius and recommended action, filling in as respond's triage, correlation and remediation verdicts arrive.

```
Case Context
ID: case-1
Reasoning
(no notes yet)
<input: Add a note (Enter to submit)…>
Severity: unknown — checkout-api
Status: minimal (awaiting: triage, correlation, remediation)
What's happening: error budget burn
Likely cause: Awaiting triage…
```

### Post-incident review

A timeline of the case's verdicts, what worked and what to improve (from each verdict's outcome in effect), and each verdict's confidence against its outcome. Marked `DRAFT` until the case is resolved.

## Reject and approve

Both act on the same thing: the newest verdict respond produced on an open case, when it is a `remediation` verdict that proposes an action and is still pending. Otherwise the key shows why not, for example `Respond has not acted on this case yet.` or `The remediation proposal is no longer open`.

### Reject (`x`)

The dialog reads `Nothing is executed. The proposal is overridden and the case is closed.` On `enter`, bench makes two calls to core:

1. `POST /verdicts/{remediation id}/override` with `corrected_action: "reject"`, `original_action` the proposed action, `reviewer` you (as [recorded](#who-core-says-you-are)), `reason` your text, `source_system: "nthlayer-bench"` and the proposal's confidence. Core writes the child `override-<remediation id>` (see [Outcomes and overrides](../concepts/outcomes.md)).
2. `PUT /cases/{case id}/resolve` naming that child as `resolution_id`.

Bench writes no verdict of its own. From the run above, after rejecting `case-1` with the reason "correlated deploy was a config no-op":

```
TOAST [information] : Proposal rejected and case closed. Nothing was executed.
```

```
$ curl -s http://127.0.0.1:18431/cases/case-1
{"id":"case-1",...,"state":"resolved",...,"resolution_id":"override-remediation-1"}
```

```
"id": "override-remediation-1",
"type": "outcome_resolution",
"outcome": {
  "status": "overridden",
  "override": {
    "by": "2bd806c97f0e00af1a1fc3328fa763a9269723c8db8fac4f93af71db186d6e90",
    "action": "reject",
    "reasoning": "correlated deploy was a config no-op",
    "original_action": "rollback",
    "confidence_at_decision": 0.8,
    "source_system": "nthlayer-bench"
  },
  ...
"relations": [{"kind": "reverses", "id": "remediation-1", ...}, {"kind": "outcome_of", "id": "remediation-1", ...}]
```

If core does not confirm the override, or the resolve fails after it, the toast says to press `x` again; bench then replays the same body, which core accepts as an identical override. If someone else already overrode the proposal, core answers 409 and the case is left open.

### Approve (`a`)

On `enter`, bench posts one verdict with `POST /verdicts`: id `approval-<remediation id>`, type `approval`, `parent_ids` the remediation verdict, `judgment.action: "approve"`, producer `nthlayer-bench`, and you as `metadata.custom.reviewer`. It is not an override, because core counts every override as a reversal. The case stays open.

```
TOAST [information] : Proposal approved. Nothing runs from the Bench. Respond runs it only if its approved-actions switch is on; otherwise the proposal keeps waiting and can still be rejected.
```

```
"id": "approval-remediation-2",
"type": "approval",
"parent_ids": ["remediation-2"],
"producer": {"system": "nthlayer-bench", "instance": "operator", ...},
"judgment": {"action": "approve", "confidence": 1.0, ...},
"metadata": {..., "custom": {"reviewer": "2bd806c9...", "proposed_action": "scale_up", "target": "checkout-api", "case_id": "case-2"}},
```

Core stores an approval only from a principal with the `operator` role, and stamps it with that principal as `recorded_by`. That stamp is who respond records as the approver. So when core runs with a tokens file, start bench with an operator token:

```bash
NTHLAYER_CORE_TOKEN=<operator token> nthlayer-bench --core-url http://localhost:8000
```

With a `writer` token instead, `a` sends nothing:

```
TOAST [warning] : Core knows you as ci-bot, whose roles do not allow you to approve: it takes the operator role. Nothing was sent.
```

What happens next is respond's. It runs the action only when `RESPOND_APPROVED_ACTIONS` is on (off by default, and not for production yet). It resolves the case only when the action ran and its verify check passed; otherwise it escalates, and the case stays in the queue for you with the reason in respond's newest verdict. A reject that lands before the run starts still wins. See [What counts as success](workers.md#what-counts-as-success). Because the id is fixed per proposal, a second approval (a retry, or another operator) gets 409 from core and writes nothing.

## Talking to core

| Calls | For |
|---|---|
| `GET /cases`, `GET /cases/{id}` | the queue, case detail |
| `GET /verdicts/{id}`, `GET /verdicts/{id}/descendants` | the brief, notes, review, reject and approve |
| `GET /verdicts?type=quality_breach`, `GET /assessments` | situation board, breach toasts |
| `GET /health` | connection check |
| `GET /whoami` | who you are, and what your token's roles allow |
| `POST /verdicts` | operator notes, approvals |
| `POST /verdicts/{id}/override`, `PUT /cases/{id}/resolve` | reject |

A toast appears on any screen for each new `quality_breach` verdict of severity `high` (orange) or `critical` (red). The first poll only records what is already there, so opening bench does not replay old breaches.

A note typed while core is unreachable is queued in memory and retried every 5 seconds; a 409 on replay means it already landed.

## Health and logs

Each panel shows its own error inline (`Core unreachable — retrying.`) and recovers on the next poll. Every reject and approve attempt is logged as one line (`remediation_reject case_id=... outcome=...`, `remediation_approve ...`) through Python logging; bench does not configure logging itself.

## Limits

- **Case actions do not take the case lease**, so two operators can act on one case at once (opensrm-o6c5).
- **The note queue is in memory**: notes still queued when you quit are lost (opensrm-09d3).
- **Approve runs nothing** unless respond's `RESPOND_APPROVED_ACTIONS` is on, and every packaged action is still a stub, so with it on an approval escalates. See [Workers](workers.md#respond-proposes-you-approve).

## Sources

- nthlayer-bench: `src/nthlayer_bench/cli.py` (flags, `--case-id` guard), `src/nthlayer_bench/sre/operator_identity.py` (operator name, env, hashing, refusal)
- nthlayer-bench: `src/nthlayer_bench/sre/operator_check.py` (`check_operator`, `decision_refusal`, `refusal_message`), `src/nthlayer_bench/app.py` (`operator_checked`: the header's operator)
- nthlayer-bench: `src/nthlayer_bench/app.py:35-39` (poll cadences), `:45-48` (toast colours), `ConnectionState`, `ConnectionStatus` (states, backoff), `BenchApp` (`q` quit, header text and colours, queue pushed on mount, `--case-id`, timers)
- nthlayer-bench: `src/nthlayer_bench/screens/case_bench.py:28-30`, `screens/situation_board.py:23-26`, `screens/case_detail.py:1-15`, `:76-82` (keys), `:161-333` (reject and approve flows, retries), `screens/case_review.py:22-25`, `screens/reject_proposal.py:22`, `:41-62`, `screens/approve_proposal.py:22`, `:41-64`
- nthlayer-bench: `src/nthlayer_bench/widgets/case_bench.py` (`_show_rows`: 5 s refresh, cursor kept), `widgets/situation_board.py:31`, `widgets/case_brief.py:29-40`, `widgets/reasoning_capture.py:1-10`, `:104`
- nthlayer-bench: `src/nthlayer_bench/sre/case_bench.py:1-11`, `:31`, `:73-87`; `sre/situation_board.py:1-21`, `:55`, `:153`, `:219`; `sre/brief.py:1-25`; `sre/post_incident.py:1-16`; `sre/escalation.py:1-27`, `:48`; `sre/write_queue.py:1-27`
- nthlayer-bench: `src/nthlayer_bench/sre/remediation_proposal.py:28-33` (`nthlayer-respond`, `nthlayer-bench`), `respond_proposal`; `sre/remediation_reject.py:1-29`, `:169-198` (override body), `:238-265` (override then resolve), `:320-352` (messages, retryable); `sre/remediation_approve.py:1-34`, `:79-80`, `:159-200` (approval verdict), `:223-234`, `:295-307`
- nthlayer-bench tests: `tests/test_screens_case_bench.py`, `tests/test_screens_case_detail.py`, `tests/test_screens_reject_proposal.py`, `tests/test_screens_approve_proposal.py`, `tests/test_sre_remediation_reject.py`, `tests/test_sre_remediation_approve.py`, `tests/test_sre_operator_identity.py`, `tests/test_app.py`, `tests/test_cli.py`
- nthlayer-common: `src/nthlayer_common/api_client.py:192` (`submit_verdict`), `:245-272` (`apply_override`), `:373` (`resolve_case`)
- nthlayer-core: `src/nthlayer_core/server.py:481-515` (override child), `:559-646` (`POST /verdicts/{id}/override`)
- nthlayer-workers: `src/nthlayer_workers/respond/approval.py` (`read_decision`), `src/nthlayer_workers/respond/worker.py:144` (`RESPOND_APPROVED_ACTIONS`), `:970-1074` (`_run_approved`)
- Real output: published nthlayer-bench 1.12.1 and nthlayer-core 4.6.1, run 2026-12-20
- Who core says you are, and the refusals: published nthlayer-bench 1.16.0 against published nthlayer-core 5.7.0, with and without a tokens file, driven headlessly, run 2026-12-29
- Header and cursor: published nthlayer-bench 1.12.5 against published nthlayer-core 5.6.5, driven headlessly with a case added while it ran and core then stopped, run 2026-12-27
- Beads: opensrm-o6c5, opensrm-09d3, opensrm-hz6y, opensrm-b0pd0
