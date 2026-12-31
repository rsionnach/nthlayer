# One Bench decides on a case at a time

**Status:** Decided 2026-12-29 (`opensrm-o6c5`), nthlayer-bench. Taken in the
nthlayer-bench lane under "decide, don't block"; reversible, see the end.

## Decision

Two operators could act on one case at once: an approve from one Bench and a
reject from another both landed, each made without knowing of the other. (With
two Benches writing at the same moment to a real core, all 40 cases of 40 ended
with both.) Respond lets the reject win, but the record showed two decisions
and the approver had been told "approved".

The Bench now writes every approve and reject like this:

1. Take core's **named lease** `bench-decision-<case id>`
   (`POST /leases/{name}`) for up to 6 minutes. If another Bench has it, say so and
   send nothing.
2. **Read the case again.** If it no longer takes this decision (closed,
   rejected, a newer proposal, or approved since a reject was asked for), or it
   cannot be read, say so and send nothing.
3. Write, then release the lease, whether or not core confirmed the write.

The lease is held only for steps 2 and 3, about as long as four or five
requests. **It is not held while a dialog is open.**

A reject may still follow an approval, since respond lets it stop the action,
but only from an operator whose dialog said the proposal was approved.

## Alternatives rejected

**The case lease (`PUT /cases/{id}/lease`), as the Bench spec has it.** Core has
it for this purpose, and nothing uses it. It does not fit:

- it sets the case to `leased`, and the queue is `GET /cases?state=pending`, so
  a case being decided would vanish from everyone's queue; once such a lease
  expires, that filter still leaves the case out (`opensrm-r544r`);
- it expires by the caller's clock;
- its holder cannot renew it, so a retry would be refused by its own lease;
- anyone may release it, so a late release would free someone else's.

The named lease, made for the workers' modules, has none of these.

**A lease from opening the case, or the dialog, until the decision**, with
renewal every 2 minutes (`NTHLAYER-BENCH-v2.1.md` sections 4.4 and 10). It would
tell the second operator sooner. But an operator who opens a dialog and is
called away would keep everyone else from acting, in the middle of an
incident. Here the second operator learns of the first's decision on
confirming, and the reason they typed may go to waste. That is the cheaper
mistake.

**A conditional write in core** (refuse an override when an approval exists the
caller did not name). It is stronger: it would cover writers other than the
Bench. But it changes the contract of `POST /verdicts` and of the override for
one caller, and nothing but the Bench writes decisions today.

## What this does not cover

- A decision written by anything other than the Bench.
- A write that core did not confirm and takes only later, after the lease was
  released or ran out. Keeping the lease would close most of that gap, and
  would also stop everyone else from deciding during an outage. The lease is
  longer than the check and one write with all of the client's retries.
- A Bench that stops halfway through a write blocks decisions on that one case
  until its lease ends, at most 6 minutes.
- A core before 5.3.0 has no named leases. The Bench then makes the check
  without one.
- Showing who is looking at a case. The Bench spec's "leased by X" indicator is
  not built, and the case lease has no user.

## When this unwinds

- Another surface writes decisions (chat approvals, for example): it must take
  the same lease, or core must take over the check (the conditional write
  above), and the Bench's lease can then go.
- Operators ask to see who is working on a case: that is an indicator, not a
  lock, and need not change this.

To reverse it, have `screens/case_detail.py` call `approve` and
`reject_and_close` again, and delete `sre/decision_lease.py`.

## Cross-references

- nthlayer-bench `src/nthlayer_bench/sre/decision_lease.py`, `approve_once`,
  `reject_once`; `docs/architecture.md`, "`decision_lease`".
- nthlayer-core `POST /leases/{name}`; [workers-module-leases.md](workers-module-leases.md),
  the named lease's other user.
- Beads: `opensrm-o6c5` (this), `opensrm-r544r` (core's `state=pending` filter).

## Added 2026-12-31 (`opensrm-ej77t`)

Night Shift's simulated operator (`sim/simulated_operator.py`) now decides
through `approve_once` and `reject_once` too, so the Bench is no longer the only
writer of decisions, and this one takes the lease. Reversing the decision above
means moving it back to `approve` and `reject_and_close` as well.
