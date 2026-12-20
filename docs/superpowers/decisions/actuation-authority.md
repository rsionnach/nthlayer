# Decision: who may approve actuation, and what makes an action succeed

**Status:** DECIDED 2026-12-20 (Rob accepted D2 of the architecture review).
The specific rules below were chosen while writing this doc; Rob may revise
them before the beads start.

**Context:** respond proposes remediations and, when
`RESPOND_APPROVED_ACTIONS` is on (default off), runs an approved one through
the safe-actions registry. The review (workers #2, #3, #9, #14) found that
any producer's `approval` child approves, since core has no auth
(`respond/approval.py:46-47,112-117`); that an action run is treated as done
when the webhook call returned, ignoring whether verification passed
(`respond/worker.py:915-942`); that the one packaged binding, rollback, posts
`{{previous_revision}}` literally because nothing supplies it, and its verify
query can never pass (`registry/safe-actions.yaml:30-44`,
`webhook.py:287-288`); and that a non-idempotent POST is retried. Together
these mean an unverified caller can trigger a change that does nothing, and
the incident still closes as fixed.

## Decision

1. **Only an authenticated operator approves.** An approval counts only if
   core recorded it from a principal with the `operator` role
   (`recorded_by`, per the authentication decision). Core refuses an
   `approval` record from any other role with 403; respond checks the
   core-stamped principal, never a field in the body. Until the
   authentication work lands, the runtime docs say the switch is not for
   production use.
2. **Success means verified.** An action run succeeds only when the dispatch
   succeeded **and** its verify check passed. A verify that failed, could not
   run, or returned no data escalates: the incident stays open and the case
   goes back to an operator with the reason. Nothing is resolved or recorded
   as a confirmed outcome on dispatch alone.
3. **Refuse what cannot be rendered.** Dispatch is refused when any
   `{{variable}}` in the binding is left unrendered or a required variable is
   missing; path variables are URL-encoded and PromQL label values escaped.
   The packaged rollback binding either receives `previous_revision` from the
   change record or is removed until it can.
4. **Verify queries are boolean.** Verify checks compare with PromQL `bool`
   (or test for a non-empty result), so a passing check can pass.
5. **At most once for non-idempotent calls.** Every dispatch sends an
   `Idempotency-Key` (the approval id), and `attempts` defaults to 1 for
   methods that are not idempotent.

## Canonical alternatives

- **Move authorization and execution into core now** (the v2 authorise and
  executor with Regorus and Biscuit). The end state, and this decision is
  shaped to fit it: the operator principal and the verify-before-success rule
  carry over. Not now, for the reasons in the authentication decision.
- **Trust the dispatch result** and treat verification as advisory.
  Rejected: an action that returns 200 and changes nothing is the case
  verification exists for.
- **Two-person approval** for every action. A policy choice for v2; one
  authenticated operator is the floor this decision sets.

## What's routed to no-ops

- `RESPOND_APPROVED_ACTIONS` stays default off, and its docs keep saying it is
  not production-ready until both this and the authentication epic land.
- A configurable safe-actions file path (review workers #9) is not decided
  here.

## When the decision unwinds

When v2's authorise module moves approval and execution into core, these rules
move with it; the verify-before-success rule becomes core's executor
contract.

## Cross-references

- Epic opensrm-t3xa: core approval role opensrm-mleh, workers verified
  success opensrm-7vt9, workers operator-only approvals opensrm-95ni,
  front-door docs opensrm-7oyj.
- Depends on `docs/superpowers/decisions/authentication-and-identity.md` for
  rule 1; rules 2 to 5 do not wait for it.
- Review: workers #2, #3, #9, #14; bench #2.
- Pages: `docs-site/runtime/workers.md`, `docs-site/runtime/bench.md`.
