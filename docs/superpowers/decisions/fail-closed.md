# Decision: fail closed wherever a component gates or reports success

**Status:** DECIDED 2026-12-20 (Rob accepted D1 of the architecture review).
The concrete rules below (flag names, the evidence age, status codes) were
chosen while writing this doc; Rob may revise them before the beads start.

**Context:** the architecture review
(`docs/superpowers/specs/2026-12-20-architecture-review.md`, pattern 1) found
the same fault in every component: a step that did not happen, or could not
decide, reports success. A deploy gate that approves with no evidence, or a
relay that answers 201 for a write it lost, is worse than no check, because
it produces a green result that people act on.

## Decision

**The rule:** a component that gates something, or reports the result of
work, reports success only when the work happened and the evidence for it is
present and fresh. "Could not decide" and "did not happen" are their own
outcomes, never folded into success. Where an operator needs the old
permissive behaviour, they ask for it with an explicit flag, and the output
says it was used.

Applied to the findings:

1. **Deploy gate** (`nthlayer-workers gate`; review workers #1,
   `observe/gate/evaluator.py:70-88`). No assessments for the service, or a
   newest reading older than `--max-evidence-age` (default three collect
   intervals, 180 s), returns exit 1, "could not evaluate", the code the gate
   already uses for an evaluation error. `--allow-missing-evidence` restores
   approve-with-warning and names itself in the JSON decision. A typo'd
   service name now fails instead of approving.
2. **generate's exit codes** (review generate #1, #3, #5;
   opensrm-zpc2, z3lx). One rule for every command: an artifact or push that
   was requested and did not happen is a nonzero exit. Generators raise and
   the engine records the failure; `--only`/`--skip` take argparse `choices`,
   so a typo is refused; a metric-discovery error fails the command instead
   of emitting query-less panels; `--push-grafana` and `--push-ruler` exit
   nonzero when the push is skipped or refused; `apply --lint` without pint
   fails instead of passing.
3. **Override adapter delivery** (review adapter #1, #3). The adapter
   answers 502 when core was unreachable or timed out, and 503 when core
   answered 5xx, for any entry it could not bind, with the per-entry results
   in the body, so senders that decide on the status code redeliver. Core's
   replay is already idempotent for an identical payload. Config booleans
   (`plaintext_reviewer`, `emit_reason`) are typed strictly: anything but a
   YAML boolean is refused at startup. A non-string reviewer is a 422.
4. **Workers health and state** (review workers #4, #5, #6). The heartbeat
   carries per-module status (last success, last failure, consecutive
   failures) instead of "a module ran". A `restore_state` that raises leaves
   the module unrun and unsaved, so a partial state can never overwrite core's
   copy (the autonomy ratchet included). A measure evaluation that could not
   read Prometheus is recorded as `no_data`, visible to Bench and the
   ratchet, not logged at debug and dropped.

## Canonical alternative

**Warn and continue** (the current behaviour, made louder): keep exit 0 but
print warnings. Rejected: CI, deploy pipelines and webhook senders read the
exit code or status, not the text, so a warning changes nothing that acts on
the result. This is the failure mode the rule exists to remove.

**Per-component policy** instead of one rule. Rejected: the review found the
same fault in six places precisely because each component decided on its own.

## What's routed to no-ops

- Changing defaults is a breaking change for anyone relying on the permissive
  behaviour: workers (gate) and generate (exit codes) take a major release;
  the adapter's status codes take a minor (it is pre-1.0 and documented as
  early). The escape flags exist so a pipeline can opt back in deliberately.
- Metrics (`/metrics` for core and workers) are D8, not decided here; this
  doc covers what the heartbeat and exit codes report.
- Discovery leaving the compile path altogether is D9; here a discovery
  error only stops being silent.

## When the decision unwinds

Never wholesale. A specific default may be relaxed when it blocks a common,
legitimate flow and the explicit flag proves too awkward; that change names
this doc and keeps the outcome visible in the output.

## Cross-references

- Epic opensrm-7uwh: workers gate opensrm-ju45, workers health and state
  opensrm-mxb5, generate exit codes opensrm-env3, adapter statuses
  opensrm-k3ct, front-door docs opensrm-27p1.
- Review: `docs/superpowers/specs/2026-12-20-architecture-review.md` and its
  workers, generate and override-adapter reports.
- Related beads: opensrm-zpc2, opensrm-z3lx, opensrm-riz4 (apply `--lint`).
- Pages to update when it lands: `docs-site/concepts/deployment-gates.md`,
  `docs-site/protect/index.md`, `docs-site/integrations/cicd.md`,
  `docs-site/commands/apply.md`, `docs-site/runtime/override-adapter.md`,
  `docs-site/runtime/workers.md`.
