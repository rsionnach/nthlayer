# Override adapter

`nthlayer-override-adapter serve` is a small HTTP sidecar for overrides that people make in other tools: a review UI, a ticket tracker, a chat bot. It takes each override as a canonical JSON body, a batch, or a webhook from any tool whose fields you map in its config. It masks private fields once, emits one `nthlayer.reversal` OpenTelemetry log record, and binds the override to its verdict in [core](core.md). It stores nothing itself and never talks to workers or bench. Core keeps the record, as the child verdict described in [Outcomes and overrides](../concepts/outcomes.md).

Overrides made in [bench](bench.md) do not go through the adapter: bench posts them to core directly.

## Install and start

```bash
pip install nthlayer-override-adapter
nthlayer-override-adapter serve --config override-adapter-config.yaml
```

Or with no install, from PyPI:

```bash
uvx --from nthlayer-override-adapter==0.4.2 nthlayer-override-adapter serve \
  --config adapter.yaml --host 127.0.0.1 --port 18432
```

Startup output with no OpenTelemetry endpoint configured:

```
2026-12-20 22:09:35 [warning  ] otel_not_exporting             hint="set otel.endpoint in the adapter config or OTEL_EXPORTER_OTLP_ENDPOINT to a collector's OTLP gRPC port (4317) to export nthlayer.reversal events" sdk_disabled=None status=no_endpoint
2026-12-20 22:09:35 [info     ] override_adapter_serving       config_path=/.../adapter.yaml host=127.0.0.1 port=18432
```

Without a config, or with a bad one, it exits with status 2 before serving:

```
$ nthlayer-override-adapter serve
error: --config or $NTHLAYER_OVERRIDE_ADAPTER_CONFIG required
$ nthlayer-override-adapter serve --config bad.yaml     # a file with no core: block
error: core: block is required
```

The config is read once at startup. To change it, restart the process.

## Configuration

### Flags and environment

| Setting | Default | Read at |
|---|---|---|
| `--config PATH` | `$NTHLAYER_OVERRIDE_ADAPTER_CONFIG` (one or the other is required) | `cli.py:29-34`, `:52` |
| `--host` | `0.0.0.0` | `cli.py:35` |
| `--port` | `8090` | `cli.py:36` |
| `OTEL_EXPORTER_OTLP_LOGS_ENDPOINT`, then `OTEL_EXPORTER_OTLP_ENDPOINT` | none: events are not exported | used only when the config has no `otel.endpoint`; nthlayer-common `telemetry.py:242-249` |
| `OTEL_SERVICE_NAME` | `nthlayer-override-adapter` | nthlayer-common `telemetry.py:291`; `cli.py:21` |
| `OTEL_SDK_DISABLED=true` | off | `app.py:27`: the adapter then reports `otel: failed` |

### The config file

Every key the adapter reads. The adapter's repository ships this as `override-adapter-config.yaml.example`.

```yaml
core:
  url: http://core:8000          # required
  timeout_seconds: 5.0           # default 5.0; must be positive

adapters:                        # optional; empty or absent is fine
  - source: jira
    webhook_path: /webhook/jira  # registered as POST /webhook/jira; must be unique
    field_mapping:               # override field -> dotted path in the webhook body
      decision_id: "issue.customfield_10042"
      corrected_action: "issue.resolution.name"
      reviewer: "issue.assignee.emailAddress"
      timestamp: "issue.updated"
      reason: "issue.resolution.description"
    defaults:                    # used when the mapped path is absent or null
      source_system: jira
      service: refund-approver

privacy:
  plaintext_reviewer: false      # default false: reviewer is replaced by its SHA-256 hex
  exclude_reason: false          # true drops reason everywhere: core and the OTel event
  emit_reason: false             # true puts reason on the OTel event too; core stores it either way

batch:
  max_size: 1000                 # default 1000; a larger batch gets 413

otel:
  endpoint: "http://localhost:4317"   # OTLP gRPC; else the OTEL_* variables above
```

`privacy.emit_reason_on_span`, the key before 0.4.0, is refused with a config error rather than ignored. The adapter's config does not read a `pre_redacted` key; `plaintext_reviewer` is the switch.

## Routes

| Route | What it does |
|---|---|
| `POST /api/v1/overrides` | One canonical override. |
| `POST /api/v1/overrides/batch` | `{"overrides": [...]}`. The last entry for a `decision_id` wins. |
| `POST <webhook_path>` | One route per configured adapter. |
| `GET /healthz` | `{"status": "ok"}`. It does not check core. |
| `GET /metrics` | Prometheus metrics, below. |

There is no authentication.

### The canonical override

The body is an override event, the model in nthlayer-common:

| Field | Required | Notes |
|---|---|---|
| `decision_id` | yes | The decision being overridden. See the limit on binding below. |
| `service` | yes | |
| `corrected_action` | yes | What the human decided instead. |
| `reviewer` | yes | Hashed before it leaves the adapter unless `plaintext_reviewer` is on. |
| `original_action` | no | |
| `reason` | no | An empty string is read as absent. |
| `confidence_at_decision` | no | 0.0 to 1.0. Above 0.85, the override counts as a high-confidence failure. |
| `source_system` | no | |
| `timestamp` | no | ISO 8601 with a `Z` or offset; a naive time is refused. Defaults to now. |

A real exchange, against published core 4.6.1 holding a verdict whose id is `dec-1001`:

```bash
curl -s -X POST http://127.0.0.1:18432/api/v1/overrides \
  -H 'Content-Type: application/json' \
  -d '{"decision_id":"dec-1001","service":"refund-approver","corrected_action":"deny",
       "reviewer":"alice@example.com","original_action":"approve",
       "reason":"refund exceeds policy limit","confidence_at_decision":0.92,
       "source_system":"review-ui","timestamp":"2026-12-20T22:10:00Z"}'
```

```
{"accepted":["dec-1001"],"rejected":[],"duplicates":[],"errors":[],"bindings":{"dec-1001":{"otel":"failed","core":"ok"}}} HTTP 201
```

`otel: failed` because this adapter had no OpenTelemetry endpoint. Core now holds `override-dec-1001`, with the reviewer as a hash:

```
"outcome": {
    "status": "overridden",
    "override": {
        "by": "ff8d9819fc0e12bf0d24892e45987e249a28dce836a85cad60e28eaaa8c6d976",
        "at": "2026-12-20T22:10:00+00:00",
        "action": "deny",
        "reasoning": "refund exceeds policy limit",
        "original_action": "approve",
        "confidence_at_decision": 0.92,
        "source_system": "review-ui"
    },
    ...
```

A body missing a required field is refused with `400` and nothing is emitted:

```
{"detail":"OverrideEvent.__init__() missing 1 required positional argument: 'reviewer'"} HTTP 400
```

### The batch

```bash
curl -s -X POST http://127.0.0.1:18432/api/v1/overrides/batch \
  -H 'Content-Type: application/json' \
  -d '{"overrides":[
        {"decision_id":"dec-4004","service":"refund-approver","corrected_action":"deny","reviewer":"bob"},
        {"decision_id":"dec-4004","service":"refund-approver","corrected_action":"approve","reviewer":"bob"},
        {"service":"refund-approver"}]}'
```

```
{"accepted":["dec-4004"],"rejected":[{"index":2,"reason":"OverrideEvent.__init__() missing 3 required positional arguments: 'decision_id', 'corrected_action', and 'reviewer'"}],"duplicates":[{"decision_id":"dec-4004","applied_at_index":1,"discarded_indices":[0]}],"errors":[],"bindings":{"dec-4004":{"otel":"failed","core":"failed","reason":"verdict_not_found"}}} HTTP 201
```

Core held no verdict `dec-4004` (nor `dec-5005` in the webhook example below), hence `verdict_not_found`; the override is still listed as accepted. Invalid entries are listed in `rejected` by index and the rest still go through. Only the winner of each `decision_id` is emitted and bound. The single route answers in the same shape, so one parser reads both. `errors` is reserved and always empty.

### Webhooks

Each `field_mapping` entry maps an override field to a dotted path in the incoming JSON. `defaults` fill fields the mapping does not resolve, or that resolve to `null`. With the Jira adapter above:

```bash
curl -s -X POST http://127.0.0.1:18432/webhook/jira -H 'Content-Type: application/json' \
  -d '{"issue":{"customfield_10042":"dec-5005",
       "resolution":{"name":"deny","description":"duplicate refund"},
       "assignee":{"emailAddress":"carol@example.com"},"updated":"2026-12-20T22:12:00Z"}}'
```

```
{"accepted":["dec-5005"],"rejected":[],"duplicates":[],"errors":[],"bindings":{"dec-5005":{"otel":"failed","core":"failed","reason":"verdict_not_found"}}} HTTP 201
```

When a required field resolves from neither:

```
{"detail":"OverrideEvent.decision_id could not be resolved to a non-null value from webhook payload (mapping or defaults must supply it)"} HTTP 400
```

## Privacy, emission and binding

For each accepted override, in this order:

1. **Mask once.** The reviewer becomes its SHA-256 hex unless `plaintext_reviewer` is on; `exclude_reason` drops the reason. The same masked event goes to OpenTelemetry and to core, so plain text never reaches either.
2. **Emit.** One `nthlayer.reversal` log record with the `nthlayer.reversal.*` attributes of OpenSRM Addendum A1 §4.2. The record is not parented to any trace. `reason` is left off unless `emit_reason` is on.
3. **Bind.** `POST /verdicts/{decision_id}/override` to core, cut off at `core.timeout_seconds`.

Both steps fail open. The caller gets `201` with the override in `accepted` even when nothing was exported or core refused it, so read `bindings`:

| `bindings.<id>` | Meaning |
|---|---|
| `otel` | `ok` if telemetry was exporting at startup, else `failed`. Export errors happen later on a background thread and are not reported per request. |
| `core: ok` | Core recorded the override, or this exact override was already recorded (an identical replay writes nothing). |
| `core: failed`, `reason` | `verdict_not_found` (404), `validation_error` (409 for a different override already on the verdict, or 422), `core_timeout`, `core_unreachable`, or `other` (any other status, including core's `400 decision_id_mismatch`). |

## Metrics

| Metric | Labels |
|---|---|
| `override_requests_total` | `endpoint` (`canonical`, `batch`, `webhook`), `status` (`accepted`, `rejected`) |
| `override_validation_errors_total` | `reason` (`malformed_json`, `invalid_body`, `mapper_error`, `batch_too_large`) |
| `override_emission_total` | `result` (`emitted`, `failed`) |
| `override_emit_duration_seconds` | histogram |
| `nthlayer_override_binding_total` | `result` (`success`, `failed`, `skipped`), `reason` |

From the run above:

```
override_requests_total{endpoint="canonical",status="accepted"} 4.0
override_requests_total{endpoint="canonical",status="rejected"} 1.0
override_requests_total{endpoint="batch",status="accepted"} 1.0
...
override_emission_total{result="failed"} 6.0
nthlayer_override_binding_total{reason="ok",result="success"} 2.0
nthlayer_override_binding_total{reason="verdict_not_found",result="failed"} 3.0
nthlayer_override_binding_total{reason="validation_error",result="failed"} 1.0
```

Alert on `nthlayer_override_binding_total{result="failed"}`: those overrides are not in core and no judgment SLO counts them.

## Logs

Structured lines on stderr: startup (`otel_initialised` or `otel_not_exporting`, then `override_adapter_serving`) and warnings. The adapter writes no per-request access log. Core logs each binding call it receives.

## Limits

- **The verdict id must equal the decision id** (opensrm-sxur). The adapter puts `decision_id` in the path where core expects a verdict id. A verdict whose `id` differs from its `decision_id` (see [Verdicts](../concepts/verdicts.md)) cannot be overridden through the adapter. In the run on this page, a verdict `ver-2002` with decision id `dec-2002` gives `core: failed, reason: verdict_not_found`, because core has no verdict called `dec-2002`. Until the bead is decided, record each decision's verdict with its decision ID as its id.
- **No authentication** on any route. Run it where only trusted callers reach it.
- **The response does not mean recorded.** A `201` is returned whatever core said; see `bindings` above.
- **`OTEL_SDK_DISABLED`** is checked by the adapter itself until nthlayer-common reports it (opensrm-kt30).

## Sources

- nthlayer-override-adapter: `src/nthlayer_override_adapter/cli.py:20-37` (flags, defaults, service name), `:40-63` (config resolution, exit 2), `:66-87` (startup log lines), `:108-114`
- nthlayer-override-adapter: `src/nthlayer_override_adapter/config.py:56-148` (every config key, defaults, refusals), `:151-184` (adapters), `:187-195` (privacy keys read)
- nthlayer-override-adapter: `src/nthlayer_override_adapter/app.py:19-28` (`OTEL_SDK_DISABLED`), `:31-61` (routes, `/healthz`, `/metrics`)
- nthlayer-override-adapter: `src/nthlayer_override_adapter/routes/canonical.py:48-99` (single), `:101-171` (batch, 413), `:179-219` (last-in-array wins), `:222-250` (timestamps), `:253-256` (400)
- nthlayer-override-adapter: `src/nthlayer_override_adapter/routes/webhook.py:62-115`
- nthlayer-override-adapter: `src/nthlayer_override_adapter/emission.py:58-85` (`apply_privacy`), `:88-128` (`emit_override`, `emit_reason`, empty context), `:131-171` (`bind_to_core`, reason mapping)
- nthlayer-override-adapter: `src/nthlayer_override_adapter/response.py:13-92` (response shape, `errors` reserved)
- nthlayer-override-adapter: `src/nthlayer_override_adapter/metrics.py:11-40`
- nthlayer-override-adapter: `CLAUDE.md` rules 1, 4, 6, 8 (privacy boundary, unparented record, fail-open, no auth); `override-adapter-config.yaml.example`
- nthlayer-common: `src/nthlayer_common/overrides/models.py:20-32` (threshold, `hash_reviewer`), `:56-104` (`OverrideEvent`), `:116-146` (OTel attributes), `:205-260` (`map_webhook_to_override`); `src/nthlayer_common/telemetry.py:202-249`, `:291`; `src/nthlayer_common/api_client.py:245-272` (`apply_override`)
- nthlayer-core: `src/nthlayer_core/server.py:559-646` (`POST /verdicts/{verdict_id}/override`: lookup by path id, `decision_id_mismatch`, 404/409/422/200)
- Real output: published nthlayer-override-adapter 0.4.2 and nthlayer-core 4.6.1, run 2026-12-20
- Bead: opensrm-sxur (binding by decision id), opensrm-kt30
