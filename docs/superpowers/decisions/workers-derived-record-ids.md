# Decision: worker record ids derived from their inputs

**Status:** DECIDED 2026-12-27 (opensrm-vsgd), taken under "decide, don't
block". Implements point 4 of `workers-event-triggered-reconcilers.md` and
goes before module leases (opensrm-6aww).

**Context:** incident, snapshot and respond's verdict ids end in random hex.
A standby that takes a module over mid-cycle repeats work whose state was
never saved, and random ids turn that repeat into a second incident.

Core accepts a repeat (200) only when the content is identical, and answers
409 `duplicate` when it is not. A rebuilt record has a new `created_at`, and a
model's second answer differs from its first, so a repeat after a takeover is
normally a 409. What a 409 means has to be decided per record.

## Decision

| Record | Id derived from | On a 409 |
|---|---|---|
| Incident, and so its case | service and the trigger: the first breach id, else the snapshot id | Already open: carry on with it (as the case path does today) |
| Correlation snapshot | service, environment and the first quality breach, else the first infrastructure breach, else the earliest event | Already stored: drop it (as today) |
| respond's agent verdicts | incident id, role, pipeline step, and the judgment's action | **Read the stored verdict and adopt it** (below) |
| respond's approval-result verdicts | approval id, else the remediation verdict id, and the result | Already recorded: carry on |

1. **The stored verdict wins.** When an agent's verdict id is taken, respond
   reads that verdict, puts its id in the chain, and continues from its
   judgment, not from the answer it just got. The verdict carries the agent's
   whole result in `metadata.custom.result` for this. One without a readable
   result becomes a degraded verdict, so a person takes over.
2. **What runs is what was approved.** respond runs the action it holds in
   memory (`_run_approved`), while the operator approves the stored
   remediation verdict. With derived ids those can differ after a takeover.
   respond therefore takes `proposed_action` and `target` from the stored
   verdict before running, and escalates without running anything when they
   are missing or differ from what it holds.
3. **If the stored verdict cannot be read,** the incident waits and tries
   again next cycle. It does not continue on the unstored answer.
4. **A remediation adopted this way always waits for a person,** including an
   action that needs no approval. The worker that stored it may have run it
   already, and nothing records which. One that proposes no action has nothing
   to approve and does not wait.
5. **Incident ids lose their timestamp** (`INC-<SERVICE>-<16 hex>`). The
   snapshot and fallback paths know different times for one breach, and must
   reach one id. The case carries `created_at`.

The step stands in for the chain position because investigation and
communication run at once, so their order in the chain varies. The action is
an input because a degraded verdict can follow the same step's normal one.

A window read again after a takeover may hold newer events. If its first
breach is new, the snapshot has a new id and core takes it. If not, it is
dropped with any later breach in it: respond's fallback opens an incident for
a quality breach, and observe reports an ongoing infrastructure breach every
cycle, so a later window has it. An infrastructure breach that starts and ends
inside such a window is lost.

## Not covered

- **Measure's breach and autonomy ids stay random.** A repeated evaluation is
  a new reading at a new time. Breaches of one service fall in one correlate
  window, so they still open one incident.
- **Running an approved action once across processes.** The execution-started
  marker is in `component_state`, where the last writer wins. Derived ids do
  not fix that. It belongs to opensrm-6aww: check the lease after writing the
  marker and before calling the handler.
- Records written before the upgrade keep their ids. An incident open across
  it keeps its saved id.

## Alternatives rejected

- **Hash the content into the id.** Two model answers would give two ids, so
  the duplicate stays.
- **Treat every 409 as success.** Simple, but it leaves respond acting on an
  answer core does not hold, which is the hazard in rule 2.
- **Make core accept a differing repeat.** It would hide real id collisions
  from every producer.

## When this unwinds

If respond moves to a workflow engine, that engine's step ids replace these.

## Cross-references

- `workers-event-triggered-reconcilers.md`, `eager-case-creation.md`,
  `actuation-authority.md`
- opensrm-vsgd (this), opensrm-6aww (leases), opensrm-rmf9 (core's repeat rule)
