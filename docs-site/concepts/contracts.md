---
sources:
  symbol:
    - nthlayer-workers/src/nthlayer_workers/correlate/worker.py::CorrelateContractModule
    - nthlayer-workers/src/nthlayer_workers/correlate/worker.py::_slos_of_kind
    - nthlayer-workers/src/nthlayer_workers/correlate/worker.py::_judge_availability
    - nthlayer-workers/src/nthlayer_workers/correlate/worker.py::_judge_latency
---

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

Two more checks in the registry, a critical dependency with no contract and whether the critical dependency chain can support the service's own promise, only look at dependencies marked critical. v2 has no way to mark a dependency critical (the parser refuses `criticality`), so for a v2 manifest they do not run.

All registry findings are warnings, not errors. A file in the directory that does not load is reported as a warning, and its contracts are not in the registry.

## At run time: correlate's contract module

`nthlayer-workers serve` (nthlayer-workers) runs `correlate.contract` every hour by default (`--contract-interval`, seconds). For each manifest core serves that has contracts, it compares the promised availability and latency with what Prometheus shows, and when a promise is missed it submits a `contract_divergence` assessment to core.

As of nthlayer-workers 9.7.0:

- `promise.availability` is compared with the good ratio of each of the service's availability SLOs, whatever their names, over that SLO's own window. The ratio comes from the error budget rules that nthlayer-generate writes, so with those rules not loaded in Prometheus nothing is reported. If several SLOs miss the promise, the lowest is reported. A judgment SLO is not an availability SLO here.
- `promise.latency_p99: 500ms` is read as "99% of requests finish within 500 ms", and judged by the service's latency SLOs (nthlayer-core 5.9.0 or later, which serves each one's bound). Under 99% within 500 ms or longer breaks the promise. 99% or more within 500 ms or less keeps it, if every latency SLO could be read. Any other reading says nothing about it, so give the SLO the promise's own bound to have it judged every time. In the assessment, `observed` is the share of requests, from 0 to 1, and `within_ms` the SLO's bound.

A latency SLO's bound must be a bucket of the service's histogram (`le="0.5"` for `500ms`), on every instance and for the whole window. With no such bucket the share is 0, which counts as not judged. With the bucket for only part of that, the share reads low, and a kept promise can be reported as broken.

A promise that could not be compared is logged as `contract_promise_not_judged`, with the reason. Divergences stored by a version before 9.1.2 are not reliable: they were read from the wrong numbers ([upgrade notes](https://github.com/rsionnach/nthlayer-workers/blob/main/docs/upgrading-9.0.md)).

Throughput promises are not checked. Correlate's topology module checks the other side: with `--tempo-endpoint` set, it compares each dependency's `expected_availability` and `expected_latency_p99` with the traces between the two services, and reports a miss in its `topology_drift` assessment.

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
- nthlayer-common: `src/nthlayer_common/manifest/parser/v2.py:1099-1172` (contracts), `:1299-1371` in 6.6.0 (dependencies; `critical` is always false)
- nthlayer-generate: `src/nthlayer_generate/specs/contracts.py:51-183` (`ContractRegistry`, warnings only), `:228-263` (expectation vs promise), `:266-330` (critical-only checks); `src/nthlayer_generate/cli/validate.py:57-70`; `src/nthlayer_generate/demo.py:636` (`--registry-dir`)
- nthlayer-generate: `src/nthlayer_generate/specs/validator.py:370-377` (registry warnings added to validate's output)
- nthlayer-workers 9.7.0: `src/nthlayer_workers/correlate/worker.py` (`CorrelateContractModule`, `_slos_of_kind`, `_judge_availability`, `_judge_latency`), `docs/upgrading-9.0.md` (9.1.2, 9.7); `_check_guarantee_mismatches` (dependency expectations against trace edges)
- nthlayer-core 5.7.0: `src/nthlayer_core/catalogue.py` (`_dependency_to_dict`: expectations served as `slo`; `GET /manifests/checkout-api` run 2026-12-30); nthlayer-workers: `src/nthlayer_workers/cli.py` (interval, default 3600)
- `validate --registry-dir` output and label excerpts: published nthlayer-generate 7.2.3, run 2026-12-28 on `docs-site/examples/`
