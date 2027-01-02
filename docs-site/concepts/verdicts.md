# Verdicts

A verdict is the record of one decision: who made it, what it was about, what they decided and how confident they were. Every decision NthLayer tracks is posted to nthlayer-core as a verdict, and core never changes a verdict once it is stored. What happened afterwards (a human overturned it, it held up, nobody said) is recorded as a new verdict beside it. See [Outcomes and overrides](outcomes.md).

For the diagram version, see [the life of a verdict](../architecture/verdict-lifecycle.html) in the architecture hub.

## What a verdict holds

The model lives in nthlayer-common (`nthlayer_common.verdicts`). On the wire, `verdict_type` is sent as `type` and `timestamp` as `created_at`.

| Field | What it is |
|---|---|
| `id` | Unique id. Generated ids look like `vrd-<date>-<hex>-<seq>`; core's own outcome records use `out-<id>` and `override-<id>`. |
| `type` | What kind of decision: `triage`, `investigation`, `remediation`, `approval`, `quality_breach`, `autonomy_change`, `outcome_resolution` and others. |
| `created_at` | When it was made. Must carry a timezone. |
| `producer` | The system that decided: `system`, and optionally `instance`, `model`, `prompt_version`. |
| `subject` | What the decision was about: `type`, `ref`, `summary`, and optionally `agent`, `service`, `environment`. |
| `judgment` | The decision itself: `action` (`approve`, `reject`, `flag`, `escalate`, `defer`, `custom`), `confidence` from 0.0 to 1.0, and optionally `score`, `dimensions`, `reasoning`, `tags`. |
| `outcome` | How it turned out. Starts as `pending`. |
| `decision_id` | The `nthlayer.decision.id` of the decision this verdict records, when it is one (OpenSRM Addendum A1). Not the same thing as `id`. |
| `parent_ids` | The verdicts this one follows in its chain. |
| `relations` | Typed pointers to other verdicts or assessments: `outcome_of`, `reverses`, `annotates`, `cause`, `evidence`, `trigger`. |
| `service` | The affected service, copied out of `subject` for queries. |
| `metadata` | Cost, latency, a TTL (90 days by default) and free-form `custom` data. |

Observations that are not decisions, such as an SLO reading or a correlation snapshot, are assessments, a separate record type with its own endpoint (`/assessments`).

## Outcome states

`outcome.status` is one of:

| Status | Meaning |
|---|---|
| `pending` | Recorded, not yet settled. |
| `confirmed` | The decision held up. |
| `overridden` | A human reversed it. |
| `partial` | Partly right. Accepted by the API; no worker writes it today. |
| `superseded` | Replaced by a newer decision. Accepted by the API. |
| `expired` | No outcome signal arrived in time (7 days by default). |

## Posting a verdict to core

`POST /verdicts` on core (`nthlayer-core serve`, port 8000 by default) takes either a CloudEvents 1.0 envelope, detected by its `specversion` field, or a bare verdict object. Core requires `id`, `type` and `created_at`, and refuses `relations` it cannot index.

| Response | When |
|---|---|
| `201 {"id": ...}` | Stored. |
| `409 duplicate` | A verdict with that id already exists. Nothing is overwritten. |
| `422 verdict_invalid` | A required field is missing or `relations` is malformed. |
| `400 envelope_invalid` | A CloudEvents envelope is missing attributes, has a `specversion` other than `1.0`, or its `data` is not an object. |

Workers post verdicts through nthlayer-common's `CoreAPIClient`, wrapped with `wrap_verdict`. Core is the only process that opens the verdict store.

## Reading verdicts

- `GET /verdicts` filters by `service`, `type`, `created_after`, `created_before`, with `limit` and `order` (`desc` by default).
- `GET /verdicts/{id}` returns one verdict.
- `GET /verdicts/{id}/ancestors` and `/descendants` walk the lineage.
- `GET /verdicts/{id}/referrers` (nthlayer-core 5.9.0 or later) returns the verdicts whose `relations` name this one, such as an operator's note. See [What names a verdict](../runtime/core.md#what-names-a-verdict).

On every read core works out two things from the verdict's children and adds them, so readers do not have to join anything:

- `outcome` is the outcome in effect: that of the newest child naming the verdict by `outcome_of`, or the stored outcome when there is no child.
- `derived` holds `reversed` (some child reverses the verdict) and `outcome_in_effect_id`.

## Never edited

Core has no endpoint that changes a stored verdict. Its store's `update_outcome` raises `NotImplementedError`: an outcome or an override is written as a child verdict, and the original row stays as it was recorded. Core deletes verdicts after 365 days, except one that a kept verdict still reaches, through `parent_ids` or an `outcome_of`, `reverses`, `annotates` or `cause` relation. See [Retention](../runtime/core.md#retention).

## Sources

- nthlayer-common: `src/nthlayer_common/verdicts/models.py:11-50` (subject types, actions, outcome statuses, verdict types), `:69-80` (relation table), `:95-270` (dataclasses), `:52` (TTL default)
- nthlayer-common: `src/nthlayer_common/verdicts/core.py:27-36` (id format)
- nthlayer-common: `src/nthlayer_common/verdicts/serialise.py:37-67` (wire names `type`, `created_at`)
- nthlayer-core: `src/nthlayer_core/server.py:150-186` (envelope checks), `:284-336` (`POST /verdicts`), `:339-378` (`GET /verdicts`), `:1294-1303` (routes)
- nthlayer-core: `src/nthlayer_core/store.py:450-466` (`update_outcome` not implemented), `:673-697` (derived reads)
- nthlayer-core: `src/nthlayer_core/cli.py` (`serve`, port 8000)
- nthlayer-workers: `src/nthlayer_workers/learn/worker.py:157-160` (expiry), `src/nthlayer_workers/cli.py:73-74` (7-day default)
- nthlayer-core 5.9.0: `src/nthlayer_core/server.py` (`get_verdict_referrers`; `run_retention_once`), `src/nthlayer_core/store.py` (`run_retention`: which verdicts are kept)
- Architecture hub: `docs-site/architecture/verdict-lifecycle.html`
