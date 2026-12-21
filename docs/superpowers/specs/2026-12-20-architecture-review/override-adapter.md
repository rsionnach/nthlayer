# nthlayer-override-adapter 0.4.2: architecture review

## Summary
Small, readable sidecar with a good privacy boundary and honest per-decision binding results, but it is a best-effort relay, not a durable ingest point.
1. Nothing is durable: when core is down or refuses, the caller still gets 201, nothing is retried, and the override is gone from core (verified).
2. No authn and no webhook signature check, and it binds 0.0.0.0 by default: anyone who can reach it can write an override, and respond reads any override of a remediation as a reject.
3. The boundary is not validated: a reviewer that is not a string gives 500 under the default hashing, invalid UTF-8 gives 500, and `plaintext_reviewer: "false"` stores the plaintext email (all verified).

## Sound, keep
- One privacy step, applied once (`emission.py:58-85`), and its masked event goes to both OTel and core (`routes/canonical.py:68-83`, `routes/webhook.py:89-99`). One redaction point is the right pattern: there is no second copy to drift.
- Each decision gets its own binding result with a bounded reason set (`response.py:13-31`, `emission.py:131-171`). It tells callers that read the body exactly what happened. It is just not enough on its own (finding 1).
- The sidecar enforces its own timeout over the client's retries (`emission.py:156-163`). Core cannot hold a request open past `core.timeout_seconds` (verified: 5.007 s with core down).
- The retry to core is safe within a request. The timestamp is fixed once at parse time, so a client retry replays an identical body, and core treats an identical replay as a no-op (`nthlayer-common overrides/ingestion.py:72-74`, core `server.py:644-645`).
- Config fails loudly at startup with exit 2 (`cli.py:52-62`, `config.py:56-148`), and the renamed key is refused rather than ignored (`config.py:128-132`). `emit_reason` is strictly typed as a bool (`config.py:133-139`).
- The OTel posture is fail-open, and `otel: failed` is reported honestly when nothing exports (`app.py:19-28`, `emission.py:102-128`). That is right for telemetry that is not the record of truth.
- The batch has an entry cap with 413 (`routes/canonical.py:119-129`), last-entry-wins dedup inside a batch, and an explicit `duplicates` report (`:179-219`).
- Prometheus `/metrics` with low-cardinality labels (`metrics.py`). No store and no state: at this stage a stateless sidecar is the right shape.

## Findings
| # | Area | Practice | Current (file:line) | Gap | Severity | Recommendation | Known bead |
|---|---|---|---|---|---|---|---|
| 1 | Delivery to core | At-least-once delivery; fail loudly; transactional outbox | `routes/canonical.py:99`, `:170`, `routes/webhook.py:115`: always 201; `emission.py:161-171` maps failure to a result and nothing more | With core down, unreachable, timing out or refusing, the caller gets 201 and the override never reaches core. Webhook senders (Jira and the like) decide on the status code, so they never redeliver. The only trace is a counter, plus an OTel record that is dropped too when telemetry is off. Verified: core killed, `{"core":"failed","reason":"core_timeout"} HTTP 201`. | high | Answer 502/503 when any binding failed with `core_unreachable` or `core_timeout`, so senders retry. Core already makes the replay idempotent (see #4). A local outbox is the alternative (decision below). Keep 201 for permanent refusals (404/409/422) and report them in the body. | none (rule 6 in CLAUDE.md documents it as intended) |
| 2 | Inbound authn | Authenticate webhooks (HMAC signature, e.g. `X-Hub-Signature-256`, or Jira's webhook secret); least privilege | `cli.py:35`: `--host` defaults to `0.0.0.0`; CLAUDE.md rule 8: "No auth in v1.5"; no signature code anywhere in `routes/` | Any network peer can post an override for any decision id. Workers' `respond/approval.py:101-103` reads `derived.reversed` as REJECT, so one forged POST stops a pending remediation and counts as a reversal against judgment SLOs. Webhook sources are often SaaS, so the adapter has to be reachable from outside, which makes this worse than core's no-auth posture. | high | Per-adapter HMAC secret in the config (`adapters[].secret_env`), verified over the raw body with a constant-time compare, 401 on mismatch, and a shared bearer token on the canonical routes. Default `--host 127.0.0.1`. | none |
| 3 | Privacy config | Validate at the boundary; fail closed on privacy switches | `config.py:192-194`: `bool(raw_privacy.get("plaintext_reviewer", False))` | `plaintext_reviewer: "false"` (a string) becomes True, and reviewer emails are stored and emitted in plaintext. This is the same bug `config.py:134` already fixed for `emit_reason`. Verified: core stored `by: alice@example.com`. `pre_redacted` cannot be set from YAML at all. | high | Type both keys strictly as `emit_reason` is (refuse anything that is not a bool). | none |
| 4 | Idempotency across redelivery | Idempotency keys; a redelivery is a no-op | `nthlayer-common overrides/models.py:73-75`: timestamp defaults to `now()`; core is idempotent only on an identical payload (`ingestion.py:72-74`) | A webhook whose mapping has no timestamp gets a new one on each delivery. The second delivery meets core's 409 and is reported as `core: failed, reason: validation_error` although the override is stored, and a second `nthlayer.reversal` record is emitted. Verified: two identical posts to `/webhook/jira` gave `core: ok`, then `core: failed, validation_error`. | medium | Require a timestamp on webhook mappings, or have core compare overrides without `at`. Map 409 to its own `conflict` reason (spec §5.3 set) rather than `validation_error`. Dedupe OTel emission on decision_id plus a content hash. | none |
| 5 | Input validation | Validate at the boundary, 4xx not 5xx | `routes/canonical.py:49-61`, `:197-207`; `emission.py:73` | Types are not checked. With hashing (the default) a non-string `reviewer` crashes `hash_reviewer` with a 500. A list `decision_id` in a batch crashes `winners.get()` outside the try (`:204`) with a 500. An int `decision_id` is accepted and echoed as `[5]`. Invalid UTF-8 raises `UnicodeDecodeError`, which `except json.JSONDecodeError` does not catch, so 500. 500s are not counted in `override_requests_total`. All verified. Raw Python messages in 400 details are cb2h. | medium | One schema check (field types) before `OverrideEvent(**kwargs)`. Catch `UnicodeDecodeError` as `malformed_json`. Count 5xx. | cb2h (400 detail only) |
| 6 | Binding target | Contract tests across the core/adapter seam | `emission.py:157-158`: posts to `/verdicts/{decision_id}/override` | Binds only when the verdict id equals the decision id. Otherwise 404, reported as `verdict_not_found`, still with 201. | medium | As the bead says: decide which side resolves decision_id to the verdict id. | sxur |
| 7 | Batch latency | Timeouts; bounded work per request; backpressure | `routes/canonical.py:148-164`: one sequential `await bind_to_core` per winner | With core down, every entry waits the full timeout. Verified: 3 entries took 15.0 s, so the default cap of 1000 entries is about 83 minutes, far past any sender's timeout. That sender then retries and duplicates the OTel records. | medium | Bound concurrency (`asyncio.gather` under a semaphore), or stop binding after the first `core_unreachable` (circuit break) and fail the batch per #1. | none |
| 8 | Pseudonymisation | Keyed hash (HMAC with a secret) for pseudonyms; GDPR Recital 26 | `nthlayer-common overrides/models.py:24-32`: unsalted SHA-256 | Emails can be reversed by enumeration. Verified: `sha256("alice@example.com")` = `ff8d9819...`, the exact value the docs show core storing. The docstring admits it (`ingestion.py:76-79`). | medium | HMAC-SHA256 with an operator secret shared by bench and adapter, so the two stay joinable. This changes stored values, so it needs a decision (below). | none |
| 9 | Readiness | Kubernetes liveness vs readiness | `app.py:56-57`: `/healthz` is always `ok` | Reports healthy while core is unreachable and every binding fails (verified: `{"status":"ok"}` with core killed). | low | Add `/readyz` that reflects core reachability (cached, not checked per probe). Keep `/healthz` as liveness. Same gap as core's inf4. | inf4 (core side) |
| 10 | Metrics | RED: rate, errors, duration per route | `metrics.py:11-40` | No request or binding latency histogram, and 5xx are uncounted (#5). `/metrics` also exports common's `nthlayer_store_size_bytes 0.0` and `nthlayer_wal_size_bytes 0.0` for a process with no store (verified). | low | Add `override_request_duration_seconds{endpoint}` and `nthlayer_override_binding_duration_seconds`. Use a private registry, or keep common's store gauges off it. | none |
| 11 | Request size | Bounded input | Starlette reads the whole body (`await request.json()`); the batch cap is checked only after the parse (`routes/canonical.py:119`) | No byte limit, so a large body is parsed fully into memory before the 413. | low | Check Content-Length and cap the body (for example 1 MiB) before parsing. | none |
| 12 | Retry shape | Exponential backoff with jitter | `nthlayer-common api_client.py:50-52`, `:112-113`: 1 s, 2 s, 4 s, no jitter | Under the 5 s outer timeout only about two retries fit. With no jitter, retries line up after a core blip. Minor at single-node scale. | low | Add full jitter in common. | none |

## Verified by running
Published `nthlayer-override-adapter==0.4.2` against `nthlayer-core==4.6.1`, both on 127.0.0.1 (18742, 18741). Data is under `run/override-adapter/`. Both processes were killed by PID.
```
# webhook delivered twice, mapping has no timestamp
{"accepted":["dec-1"],...,"bindings":{"dec-1":{"otel":"failed","core":"ok"}}} HTTP 201
{"accepted":["dec-1"],...,"bindings":{"dec-1":{"otel":"failed","core":"failed","reason":"validation_error"}}} HTTP 201
# privacy.plaintext_reviewer: "false"  -> core override.by
alice@example.com
# hashed mode, "reviewer":123                       -> Internal Server Error HTTP 500
# batch entry "decision_id":["a"]                   -> Internal Server Error HTTP 500
# body with byte 0xff                               -> Internal Server Error HTTP 500 (UnicodeDecodeError in log)
# "decision_id":5  -> {"accepted":[5],...,"reason":"verdict_not_found"} HTTP 201
# core killed: single POST
{"accepted":["dec-3"],...,"core":"failed","reason":"core_timeout"}} HTTP 201   real 0m5.007s
# core killed: batch of 3                                                       real 0m15.008s
# /healthz with core killed: {"status":"ok"}
# /metrics includes: nthlayer_store_size_bytes 0.0, nthlayer_wal_size_bytes 0.0
$ echo -n alice@example.com | sha256sum
ff8d9819fc0e12bf0d24892e45987e249a28dce836a85cad60e28eaaa8c6d976
```
Read in source only: no signature verification, the default 0.0.0.0 bind, respond reading any reversal as REJECT, and the missing request-size limit.

## Proposed decisions
**Delivery guarantee for overrides.** Decide whether the adapter promises at-least-once delivery to core. Recommended: answer 503 (with Retry-After) when a binding failed transiently, and rely on the sender's redelivery plus core's idempotent replay. That needs a stable timestamp or idempotency key (#4), but no new storage. The main alternative is a local SQLite outbox: accept with 202, then drain to core with backoff. It survives senders that never retry, but it turns a stateless sidecar into one with a volume, retention and replay to own. Prefer the status-code route until a source that does not retry shows up.

**Inbound authentication.** CLAUDE.md rule 8 defers auth to match core. Decide whether webhook HMAC verification is exempt from that deferral, because the adapter faces external senders and a forged override changes what respond does. Recommended: per-adapter HMAC secrets now, and core auth later on its own track. The alternative is network-only protection (bind localhost, reverse proxy with mTLS), which is fine for the canonical routes but does not help SaaS webhooks.

**Keyed reviewer pseudonyms.** Moving from unsalted SHA-256 to HMAC changes every stored `by` value, and bench must change in step (`nthlayer-bench sre/operator_identity.py:506-510`). The alternative is to keep SHA-256, document it as linkable, and leave real minimisation to `exclude_reason` and the deployment's own access control.

## Sources
- nthlayer-override-adapter (main checkout, 0.4.2): `src/nthlayer_override_adapter/app.py`, `cli.py`, `config.py`, `emission.py`, `metrics.py`, `response.py`, `routes/canonical.py`, `routes/webhook.py`; `CLAUDE.md` rules 6-8
- nthlayer-common: `src/nthlayer_common/overrides/models.py:24-32`, `:57-104`, `:205-260`; `overrides/ingestion.py:60-140`; `api_client.py:20-182`, `:245-272`
- nthlayer-core: `src/nthlayer_core/server.py:580-646`
- nthlayer-workers: `src/nthlayer_workers/respond/approval.py:93-117`
- nthlayer front door: `docs-site/runtime/override-adapter.md`
- Beads: opensrm-sxur, opensrm-cb2h, opensrm-inf4
