# Architecture review of the NthLayer components, 2026-12-20

**Scope:** nthlayer-core 4.6.1, nthlayer-workers 5.7.1, nthlayer-common 6.0.0,
nthlayer-generate 5.0.14, nthlayer-bench 1.12.1, nthlayer-override-adapter
0.4.2, each judged against named industry practice. Asked for by Rob after the
docs restructure (opensrm-wwfc.2) found that workers runs as one serial timer
loop.

**Method:** one reviewer per component (bench and the adapter shared one),
read-only against each member's main checkout, running only the published
packages, with servers on loopback ports and data in scratch directories. Each
finding cites file:line and says whether it was verified by running or read in
source. Reviewers were told to judge proportionately for an early,
single-node system, and to say when the simpler choice is right at this stage.
The per-component reports are in
[`2026-12-20-architecture-review/`](2026-12-20-architecture-review/); this
document is the synthesis. The lead session re-checked the two most severe
workers claims in source (the gate's approve-by-default branch and the
unrendered rollback template) before writing it.

**Totals:** 18 high, 43 medium, 29 low.

| component | high | medium | low | report |
|---|---|---|---|---|
| core | 2 | 11 | 5 | [core.md](2026-12-20-architecture-review/core.md) |
| common | 3 | 7 | 7 | [common.md](2026-12-20-architecture-review/common.md) |
| generate | 4 | 10 | 4 | [generate.md](2026-12-20-architecture-review/generate.md) |
| workers | 5 | 6 | 3 | [workers.md](2026-12-20-architecture-review/workers.md) |
| bench | 1 | 4 | 6 | [bench.md](2026-12-20-architecture-review/bench.md) |
| override adapter | 3 | 5 | 4 | [override-adapter.md](2026-12-20-architecture-review/override-adapter.md) |

## Verdict

The storage and decision-record design is sound and should be kept. The
weaknesses are at the edges: what each component accepts, what it reports as
success, and how it behaves when a neighbour is slow, down or hostile. Most
high findings are the same few patterns repeated across components, so they
are best fixed as a handful of cross-cutting decisions, not 90 separate
patches.

## Sound, keep

- **core:** one writer, SQLite in WAL with `BEGIN IMMEDIATE`; verdicts
  immutable, with outcomes and overrides as child verdicts (an append-only
  record); `/changes` is the model route: canonical UTC time at the boundary,
  200 for an identical repeat, 409 for a conflicting one, bounded paging.
- **workers:** the runner's crash recovery (write-ahead markers, bounded
  shutdown) and respond's approval flow, with a fail-closed webhook allowlist
  and actuation off by default.
- **common:** the manifest loader's shape checks, the verdict timestamp and
  relation checks, the LLM key guard.
- **generate:** one parse through common, a small handler registry, strict
  goldens, pinned promtool rule tests.
- **bench:** operator writes use fixed ids, identical replays, a per-case
  in-flight claim, a modal confirm, and a reject that resumes from core's
  state.
- **override adapter:** a clear privacy boundary (reviewer hashed by default)
  and honest per-decision binding results.

## Cross-cutting patterns

1. **Failure reported as success (fail open).** The most serious pattern, and
   in every component: the deploy gate approves with no or stale evidence; an
   approved safe action that did nothing still resolves the incident; generate
   exits 0 for empty, partial or skipped output and compiles different
   artifacts when Prometheus is unreachable; the adapter replies 201 when core
   refused; the workers heartbeat says healthy while every cycle crashes.
2. **Unvalidated input at the boundary.** core stores timestamps as sent and
   compares them as text (a lease granted twice, a freeze hidden), accepts
   `created_at: "banana"`; common drops a misspelled manifest block silently;
   bench crashes on a case id Textual cannot use; the adapter turns bad input
   into 500s and reads `"false"` as true for plaintext reviewers.
3. **Delivery semantics are undefined.** common retries non-idempotent POSTs
   and core answers an identical retry with 409, so a landed write reads as
   failed; the adapter is best-effort with no retry or store; redelivered
   webhooks produce a false failure and a second reversal.
4. **No authentication or identity.** core, the adapter and the actuation
   approval accept any caller; bench's operator is a self-asserted flag
   defaulting to `operator`.
5. **Not observable.** core and workers expose no `/metrics`; workers'
   `errors_total` counters are never exposed; health is liveness only.
6. **Releases prove import, not function.** generate's smoke test runs only
   `--help` (how opensrm-ekx5 shipped); CI's `apply --lint` passes without
   pint; common has cut five majors in four months with no public-API check.

## High findings

| component | finding | report |
|---|---|---|
| workers | Deploy gate approves (exit 0) for a typo'd service, a service never observed, or an 80-day-old reading | workers #1 |
| workers | An approved safe action resolves the incident on `success` and ignores `verified`; the packaged rollback posts `{{previous_revision}}` literally and its verify check can never pass | workers #2 |
| workers | Any core client can approve an actuation | workers #3 |
| workers | No `/metrics`; heartbeat healthy while every cycle crashes | workers #4 |
| workers | A `restore_state` that raises lets partial state overwrite core's copy (can undo the autonomy ratchet) | workers #5 |
| core | Lease and freeze times compared as text: a non-UTC offset grants a lease twice and hides an active freeze | core #1 |
| core | `POST /verdicts` accepts invalid `id`/`created_at`; bad query bounds filter by text silently | core #2 |
| common | CoreAPIClient retries POSTs: a landed write reads as failed (409) | common #1 |
| common | CoreAPIClient "never raises" but `RemoteProtocolError`/`ReadError` escape | common #2 |
| common | A misspelled manifest block is dropped silently | common #3 |
| generate | Unreachable Prometheus changes compiled output (query-less panels), exit 0 | generate #1 |
| generate | `apply` drops SLO and judgment alerts that `generate-alerts` emits for the same manifest | generate #2 |
| generate | `success: true` and exit 0 for empty, partial or skipped results | generate #3 |
| generate | Wheel ships no YAML data; smoke test runs only `--help` (opensrm-ekx5) | generate #4 |
| bench | One case id with `.`, `:` or `/` crashes the TUI on every refresh | bench #1 |
| override adapter | 201 when core is down or refuses; nothing retried or stored, so the override is lost | adapter #1 |
| override adapter | No inbound auth or webhook signatures, binds 0.0.0.0; one forged POST rejects a pending remediation | adapter #2 |
| override adapter | `plaintext_reviewer: "false"` stores reviewer emails in plaintext | adapter #3 |

## Proposed decisions

The reviewers proposed 17 decisions; merged by pattern they are eleven. In the
order I would take them (safety first, then correctness, then operability):

| # | decision | from | repos |
|---|---|---|---|
| D1 | **Fail closed, everywhere it gates or reports.** The gate refuses without fresh evidence (with an explicit, logged operator override); a command's exit code reflects what it emitted or pushed; a relay never answers 2xx for an undelivered write | workers, generate, adapter | workers, generate, adapter |
| D2 | **Actuation authority and the meaning of success.** Who may approve (an authenticated operator identity), and an action succeeds only when its verify check passes; a failed verify reopens, never resolves | workers, bench | workers, core, bench |
| D3 | **Authentication and identity.** Inbound auth for core and the adapter (tokens; webhook signatures), loopback by default, operator identity for bench and approvals | adapter, bench, workers | core, adapter, bench, common |
| D4 | **Canonical time and boundary validation in core.** Every stored or compared timestamp goes through `utc_key` and naive or invalid values are refused, with a migration; ids and filters validated, 4xx not 5xx (extends opensrm-cb2h) | core | core |
| D5 | **Write idempotency contract.** Identical repeat = 200, conflicting = 409, store-wide (as `/changes`); the client retries only idempotent requests and never raises (overlaps opensrm-rmf9 under opensrm-emlf) | common, core | core, common |
| D6 | **Override delivery guarantee.** The adapter either stores and retries (outbox) or answers 5xx so the sender redelivers, with dedup on redelivery | adapter | adapter |
| D7 | **Manifest validation at the boundary.** Schema first (unknown keys are errors), then semantics, all errors reported (extends opensrm-xktw) | common | common, opensrm |
| D8 | **Health and metrics contract.** Liveness and readiness, `/metrics` with RED metrics for core and workers, a heartbeat that reflects cycle success (extends opensrm-inf4) | workers, core | core, workers |
| D9 | **generate's compiler boundary and output contract.** Compile is pure and offline; discovery and pushes are separate commands; `apply` validates, swaps outputs atomically and writes an outputs manifest | generate A, B, C | generate |
| D10 | **Who emits burn-rate alerts.** Today `apply` output alone deploys no paging alert (it lives only in the Sloth spec) | generate D | generate |
| D11 | **common's dependency weight.** LLM and PagerDuty libraries become extras (52 packages, 86 MB on every consumer today), with a public-API check in CI; a coordinated major | common | common and consumers |

D2 and D3 meet a plan already on record: the v2 column of the front door's
`CLAUDE.md` (v1.5 vs v2 table) moves authorization and execution into core
(Regorus, Biscuit). A ruling on D2/D3 should say whether it brings that
forward or bridges to it.

Already decided or proposed elsewhere: the workers scheduling model (PR #314,
epic opensrm-emlf). D5 and the lease fix in core #1 feed into it.

## Rulings

2026-12-20, Rob: **D1, D2 and D3 accepted.** Decision docs:
`docs/superpowers/decisions/fail-closed.md` (epic opensrm-7uwh),
`actuation-authority.md` (epic opensrm-t3xa) and
`authentication-and-identity.md` (epic opensrm-1knc, which bridges to the v2
authorise design with bearer tokens rather than bringing it forward). D4 to
D11 are not yet ruled on.

## Next step

Rob to rule on the decisions, D1 to D3 first. For each accepted one: a
decision doc in `docs/superpowers/decisions/` and an epic with per-repo
beads, shared repos (core, common) gated and released before consumers. The
findings below high in each report become beads under the matching epic, or
standalone beads where no decision covers them. Nothing is filed until Rob
rules.
