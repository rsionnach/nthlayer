# Contracts and dependencies

OpenSRM v2 keeps the idea of contracts and assumptions, split into two blocks that mirror each other:

- `spec.contracts`: what this service promises the services that call it, per API operation.
- `spec.dependencies`: what this service expects from the services it calls. These are its assumptions, written down.

Where one service's expectation is higher than its dependency's promise, the caller is exposed. NthLayer checks that at build time, from the manifests, and at run time, against Prometheus.

## A contract

From `checkout-api.yaml`:

```yaml
  contracts:
    - name: checkout-session-api
      api_ref:
        openapi: "./api/checkout-api.yaml"
        operation_id: "createSession"
      promise:
        availability: 0.999
        latency_p99: 500ms
        throughput: 5000rps
      conditions:
        - "Callers authenticate with a valid service token"
        - "Idempotency-Key header present on all POST requests"
      ...
      contract_owner: "group:default/checkout-platform"
```

`contracts` is a list: one service can promise different things on different operations. A contract is not an SLO. checkout-api's internal availability SLO is 0.9995; its contract promises 0.999. The gap is margin the service can spend without breaking a promise. Details: [AUTHORING §4.6](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#46-contracts--what-you-promise-callers) and [§6.1](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#61-contracts-and-slo-are-different-things).

## A dependency

```yaml
  dependencies:
    - service: "component:default/payment-service"
      contract_ref: "contract:payments/payment-authorisation-api"
      expected_availability: 0.999
      expected_latency_p99: 500ms
      fallback:
        type: fail_closed
        description: "Reject the checkout rather than confirm an unpaid session"
```

NthLayer matches a dependency to another manifest by the name in the entity ref, here `payment-service`. v2 has no `critical:` flag; `fallback` says what happens when the dependency fails. Details: [AUTHORING §4.7](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#47-dependencies--what-you-expect-from-others).

## At build time: `validate --registry-dir`

`nthlayer validate` (nthlayer-generate) takes a directory of manifests as a contract registry. It registers every contract in it by service name, then checks the manifest you name against them:

```console
$ nthlayer validate checkout-api.yaml --registry-dir .
...
Contract registry: .
Registered contracts: 2

✓ Valid service definition
...
```

The check that applies to v2 manifests: a dependency whose `expected_availability` is higher than the weakest `promise.availability` among the dependency's contracts gets a warning. Here neither dependency has a manifest in the directory, so there is nothing to compare and no warning.

Two more checks in the registry, a critical dependency with no contract and whether the critical dependency chain can support the service's own promise, only look at dependencies marked critical. The v2 parser marks one critical only from a `criticality` key the v2 schema does not define, so for a manifest written to the schema they do not run.

All registry findings are warnings, not errors. A file in the directory that does not load is reported as a warning, and its contracts are not in the registry.

## At run time: correlate's contract module

`nthlayer-workers serve` (nthlayer-workers) runs `correlate.contract` every hour by default (`--contract-interval`, seconds). For each manifest core serves that has contracts, it compares the promise with what Prometheus shows over 30 days, and when a promise is missed it submits a `contract_divergence` assessment to core.

What it compares with what, from the code:

- `promise.availability` against the indicator query of the service's SLO named exactly `availability`. checkout-api's SLO is named `checkout-availability`, so its availability promise is not checked.
- `promise.latency_p99` against the indicator query of the service's latency SLO, read as seconds. A latency SLO written as a good/total ratio, like `checkout-latency-p99`, has a ratio as its indicator query, not a latency, so this comparison does not measure p99 for it.

Throughput promises are not checked. Correlate's topology module has a check of dependency expectations against trace edges, but core's manifest API serves each dependency's name, type and critical flag only, without `expected_*`, so that check has nothing to compare.

## Metric assumptions in generated rules

Generated queries assume the metric labels below. Declare the metrics in `spec.instrumentation.required_metrics` ([AUTHORING §4.8](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#48-instrumentation--what-the-service-must-emit)) so the assumption is written next to the SLOs that depend on it. From checkout-api's generated rules:

| Assumption | Seen in |
|---|---|
| A `service` label equal to the service name | `http_requests_total{service="checkout-api"}` |
| HTTP status in a `status` label; 5xx is failure | `status!~"5.."` (good), `status=~"5.."` (errors) |
| A latency histogram with `le` buckets | `http_request_duration_seconds_bucket{...,le="0.3"}` |

A metric that does not carry these labels returns nothing, and the SLO shows as not evaluable ([SLOs](slos.md#alerts-an-slo-you-cannot-evaluate)).

## Sources

- opensrm: `spec/v2/AUTHORING.md` §4.6-4.7 (lines 428-492), §6.1; `spec/v2/schema.json` (`Contract`, `Dependency`: no `critical` or `criticality`); `OPENSRM-CORE-v2.md` §6 (lines 514-597)
- nthlayer-common: `src/nthlayer_common/manifest/parser/v2.py:1099-1172` (contracts), `:1180-1245` (dependencies; name from entity ref at `:1193`, `critical` only from `criticality` at `:1211-1222`)
- nthlayer-generate: `src/nthlayer_generate/specs/contracts.py:51-175` (`ContractRegistry`, warnings only), `:220-255` (expectation vs promise), `:258-330` (critical-only checks); `src/nthlayer_generate/cli/validate.py:57-70`; `src/nthlayer_generate/demo.py:612` (`--registry-dir`)
- nthlayer-generate: `src/nthlayer_generate/specs/validator.py:263-271` (registry warnings added to validate's output)
- nthlayer-workers: `src/nthlayer_workers/correlate/worker.py:527-660` (`correlate.contract`), `:403,449-500` (dependency guarantee check)
- nthlayer-core: `src/nthlayer_core/catalogue.py:176-183` (dependencies served without expectations), `src/nthlayer_workers/cli.py:56,149` (interval, default 3600)
- nthlayer-common: `src/nthlayer_common/manifest/openslo/parser.py:197-201,240` (ratio indicator query; latency type)
- `validate --registry-dir` output and label excerpts: published nthlayer-generate 5.0.14 on `docs-site/examples/`
