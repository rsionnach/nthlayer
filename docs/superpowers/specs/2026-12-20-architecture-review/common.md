# nthlayer-common 6.0.0: architecture review

## Summary
A carefully defended library at its input boundaries (manifest shape backstop, verdict timestamp and relation checks, the LLM key guard), with weak spots in the code that talks to the network and in what it lets through unnoticed. Top 3 issues:
1. `CoreAPIClient` retries non-idempotent POSTs (four sends on a read timeout, verified), and core answers a replayed verdict with 409 `duplicate`. A write that landed is then reported as failed.
2. `CoreAPIClient` says it "never raises", but `RemoteProtocolError` and `ReadError` escape (verified). Bench already carries a workaround.
3. The v2 parser silently drops unknown or misspelled keys: `dependencis:` loads with 0 dependencies and no warning (verified). It also reports only the first error, and it accepts a `metadata.name` the schema rejects (extends opensrm-xktw).

## Sound, keep
- **Result type instead of exceptions for core calls.** `APIResult(ok, status_code, error, detail)` (api_client.py:30-38) is the right shape for worker loops. The fix is to make it hold for every error (finding 2), not to drop it.
- **Connection reuse.** One lazily created `httpx.AsyncClient` per `CoreAPIClient`, behind a lock (api_client.py:66-73), so requests share a connection pool.
- **Fails closed against an older core.** A 2xx response without the echoed `X-Verdict-Order` header is returned not-ok (`order_not_applied`, api_client.py:122-136). `get_changes([])` is refused before any request goes out, because the unfiltered query would return every service's changes (api_client.py:326-327).
- **One exception contract for manifest loading.** `load_manifest` raises only `OSError`, `ManifestLoadError` or `ValueError`. A wrong-type error that no explicit check names becomes a `ManifestLoadError` with `backstop=True` (loader.py:62-105, 236-251), and the shape-contract tests cross every position with every wrong type. Other good choices here: `yaml.safe_load`, refusing self-referencing aliases (loader.py:108-118), and keeping each `$ref` inside `ref_root` (loader.py:181-187).
- **LLM text path.** `llm_call` classifies errors as transient or permanent, uses full-jitter backoff, honors `Retry-After` (llm.py:45-78, 206-209), and refuses an API key passed as a model name and redacts it in errors (llm.py:101-108, 147-153). This is textbook retry practice.
- **Verdict writes are guarded.** Naive timestamps and bad `decision_id` or `relations` are refused at construction and again in `to_dict`, while old rows stay readable (models.py:272-334, serialise.py:52-59, 168-181). A schema-version check refuses anything but v1 (serialise.py:152-155).
- **Release verification.** A smoke test imports every module and resolves every `__all__` symbol from the built wheel in a clean container (tests/smoke/test_imports.py). The release also runs `twine check` (release.yml:27). On the test side, `empty_parameter_set_mark = "fail_at_collect"` makes an empty parametrize list a collection error, and a missing spec checkout fails the suite rather than skipping it (pyproject.toml, `[tool.pytest.ini_options]`).
- **A hand-written parser is a reasonable choice at this stage.** Python dataclasses with explicit messages (`Invalid type 'apii' in spec.service.type. Must be one of: ...`) give better errors than raw JSON Schema output. The gap is drift between parser and schema (finding 6), not the approach.

## Findings

| # | Area | Practice | Current (file:line) | Gap | Severity | Recommendation | Known bead |
|---|---|---|---|---|---|---|---|
| 1 | CoreAPIClient | Idempotency keys; retry only idempotent requests | api_client.py:102-175 retries every method on 502/503/504/429 and on any `TimeoutException`. Core's `post_verdict` answers a repeated id with 409 `duplicate` (nthlayer-core server.py:329-334); the same pattern is at :551, :687 and :915. | A POST that timed out after it committed is re-sent (verified: 4 POSTs). The retry then gets 409 and the caller sees `ok=False` for a write that landed. `/changes` already does this correctly: an identical replay returns 200 (server.py:732-784). | high | Make every create endpoint idempotent the way `/changes` is: same id and same content returns 200, different content returns 409. Until then, have the client retry a POST only on connect errors (the request was never sent), never on a read timeout or 5xx. | none (cross-repo with core) |
| 2 | CoreAPIClient | Fail loudly, but within the stated contract | Docstring says "Never raises on API errors" (api_client.py:46). The client catches only `ConnectError`, `ConnectTimeout`, `OSError` and `TimeoutException` (154-175). | `RemoteProtocolError`, `ReadError` and `WriteError` (a core restart mid-request) escape as exceptions (verified). There are 37 consumer files; bench works around it (nthlayer-bench remediation_reject.py:285-287). | high | Catch `httpx.TransportError` and map it to `APIResult(status_code=0, error="transport_error")`, retrying only where finding 1 allows. Add a test with a server that drops the connection. | none |
| 3 | Manifest parser | Input validation at the boundary; fail loudly | v2.py:191-322 reads known keys with `.get` and has no unknown-key check. The schema's `spec` has no `additionalProperties: false` either. | A misspelled block is silently dropped: `dependencis:` loads with 0 dependencies and no warning (verified). Downstream that means a silently wrong blast radius and missing alerts. | high | Warn on, or refuse, unknown keys at each mapping the parser reads (allow `x-*`). Needs a spec ruling on `additionalProperties` for `spec`. | extends xktw |
| 4 | CoreAPIClient | Exponential backoff with jitter; honor Retry-After | api_client.py:112-113, 161-162, 173-174: `sleep(min(backoff, max)); backoff *= 2`, no randomness, `Retry-After` never read. | Two runs produced identical gaps of 0.1, 0.2 and 0.4 s, and a `Retry-After: 5` was ignored (verified). Every worker hits a recovering core at the same moments. llm.py already does both correctly. | medium | Use full jitter (`uniform(0, cap)`) and take `max(jitter, Retry-After)`, the same as llm.py:206-209. | none |
| 5 | LLM wrapper | One provider config, least surprise | llm_structured.py:42-67 builds a single `OpenAI()` client and ignores `_default_base_url` and Azure. llm.py:326-338 maps the same providers correctly. | `groq/...`, `ollama/...` and `azure/...` structured calls go to api.openai.com (verified: client base `https://api.openai.com/v1/`). Prompts with incident data then go to a vendor the operator did not configure. Every worker LLM call site uses `structured_call` (correlate/summary.py, measure/pipeline/evaluator.py, respond/agents/base.py). | medium | Route both paths through one provider table. Refuse a provider that `structured_call` cannot serve rather than falling back to OpenAI. | none |
| 6 | Manifest parser | Schema and parser agree; report all errors | loader.py:216-226 turns the first `OpenSRMV2ParseError` into the result (v2.py has 73 raise sites). | It reports the first error only (the schema found 2, the parser reported 1). It accepts `metadata.name: Checkout_API`, which the schema refuses. It refuses the spec's own `examples/minimal.yaml` for a missing tier label (all verified). | medium | See proposed decision 2: validate against the schema first, collect every error with its path, then run the semantic parser. Add a contract test that every schema-valid example parses and every schema-invalid one is refused. | xktw, ta0m, ely6 (tier) |
| 7 | Dependencies | Dependency hygiene: minimal runtime deps | pyproject.toml:17-23 makes `pagerduty`, `tenacity`, `circuitbreaker`, `instructor`, `anthropic` and `openai` hard dependencies. | 52 distributions and 86 MB installed (verified), including aiohttp, typer, rich, jinja2 and requests. Core, bench and the adapter make no LLM calls but carry all of it. The llm.py docstring says "No third-party LLM libraries" (llm.py:8). | medium | Optional extras: `[llm]` (instructor, anthropic, openai) and `[pagerduty]`, with a clear ImportError from the lazy imports. Workers and generate opt in. | none |
| 8 | Verdict model | Validation at the boundary; forward compatibility | serialise.py:183-204 indexes nested dicts directly. `verdict_type` is taken unchecked (serialise.py:270). Unknown keys are not kept. Core checks only `id`, `type` and `created_at` (core server.py:303-307). | A malformed verdict raises `KeyError` or `TypeError`, not the documented `ValueError`. `type: not_a_type` is accepted. A field added by a newer producer is dropped when an older consumer round-trips the verdict (all verified). There is no single wire schema shared by core and common. | medium | Raise `ValueError` with the field path for shape errors. Check `type` against `VALID_VERDICT_TYPES` as `wrap_verdict` does (cloudevents.py:24-38). Keep unknown top-level keys in an `extra` dict and write them back. Publish one JSON Schema for the wire verdict and use it in core and in a contract test. | none |
| 9 | Dead code | No unreachable code paths | ownership_providers/backstage.py:54, pagerduty.py:53, kubernetes.py:66 import `nthlayer.*` paths that no longer exist. The resolver swallows the exception (identity/ownership.py:172-177). | Confirms tyid (verified: `ModuleNotFoundError: No module named 'nthlayer'`). Two additions: the wheel smoke test cannot catch it, because the imports are inside functions. And the real targets now live in generate (`nthlayer_generate/dependencies/providers/`), so fixing the import path in place would make common import generate, a layering inversion. | medium | Move these three providers into generate, their only consumer (generate already re-exports them through shims). Or inject the dependency provider. Log provider exceptions instead of discarding them. | tyid |
| 10 | Versioning | SemVer discipline; API-diff gate | CHANGELOG.md: 48 releases and 5 majors between 2026-08-25 and 2026-12-20. 6.0.0 was cut for refusing one input and removing one warning class. `manifest.__all__` has 117 names. | Each major costs four consumer floor bumps and a release chain. Nothing in CI catches an accidental public-API break (ci.yml only runs pytest and ruff). | medium | Add an API-diff check (for example griffe `check` against the last tag) to CI, so breaks are deliberate. Batch refusals behind a deprecation window and cut majors on a schedule. Trim `__all__` to what consumers import. | none |
| 11 | HTTP clients | One retry policy | Four separate implementations: api_client.py:99-175; llm.py:166-222; clients/base.py:1-80 (tenacity plus circuitbreaker); governance_bridge/emitter.py:24, 191-216. The SDKs used by structured calls add their own retries. | Jitter, Retry-After handling, status sets and connection reuse all differ (llm.py uses a fresh `httpx.post` per call, llm.py:250, 303). | low | One small shared retry helper (policy object: idempotent-only, full jitter, Retry-After) used by all four. | none |
| 12 | LLM wrapper | Separate per-attempt timeout from total deadline | llm.py:211-215 uses `timeout` as both the per-request timeout and the total budget. | After a timeout the budget is already spent, so timeouts are never retried, despite the docstring at :126 (verified: `retry=3`, 1 request sent, 2.02 s). | low | Add a separate `deadline` (for example 2-3x the timeout), or document that timeouts are not retried. | none |
| 13 | CoreAPIClient | Connection pool lifecycle | api_client.py:163 calls `_reset_client()`, which closes the shared client (75-80) on any connect error. | Read in source, not verified: one coroutine's connect error closes the pool under other coroutines' in-flight requests. httpx pools already drop dead connections. | low | Do not close the shared client on a connect error. Recreate it only if it is closed. | none |
| 14 | CoreAPIClient | Timeouts; trace propagation | api_client.py:69-72 uses a single `timeout=30.0`. No headers are set. | No separate connect timeout (a dead host takes the full 30 s per attempt, times 4). No `traceparent` or correlation id, so a worker's core calls cannot be joined to core's logs. | low | `httpx.Timeout(30, connect=3)`. Inject W3C `traceparent` from the current OTel context (opentelemetry-api is already a dependency). | none |
| 15 | LLM wrapper | Fail loudly on partial output | llm.py:267-272 takes `content[0].text`. llm.py:321 can return `None` as `str`. `stop_reason` and `finish_reason` are never checked. | A response cut off at `max_tokens` is returned as complete text. A response whose first block is not text returns "". | low | Join all text blocks. Raise `LLMError` (or set a flag) when the response stopped at `max_tokens`. | none |
| 16 | Dead code | Keep the public surface to what is used | `governance_bridge/` (549 lines) and `config.py` (205 lines) have no importer in any member (grep across core, workers, bench, generate, adapter and the front door). | `config.py` promises "Unified configuration" that no component uses. `governance_bridge` is parked for opensrm-jmy.16. | low | Mark governance_bridge as parked (not exported) until jmy.16. Delete `config.py` or adopt it. | jmy.16 (parked) |
| 17 | Manifest loader | Refuse invalid arguments | loader.py:209-210: an unknown `format=` value falls back to the detected format. | A typo such as `format="v2"` is silently ignored. | low | Raise `ValueError` for an unknown `format`. | none |

## Verified by running
All runs used `uvx -q --from nthlayer-common==6.0.0 python -I <script>`, against local asyncio servers on 127.0.0.1:183xx and :18411. Scripts and data are in a local scratch directory

- CoreAPIClient probe (scripts/client_probe.py, `initial_backoff=0.1`):
  ```
  [drop POST] RAISED RemoteProtocolError: Server disconnected without sending a response. | server saw 1 requests
  [slow POST] ok=False status=0 error='connection_failed' | server saw 4 requests (POST /verdicts HTTP/1.1) gaps=[0.6, 0.7, 0.9]
  [503 POST] ok=False status=503 error='unavailable' | server saw 4 requests gaps=[0.1, 0.2, 0.4]
  [503 POST] ok=False status=503 error='unavailable' | server saw 4 requests gaps=[0.1, 0.2, 0.4]
  [429 GET] ok=False status=429 error='rate' | server saw 4 requests gaps=[0.1, 0.2, 0.4]   (server sent Retry-After: 5)
  [html500 GET] ok=False status=500 error='<html>boom</html>'
  ```
- Verdict serialization and ownership probe (scripts/misc_probe.py):
  ```
  unknown fields survive round trip: False False
  producer missing system: KeyError: 'system'
  producer is a string: TypeError: string indices must be integers, not 'str'
  confidence is a string: TypeError: '<=' not supported between instances of 'float' and 'str'
  type unknown: ACCEPTED verdict_type='not_a_type' conf=0.9
  llm_call groq base: https://api.groq.com/openai/v1
  structured_call groq parse: ('groq', 'llama-3.1-70b') -> client base: https://api.openai.com/v1/
  backstage provider: ModuleNotFoundError No module named 'nthlayer'
  ```
- Manifest probe (scripts/manifest_probe.py, opensrm spec/v2/schema.json vs `load_manifest`):
  ```
  m/minimal.yaml: schema errors=0 []
     parser: ManifestLoadError metadata.labels.tier is required. Set to: critical, high, standard, or low
  m/two_errors.yaml: schema errors=2 [('metadata/name', ...), ('spec/service/type', ...)]
     parser: ManifestLoadError Invalid type 'apii' in spec.service.type. Must be one of: ...
  m/badname.yaml: schema errors=1 [('metadata/name', "'Checkout_API' does not match ...")]
     parser: LOADED checkout-api | deps: 0 | warnings: []
  m/typo.yaml (spec.dependencis): schema errors=0 []
     parser: LOADED checkout-api | deps: 0 | warnings: []
  ```
- LLM timeout probe (scripts/llm_probe.py, server never answers, `timeout=2, retry=3`):
  ```
  LLMError [openai/gpt-x] Timeout after 2s
  requests sent: 1 elapsed: 2.02
  ```
- Dependency weight: the transitive closure of the runtime requirements is 52 distributions, and the installed site-packages is 86M. `import nthlayer_common` takes about 90 ms, most of it structlog through `errors`.

## Proposed decisions
**1. A write idempotency contract for the core API (client plus core).** Decision: every core create endpoint treats a replay with the same id and identical content as success (200, as `/changes` already does), and a replay with different content as 409 conflict. `CoreAPIClient` then retries POSTs on transport errors and 5xx under that contract, and anything still non-idempotent is listed explicitly and never retried after the request was sent. This is the at-least-once and idempotent-write half of the workers-event-triggered-reconcilers decision (opensrm-emlf), applied to the client every worker already uses. Main alternative: leave core as it is and stop retrying non-idempotent POSTs after a send. That is simpler, but it turns every transient blip into a lost write that the caller has to handle.

**2. Manifest validation at the boundary: schema first, then semantics.** Decision: `load_manifest` validates the v2 document against `spec/v2/schema.json` (vendored in the wheel; jsonschema moves from dev to runtime). It collects every error with its JSON path and refuses unknown keys outside `x-*`. Then it runs the existing parser for the semantic rules the schema cannot express. Divergences like those in opensrm-xktw become schema edits, settled once, plus a contract test over the spec examples. Main alternative: keep the parser as the only validator, add unknown-key warnings, and add a seam test asserting that schema-valid and parser-valid agree over a generated corpus. That costs no runtime dependency, but it keeps two definitions of v2 to hold in step.

**3. Split the heavy dependencies into extras (a coordinated major).** Decision: move `instructor`, `anthropic` and `openai` to `[llm]`, and `pagerduty` (and, where used, `tenacity` and `circuitbreaker`) to `[integrations]`. The lazy imports raise a clear install hint. Workers and generate declare the extras; core, bench and the adapter drop about 80 MB. Main alternative: keep a single install and only make the imports lazy. That avoids a major, but the supply-chain and CVE surface (opensrm-9uow.3 already pins pygments for rich) stays on every tier.

## Sources
- nthlayer-common/src/nthlayer_common/api_client.py; llm.py; llm_structured.py; clients/base.py; governance_bridge/emitter.py; config.py
- nthlayer-common/src/nthlayer_common/manifest/parser/loader.py, parser/v2.py
- nthlayer-common/src/nthlayer_common/verdicts/models.py, verdicts/serialise.py, cloudevents.py
- nthlayer-common/src/nthlayer_common/identity/ownership.py, identity/ownership_providers/{backstage,pagerduty,kubernetes}.py
- nthlayer-common/pyproject.toml, CHANGELOG.md, CLAUDE.md, docs/llm-interface.md, .github/workflows/{ci,release}.yml, tests/smoke/test_imports.py
- nthlayer-core/src/nthlayer_core/server.py:284-335, 551, 687, 732-784, 915
- nthlayer-bench/src/nthlayer_bench/sre/remediation_reject.py:282-298
- nthlayer-generate/src/nthlayer_generate/identity/ownership_providers/ (shims), nthlayer_generate/dependencies/providers/
- opensrm/spec/v2/schema.json, opensrm/spec/v2/examples/minimal.yaml
- Beads: opensrm-xktw, tyid, ta0m, ely6, jmy.16, emlf; decision nthlayer/docs/superpowers/decisions/workers-event-triggered-reconcilers.md
- Practice: RFC 9110 §9.2.2 (idempotent methods); AWS Architecture Blog, "Exponential Backoff and Jitter"; RFC 9110 §10.2.3 (Retry-After); W3C Trace Context; SemVer 2.0.0
