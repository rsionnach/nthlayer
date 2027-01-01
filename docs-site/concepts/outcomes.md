# Outcomes and overrides

A [verdict](verdicts.md) starts `pending`. It is settled one of three ways: a human overrides it, something confirms it held up, or nothing happens and it expires. In every case core writes a new verdict, a child that names the original. The original is never edited.

The [life of a verdict](../architecture/verdict-lifecycle.html) diagram in the architecture hub shows the same flow.

## Outcomes are children

Core has two endpoints that settle a verdict. Both write a child verdict of type `outcome_resolution`, produced by `nthlayer-core`, with confidence 0.0 so it never counts as a confident decision:

| Endpoint | Child id | Relations | Outcome |
|---|---|---|---|
| `POST /verdicts/{id}/outcome` | `out-<id>` (or the body's `id`) | `outcome_of` | `outcome_status` from the body, `confirmed` if omitted |
| `POST /verdicts/{id}/override` | `override-<id>` | `reverses` and `outcome_of` | `overridden` |

When you read the original back, core gives you the outcome in effect: that of the newest child naming it by `outcome_of`. The verdict also carries `derived.reversed`, true once any override child names it.

The two endpoints guard differently:

- **Override** succeeds only while the outcome in effect is `pending`. A different override of an already overridden verdict gets `409 conflict`; sending the identical override again gets `200` and writes nothing; overriding a verdict that is already settled some other way gets `422 override_not_open`. The check and the write happen in one transaction.
- **Outcome** has no pending check. A second `out-<id>` for the same verdict is refused with `409` because the id already exists, so the workers that write outcomes read the verdict again first.

## Overrides

### From the override adapter

`nthlayer-override-adapter serve` is a sidecar for overrides made in other tools. It accepts a canonical override (`POST /api/v1/overrides`), a batch (`POST /api/v1/overrides/batch`), or a webhook from any tool whose fields you map in its configuration. Each override must carry `decision_id`, `service`, `corrected_action` and `reviewer`.

For each accepted override the adapter applies its privacy settings once, emits one `nthlayer.reversal` OpenTelemetry log record, and binds the override to core with `POST /verdicts/{decision_id}/override`. The binding is by decision ID: the adapter uses the decision ID as the verdict id in the path, and core accepts the body only if its `decision_id` equals the verdict's stored `decision_id`, or the verdict id when none is stored (`400 decision_id_mismatch` otherwise). In practice this means the verdict for a decision should use the decision ID as its id.

Both writes fail open: if core is unreachable or refuses, the adapter still answers `201`, and reports the binding result in its response and in `nthlayer_override_binding_total`. See [Override adapter](../runtime/override-adapter.md).

### From bench

In [bench](../runtime/bench.md), pressing `x` on a case rejects respond's pending remediation proposal. A reject is an override: bench posts `POST /verdicts/{remediation id}/override` with `corrected_action="reject"`, the operator as reviewer and their reason, then resolves the case with `PUT /cases/{case id}/resolve`, naming the `override-<id>` child. Bench writes no verdict of its own and nothing is executed.

## Confirmed outcomes

A verdict is confirmed when something downstream shows the decision was acted on and held:

- **learn** finds a downstream `execution` verdict in the verdict's lineage and records `confirmed` (see below).
- **respond**, when `RESPOND_APPROVED_ACTIONS` is on (it is off by default), runs an approved action and records `confirmed` on the remediation verdict once the action's verify check passes, unless it was rejected while running. An action that ran but was not verified gets no outcome from respond: the incident escalates (see [Workers](../runtime/workers.md#what-counts-as-success)).

`partial` and `superseded` are accepted by `POST /verdicts/{id}/outcome`, but no worker writes them today.

## Expiry and learn

The learn module's outcome sweep (part of `nthlayer-workers serve`, every 60 seconds by default) reads pending verdicts from core in two passes:

1. **Resolution**, once a verdict is older than `--min-resolution-age-hours` (default 1). It reads the verdict's descendants. An overridden descendant is recorded as `overridden`; otherwise a downstream `execution` verdict is recorded as `confirmed`.
2. **Expiry**, once a verdict is older than `--expiry-threshold-days` (default 7). It reads the lineage again; a signal that arrived late is recorded as above, and a verdict with none is recorded as `expired` ("No outcome signal within threshold"). At most `--max-expiries-per-cycle` (default 100) are written per cycle.

A verdict that already has an outcome child is left alone. For each confirmed, partial or overridden verdict, learn posts a `calibration_signal` assessment to core with a score of 1.0, 0.5 or 0.0. An expired verdict emits nothing, because no signal is not evidence about quality. No module reads `calibration_signal` yet.

How often decisions get overridden is what a [judgment SLO](judgment-slos.md) measures.

## Sources

- nthlayer-core: `src/nthlayer_core/server.py:409-453` (`_child_of`), `:455-478` (outcome child), `:481-515` (override child), `:522-556` (`POST /outcome`), `:559-646` (`POST /override`, decision ID check, status codes)
- nthlayer-core: `src/nthlayer_core/store.py:673-697` (outcome in effect, `reversed`), `:787-834` (`record_override`)
- nthlayer-common: `src/nthlayer_common/overrides/ingestion.py:33` (`OPEN_FOR_OVERRIDE = {"pending"}`), `src/nthlayer_common/overrides/models.py:57-83` (`OverrideEvent` required fields), `src/nthlayer_common/api_client.py:245-272` (`apply_override`)
- nthlayer-override-adapter: `CLAUDE.md` (privacy boundary, fail-open), `src/nthlayer_override_adapter/routes/canonical.py:173-175` (routes), `src/nthlayer_override_adapter/routes/webhook.py:1-6`, `src/nthlayer_override_adapter/emission.py:144-171` (`bind_to_core`)
- nthlayer-bench: `src/nthlayer_bench/sre/remediation_reject.py:1-29`, `src/nthlayer_bench/screens/case_detail.py:80,161`
- nthlayer-workers: `src/nthlayer_workers/learn/worker.py:27-31` (scores), `:157-160` (expiry), `:206-250` (`LearnOutcomeModule`), `:497-516` (lineage resolution), `:608-641` (calibration signal)
- nthlayer-workers: `src/nthlayer_workers/respond/worker.py:144` (`RESPOND_APPROVED_ACTIONS`), `:1076-1140` (confirmed after a verified run)
- nthlayer-workers: `src/nthlayer_workers/cli.py:62-76` (intervals and thresholds)
- Architecture hub: `docs-site/architecture/verdict-lifecycle.html`, `docs-site/architecture/breach-to-incident.html`
