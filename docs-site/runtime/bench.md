---
sources:
  symbol:
    - nthlayer-bench/src/nthlayer_bench/cli.py::main
    - nthlayer-bench/src/nthlayer_bench/widgets/polling.py::REFRESH_SECONDS
    - nthlayer-bench/src/nthlayer_bench/widgets/track_record.py::TRACK_RECORD_REFRESH_SECONDS
    - nthlayer-bench/src/nthlayer_bench/sre/track_record.py::CONFIDENT
    - nthlayer-bench/src/nthlayer_bench/sre/brief.py::status_line
    - nthlayer-bench/src/nthlayer_bench/sre/case_context.py::render_context
    - nthlayer-bench/src/nthlayer_bench/sre/decision_lease.py::LEASE_SECONDS
    - nthlayer-bench/src/nthlayer_bench/sre/note_store.py::DEFAULT_KEEP_DAYS
    - nthlayer-bench/src/nthlayer_bench/sre/drafts.py::DraftStore
    - nthlayer-bench/src/nthlayer_bench/sre/remediation_reject.py::OUTCOME_MESSAGES
    - nthlayer-bench/src/nthlayer_bench/sre/remediation_approve.py::build_approval_verdict
    - nthlayer-bench/src/nthlayer_bench/sre/operator_check.py::check_operator
  env:
    - nthlayer-bench:NTHLAYER_OPERATOR
    - nthlayer-common:NTHLAYER_CORE_TOKEN
  command:
    - nthlayer-bench:nthlayer-bench --core-url --case-id --operator --plaintext-operator --keep-notes
---

# Bench

`nthlayer-bench` is the operator's terminal UI, built on [Textual](https://textual.textualize.io/). It shows the queue of open cases, a situation board, a track record of what became of respond's proposals, and for each case a paging brief, the operator's notes and a post-incident review. From a case you can reject (`x`) or approve (`a`) the remediation that respond proposed. Bench talks only to [core](core.md), over its HTTP API. It never opens the store, never calls workers or a model, and never runs an action itself: a reject is recorded as an override, an approval as a verdict that respond reads.

## Install and start

Bench needs a running core (`nthlayer-core serve`); see [Core](core.md) or [Run the stack locally](../getting-started/run-locally.md).

```bash
pip install nthlayer-bench
nthlayer-bench --core-url http://localhost:8000 --operator alice
```

Or with no install:

```bash
uvx --from nthlayer-bench==1.18.0 nthlayer-bench --core-url http://127.0.0.1:18431 --operator alice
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
| `--keep-notes DAYS` | `7` | How long a note core did not take is kept on this machine, 1 to 3650 days. See [Notes core did not take](#notes-core-did-not-take). |
| `NTHLAYER_CORE_TOKEN` | unset | The token Bench sends to a core that runs with a tokens file. Read when Bench starts. |
| `XDG_STATE_HOME` | `~/.local/state` | Where notes core did not take are kept, under `nthlayer-bench/`. |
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

The panel you are looking at reads core every 5 seconds (the track record every 30). One that another screen covers does not read; it catches up as soon as you come back to it. Breach alerts, the connection check and the sending of kept notes go on whichever screen is open. Textual's own keys also work (arrows, `tab`, `ctrl+p` for the command palette, `ctrl+q` to quit).

| Screen | Reached by | Keys |
|---|---|---|
| Case queue (home) | launch | `up`/`down` to move, `enter` to open a case, `s` situation board, `t` track record, `q` quit |
| Situation board | `s` from the queue | `escape` or `q` back |
| Track record | `t` from the queue | `r` next range, `enter` to open the case of a rejected proposal, `escape` or `q` back |
| Case detail | `enter` on a case, or `--case-id` | `x` reject proposal, `a` approve proposal, `r` review, `escape` or `q` back |
| Reject or approve dialog | `x` or `a` | type an optional reason, `enter` to confirm, `escape` to cancel (nothing is written) |
| Post-incident review | `r` from case detail | `escape` or `q` back |

The screen text below was captured from published bench 1.18.0 against published core 5.7.2 and workers 9.1.2, driven headlessly with Textual's test driver. The breaches were posted to core by hand and respond's agents gave canned answers (`NTHLAYER_LLM_STUB`), hence the word "Stub" and the target `fraud-detect` whatever the case. Long case ids are shortened in the queue.

### Case queue

Open cases (`GET /cases?state=pending`), grouped under `P0` to `P3` (anything else under `Other`), oldest first within a group:

```
Active cases
P0: 3
 P0
  case-INC-CHECKOUT-API-68fc...  checkout-api  [pending]  age=1m — Stub correlation summa
  case-INC-FRAUD-DETECT-0e91...  fraud-detect  [pending]  age=1m — Stub correlation summa
  case-INC-CHECKOUT-API-CANARY-c742...  checkout-api-canary  [pending]  age=0m — Correlat
```

The `P` here is the case's priority, which core sets when the case opens, from the environment. A case's brief starts with a `P` of its own: the severity respond's triage gave it.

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

### Track record

What became of respond's proposals over the last 24 hours, the last 7 days or all time: how many were approved, rejected and still waiting, in total and by action. Below them are the proposals that respond was confident in (0.70 or above) and a person rejected.

```
Track record   last 24 h   2 proposals
Approved 1   Rejected 1   Waiting 0
By action   proposed  approved  rejected  waiting
  rollback         2         1         1        0
Confident and rejected (1), at 0.70 or above. Enter opens the case.
fraud-detect   rollback at 0.70   rejected 2026-12-31 09:47 UTC
```

A proposal whose outcome was settled in another way is counted under `Settled otherwise`. When a simulator made some of the decisions, a line says how many. When core holds more than the screen reads (5,000 verdicts of a kind), it says from when it counts.

### Case detail

Two panes. On the left, the case id and the operator notes: type a note and press `enter` to post it to core as an `operator_note` verdict. On the right, the paging brief, built from the case's verdict chain with no model call: severity, summary, likely cause, blast radius and recommended action, filling in as respond's verdicts arrive. Here respond has proposed an action:

```
P2: fraud-detect
What's happening: Stub triage: severity 2 from canned LLM.
Likely cause: Stub investigation reasoning. (confidence: 0.80)
Blast radius: fraud-detect
Recommended: rollback on fraud-detect

Context
  Runbook  https://wiki.example.com/runbooks/fraud-detect  (manifest: ownership.runbook)
  Documentation  https://wiki.example.com/services/fraud-detect  (manifest: ownership.documentation)
  Changes  none in the 30 minutes before the breach
```

`Context` is what the service's manifest says to look at: its runbook, its documentation, and the query of each breached SLO that has one, each with the manifest field it came from. The last line counts the changes correlate found before the breach. The block comes from the correlation snapshot that opened the incident, and is left out when the manifest gives nothing to show.

Until there is a proposal, a status line says how far respond has come and which agents it waits for, for example `Status: triage_complete (awaiting: investigation, remediation)`. When an agent failed, the line names it, and the brief asks for a person:

```
Severity: unknown — checkout-api-canary
Status: triage failed
What's happening: reversal_rate breach on checkout-api-canary: 0.081 vs target 0.05
Likely cause: not known
Recommended: manual intervention required
```

After respond has acted on an approved proposal, `Approval result:` takes the place of `Recommended:` and says in respond's words what became of the action.

### Post-incident review

A timeline of the case's verdicts, what worked and what to improve (from each verdict's outcome in effect), and each verdict's confidence against its outcome. Marked `DRAFT` until the case is resolved.

## Reject and approve

Both act on the same thing: the newest verdict respond produced on an open case, when it is a `remediation` verdict that proposes an action and is still pending. Otherwise the key shows why not, for example `Respond has not acted on this case yet.` or `The remediation proposal is no longer open`.

### Reject (`x`)

The dialog reads `The proposal is overridden and the case is closed. Nothing is executed.` On `enter`, bench checks that it is [the only one deciding](#one-decision-on-a-case-at-a-time), then writes to core twice:

1. `POST /verdicts/{remediation id}/override` with `corrected_action: "reject"`, `original_action` the proposed action, `reviewer` you (as [recorded](#who-core-says-you-are)), `reason` your text, `source_system: "nthlayer-bench"` and the proposal's confidence. Core writes the child `override-<remediation id>` (see [Outcomes and overrides](../concepts/outcomes.md)).
2. `PUT /cases/{case id}/resolve` naming that child as `resolution_id`.

Bench writes no verdict of its own. After rejecting a case with the reason "correlated deploy was a config no-op":

```
TOAST [information] : Proposal rejected and case closed.
```

```
$ curl -s http://127.0.0.1:18431/cases/case-INC-FRAUD-DETECT-0e9160dd230d58ba
{"id":"case-INC-FRAUD-DETECT-0e9160dd230d58ba",...,"state":"resolved",...,"resolution_id":"override-vrd-bc55e98249a8faad",...}
```

```
"id": "override-vrd-bc55e98249a8faad",
"type": "outcome_resolution",
"outcome": {
  "status": "overridden",
  "override": {
    "by": "2bd806c97f0e00af1a1fc3328fa763a9269723c8db8fac4f93af71db186d6e90",
    "action": "reject",
    "reasoning": "correlated deploy was a config no-op",
    "original_action": "rollback",
    "confidence_at_decision": 0.7,
    "source_system": "nthlayer-bench",
    ...
"relations": [{"kind": "reverses", "id": "vrd-bc55e98249a8faad", ...}, {"kind": "outcome_of", "id": "vrd-bc55e98249a8faad", ...}]
```

If core does not confirm the override, or the resolve fails after it, the toast says to press `x` again; bench then replays the same body, which core accepts as an identical override. If someone else already overrode the proposal, core answers 409 and the case is left open.

### Approve (`a`)

On `enter`, after the same check, bench posts one verdict with `POST /verdicts`: id `approval-<remediation id>`, type `approval`, `parent_ids` the remediation verdict, `judgment.action: "approve"`, producer `nthlayer-bench`, and you as `metadata.custom.reviewer`. It is not an override, because core counts every override as a reversal. The case stays open.

```
TOAST [information] : Proposal approved. Nothing runs from the Bench. Respond runs it only if its approved-actions switch is on; otherwise the proposal keeps waiting and can still be rejected.
```

```
"id": "approval-vrd-454cd2f65b221591",
"type": "approval",
"parent_ids": ["vrd-454cd2f65b221591"],
"producer": {"system": "nthlayer-bench", "instance": "operator", ...},
"judgment": {"action": "approve", "confidence": 1.0, ...},
"metadata": {..., "custom": {"reviewer": "2bd806c9...", "proposed_action": "rollback", "target": "fraud-detect", "case_id": "case-INC-CHECKOUT-API-68fc0f014246bda6"}},
```

Core stores an approval only from a principal with the `operator` role, and stamps it with that principal as `recorded_by`. That stamp is who respond records as the approver. So when core runs with a tokens file, start bench with an operator token:

```bash
NTHLAYER_CORE_TOKEN=<operator token> nthlayer-bench --core-url http://localhost:8000
```

With a `writer` token instead, `a` sends nothing:

```
TOAST [warning] : Core knows you as ci-bot, whose roles do not allow you to approve: it takes the operator role. Nothing was sent.
```

What happens next is respond's. It runs the action only when `RESPOND_APPROVED_ACTIONS` is on (off by default, and not for production yet). It resolves the case only when the action ran and its verify check passed; otherwise it escalates, and the case stays in the queue for you with the reason in respond's newest verdict. A reject that lands before the run starts still wins. See [What counts as success](workers.md#what-counts-as-success). A second approval, by a retry or another operator, writes nothing: bench sees the first one when it checks the case, and core would answer 409, because the id is fixed per proposal.

### One decision on a case at a time

Before it writes either decision, bench takes a short lease on the case in core and reads the case again. So when two operators act on one case, the second one's decision is not sent, and the toast says why:

| Toast | What happened |
|---|---|
| `Someone else is deciding on this case right now, so yours was not sent.` | Another bench holds the lease. Press the key again. |
| `The case changed while you were deciding, so nothing was sent.` | Someone decided, or respond made another proposal, after you opened the dialog. The toast goes on to say which. |
| `The proposal was already approved; nothing new was written.` | You approved what someone approved after you opened the dialog. |
| `Could not check the case before deciding, so nothing was sent.` | Core did not answer in time. Press the key again. |

You can still reject a proposal that someone has approved: press `x` again. The lease is released as soon as the decision is written. It is not held while a dialog is open. Core before 5.3.0 has no such leases; bench then only reads the case again.

## Notes core did not take

A note is never lost silently. What happens to it depends on why core did not take it:

- **Core could not be reached.** The note is kept in a file and sent when core answers, by this bench or by the next one you start with the same core URL and operator. The case shows `Pending submission: 1`. After a restart a toast says how many are waiting: `From an earlier run, sent once core answers: 1.` The note keeps its id, so core stores it once. If core is back but refuses it (your token was changed, say), it is not given back to you: it stays pending, and bench tries again until core takes it or the note is too old.
- **Core refused it when you pressed `enter`** (your token may only read, or core does not know it), or the case had not been read yet. The note is given back to you: it stays in the input, and is there again when you next open the case, also after a restart. It is sent only when you press `enter`. Empty the input to discard it.

Both are kept for 7 days (`--keep-notes`). After that they are deleted the next time bench starts with the same core URL and operator, and a toast says so. Notes for another core or name stay on disk until you use bench with those again, or delete the files yourself. The files are plain text that only your account can read, under `~/.local/state/nthlayer-bench/` (`notes/` and `drafts/`). Text you typed but never submitted is not kept when you leave the case.

Decisions are never kept to send later: a reject or an approval either reaches core or tells you that it did not.

## Talking to core

| Calls | For |
|---|---|
| `GET /cases`, `GET /cases/{id}` | the queue, case detail |
| `GET /verdicts/{id}`, `GET /verdicts/{id}/descendants` | the brief, notes, review, reject and approve |
| `GET /verdicts` | breach toasts, situation board, track record |
| `GET /assessments` | situation board, a case's context |
| `GET /health` | connection check |
| `GET /whoami` | who you are, and what your token's roles allow |
| `POST /verdicts` | operator notes, approvals |
| `POST /leases/{name}`, `DELETE /leases/{name}` | one decision on a case at a time |
| `POST /verdicts/{id}/override`, `PUT /cases/{id}/resolve` | reject |

A toast appears on any screen for each new `quality_breach` verdict of severity `high` (orange) or `critical` (red). The first poll only records what is already there, so opening bench does not replay old breaches.

## Health and logs

Each panel shows its own error inline (`Core unreachable — retrying.`) and recovers on the next poll. Every reject and approve attempt is logged as one line (`remediation_reject case_id=... outcome=...`, `remediation_approve ...`) through Python logging; bench does not configure logging itself.

## Limits

- **A bench that stops in the middle of a decision** can keep others from deciding on that case for up to 6 minutes, until its lease runs out.
- **Approve runs nothing** unless respond's `RESPOND_APPROVED_ACTIONS` is on, and every packaged action is still a stub, so with it on an approval escalates. See [Workers](workers.md#respond-proposes-you-approve).

## Sources

Read in nthlayer-bench 1.18.0, under `src/nthlayer_bench/`, unless another version is named:

- `cli.py` (flags, `--case-id` guard), `sre/operator_identity.py` (operator name, env, hashing, refusal, simulators), `sre/operator_check.py` (`check_operator`, `decision_refusal`, `refusal_message`)
- `app.py`: `ConnectionState`, `ConnectionStatus` (states, backoff), `BenchApp` (header, `q`, `--case-id`, timers, toast colors, start-up toasts for kept notes)
- `screens/`: each screen's `BINDINGS` (keys), `case_detail.py` (reject and approve flows), `reject_proposal.py` and `approve_proposal.py` (dialogs), `track_record.py` (opens a rejected proposal's case)
- `widgets/polling.py` (`REFRESH_SECONDS`; a covered panel does not read), `widgets/case_bench.py` (cursor kept), `widgets/case_brief.py`, `widgets/reasoning_capture.py`, `widgets/track_record.py` (30 s)
- `sre/brief.py` (`status_line`, `TAKE_OVER`), `sre/case_context.py`, `sre/track_record.py` (`Range`, `CONFIDENT`, `PAGE`, `MAX_PAGES`), `sre/situation_board.py`, `sre/post_incident.py`, `sre/escalation.py`
- `sre/note_store.py`, `sre/write_queue.py`, `sre/drafts.py` (kept notes); `sre/decision_lease.py` (`decide_once`, `LEASE_SECONDS`); decision `docs/superpowers/decisions/bench-decision-lease.md`
- `sre/remediation_proposal.py`, `sre/remediation_reject.py` (`build_reject_override`, `OUTCOME_MESSAGES`, `INELIGIBLE_MESSAGES`), `sre/remediation_approve.py` (`build_approval_verdict`)
- nthlayer-common: `src/nthlayer_common/api_client.py` (`submit_verdict`, `apply_override`, `resolve_case`, `acquire_named_lease`)
- nthlayer-core: `src/nthlayer_core/server.py` (`POST /verdicts/{id}/override` and the override child)
- nthlayer-workers: `src/nthlayer_workers/respond/approval.py` (`read_decision`), `src/nthlayer_workers/respond/worker.py` (`RESPOND_APPROVED_ACTIONS`, `_run_approved`), `src/nthlayer_workers/correlate/context.py` (the context items)
- Screens, the reject and approve toasts and what core stored for them, a failed agent and a note kept over a restart: published nthlayer-bench 1.18.0, nthlayer-core 5.7.2 and nthlayer-workers 9.1.2, driven headlessly, run 2026-12-31. The failed agent is a second workers process whose model could not be reached
- Who core says you are, and the refusals: published nthlayer-bench 1.16.0 against published nthlayer-core 5.7.0, with and without a tokens file, driven headlessly, run 2026-12-29; bench 1.18.0 has the same text
- Beads: opensrm-hz6y, opensrm-b0pd0, opensrm-zmc8m
