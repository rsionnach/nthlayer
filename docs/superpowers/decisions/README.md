# Architectural decisions

Durable records of architectural decisions made during NthLayer ecosystem
development. Each decision has its own markdown file with a consistent
structure:

1. **Decision** — what was decided and the context.
2. **Canonical alternative** — what was rejected, and why.
3. **What's routed to no-ops** — concrete implementation gaps that
   shipped with the decision (so future readers know what's deferred
   versus what's intentional behaviour).
4. **When the decision unwinds** — the conditions under which this
   decision should be revisited or reversed, and the mechanical
   unwinding steps.
5. **Cross-references** — code sites that reference this decision via
   `See docs/superpowers/decisions/<file>.md` inline comments, related
   decision docs, related specs, related beads.

## Why this format

Inline code comments rot. Bead descriptions are time-bound (closed bead
≠ frozen reasoning). Spec docs describe the canonical state, not the
choices that produced it. Decision docs sit between: durable, structured,
linked to both the code that implements them and the beads that
prompted them.

## When to write one

Write a decision doc when:

- An architectural choice has a non-obvious rationale.
- The same code surface looks "wrong" without context (e.g.
  divergent conventions, no-op'd side-effects, deliberately deferred
  features).
- Reversing the decision would require coordinated changes across
  multiple files or repos.

Skip when:

- The choice is documented adequately in a spec or in inline comments.
- The reasoning is implicit in the code's structure.
- The decision is operational hygiene (e.g. dependency pin choices
  go in CHANGELOG entries, not here).

## Current decisions

| File | Status | Subject |
|---|---|---|
| [legacy-cli-maintenance-mode.md](legacy-cli-maintenance-mode.md) | Active for v1.5 | Legacy CLI subcommands' side-effects routed to no-ops |
| [envelope-contract-auto-detect-to-mandatory.md](envelope-contract-auto-detect-to-mandatory.md) | Active for v1.5 | CloudEvents envelope auto-detect on POST /verdicts + /assessments |
| [verdict-assessment-taxonomy-boundary.md](verdict-assessment-taxonomy-boundary.md) | Stable | Verdicts are decisions, assessments are observations |
| [eager-case-creation.md](eager-case-creation.md) | Active for v1.5 | Cases created at incident-open, before triage runs |
| [hot-path-vs-cli-side-effect-ownership.md](hot-path-vs-cli-side-effect-ownership.md) | Active for v1.5 | Worker modules own production side-effects; CLI is ad-hoc only |
| [opensrm-v1-support.md](opensrm-v1-support.md) | Active | opensrm/v1 is migrate-only; srm/v1 is NthLayer's v1 dialect |
| [decision-source-of-truth.md](decision-source-of-truth.md) | Decided 2026-11-18 | Core's store is the record for decisions and their rates; one reversal rate |
| [verdict-wire-shape.md](verdict-wire-shape.md) | Decided 2026-11-23 | `Verdict.to_dict` is the one wire shape; outcomes are children; typed relations; legacy stores retire |
| [grouped-gate.md](grouped-gate.md) | Decided 2026-12-17 | Several beads in one repo may be gated as one unit under a batch bead; gate before merge unchanged |
| [gate-folders.md](gate-folders.md) | Decided 2026-12-18 | Gates test pinned inputs in their own folder; parallel gates per repo, serial merges through a queue |
| [dependency-pinning-and-release-cadence.md](dependency-pinning-and-release-cadence.md) | Decided 2026-12-22 | Consumer CI tests the nthlayer-common its floor declares; a canary tests common main; common releases on demand |
| [workers-derived-record-ids.md](workers-derived-record-ids.md) | Decided 2026-12-27 | Incident, snapshot and respond verdict ids come from their inputs; when one is taken, the stored record wins, and only the approved action runs |
| [workers-module-leases.md](workers-module-leases.md) | Decided 2026-12-27 | Each workers process takes one lease per module, restores after taking it, throws the module away on losing it, and confirms it before an approved action runs |
| [canary-alerting-and-floor-script.md](canary-alerting-and-floor-script.md) | Decided 2026-12-22 | One front-door watcher reports red or stale consumer canaries; consumers copy core's floor-tag script byte for byte |
| [r5-hooks-in-front-door.md](r5-hooks-in-front-door.md) | Decided 2026-12-24 | The R5 hooks live in the front door's `hooks/`, run from the root by stubs that name it and fail closed; never from `NTHLAYER_ECOSYSTEM_ROOT` |
| [v2-dependency-type.md](v2-dependency-type.md) | Decided 2026-12-22 | v2 dependencies have no `type`; the ref kind carries it; common warns, then refuses, after generate reads `service_ref` |
| [v2-parser-schema-divergences.md](v2-parser-schema-divergences.md) | Decided 2026-12-23 | Six v2 parser/schema divergences (xktw): schema declares `outcomes` and restricts owner and dependency ref kinds; parser refuses `observability`, a missing service name and untyped metrics |
| [bench-decision-lease.md](bench-decision-lease.md) | Decided 2026-12-29 | One Bench decides on a case at a time, under a named lease held for the check and the write, not while a dialog is open |
| [consumer-lock-refresh.md](consumer-lock-refresh.md) | Decided 2026-12-29 | A consumer's weekly workflow upgrades `uv.lock`; Dependabot cannot read the path source to nthlayer-common |
| [fewer-follow-up-beads.md](fewer-follow-up-beads.md) | Decided 2026-12-30 | Small finds are fixed in the branch, polish is never filed, advisory reads run before the blocking passes, and P3/P4 beads are gated in batches |

## Linking from code

Use the exact string `See docs/superpowers/decisions/<file>.md` so a
single grep across the ecosystem finds every reference. When a decision
unwinds, that grep is the audit trail of which sites need updating in
lockstep with the doc.

## Linking from beads

Reference decisions in bead descriptions when the bead's resolution
embodies the decision. Beads close; the doc remains the durable
artifact.
