# The OpenSRM manifest

NthLayer reads one file per service: an OpenSRM v2 manifest. It says who owns the service, what kind of service it is, what reliability it targets, what it promises callers and what it expects from its dependencies. `nthlayer-generate` compiles it into Prometheus rules and dashboards, and the runtime reads the same file through `nthlayer-core`. See the [architecture hub](../architecture/index.html) for where it sits in the loop.

This page covers what you need to read a manifest. The field-by-field guide is the spec's [AUTHORING.md](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md); the validator is its [schema.json](https://github.com/rsionnach/opensrm/blob/main/spec/v2/schema.json).

## The envelope

A manifest uses the Backstage `apiVersion`/`kind`/`metadata`/`spec` shape. Both header values are constants:

```yaml
apiVersion: opensrm.nthlayer.io/v2
kind: ServiceManifest
metadata:
  name: checkout-api
  namespace: default
  annotations:
    backstage.io/component-ref: "component:default/checkout-api"
  labels:
    domain: commerce
    tier: critical
```

`metadata.labels.tier` is a free-form label as far as the schema goes. NthLayer reads it, refuses a value it does not know, and uses `standard` when it is absent. See [Service tiers](tiers.md). Details: [AUTHORING §2](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#2-the-envelope).

## `owner` and `service`

The two required blocks. Owners are Backstage entity references, never bare team names. Only `owner.group` is required.

```yaml
spec:
  owner:
    group: "group:default/sre-checkout"
    escalation: "group:default/sre-on-call"
    technical_contact: "user:default/priya.raman"

  service:
    name: checkout-api
    type: api
    description: "Creates and confirms customer checkout sessions"
```

NthLayer takes the team name from the group ref (`sre-checkout` here) and puts it on generated alerts as the `team` label.

`service.type` is one of six values: `api`, `worker`, `stream`, `ai-gate`, `batch`, `database`, or a custom type with an `x-` prefix. Only `ai-gate` may declare judgment SLOs. Details: [AUTHORING §3.1](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#31-the-type-field), [§4.1](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#41-owner-required), [§4.2](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#42-service-required).

## `slo`: classical SLOs

A list of OpenSLO v1 documents, inline or by `$ref` to a file beside the manifest:

```yaml
  slo:
    - apiVersion: openslo/v1
      kind: SLO
      metadata:
        name: checkout-availability
      spec:
        service: checkout-api
        objectives:
          - displayName: "99.95% of checkout sessions served successfully"
            target: 0.9995
    - $ref: "./slos/checkout-latency-p99.yaml"
```

Targets are ratios (`0.9995`), never percentages. NthLayer refuses a `$ref` that resolves outside the manifest's directory. What generate builds from these: [SLOs and error budgets](slos.md). Details: [AUTHORING §4.3](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#43-slo--classical-slos).

## `judgment_slo`: decision quality

For an `ai-gate`, judgment SLOs measure whether its decisions hold up, not just whether it answered. From `refund-approver.yaml`:

```yaml
  judgment_slo:
    - service: refund-approver
      judgment_type: reversal_rate
      measurement:
        window: 7d
        source: lineage
      target:
        maximum_reversal_rate: 0.05
      breach_actions:
        - notify: "group:default/trust-and-safety"
        - create_case:
            priority: P2
```

See [Judgment SLOs](judgment-slos.md). Details: [AUTHORING §4.4](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#44-judgment_slo--decision-quality-slos) and [§5](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#5-the-five-judgment-slo-types).

## `contracts` and `dependencies`

`contracts` is what the service promises its callers, per API operation. `dependencies` is what it expects from the services it calls. They mirror each other:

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

v2 has no `critical:` flag on a dependency; `fallback` says what happens when it fails. What NthLayer checks and measures: [Contracts and dependencies](contracts.md).

## Other blocks

- `judgment_threshold`: bounds on error magnitudes, such as variance across customer segments ([AUTHORING §4.5](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#45-judgment_threshold--bounds-on-error-magnitudes)).
- `instrumentation`: the metrics, traces, logs and events the service must emit ([AUTHORING §4.8](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#48-instrumentation--what-the-service-must-emit)).
- `template`: shared defaults a manifest extends ([AUTHORING §4.9](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#49-template--shared-defaults)).

## Check a manifest

`nthlayer validate` (nthlayer-generate) loads the manifest the way generate does:

```console
$ nthlayer validate checkout-api.yaml
...
✓ Valid service definition

Service: checkout-api
Resources: 4

✓ Ready to generate SLOs
```

`validate` checks the file against the v2 schema and then loads it. The spec's own `validate.sh` checks the schema alone ([AUTHORING §8](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#8-validating-your-manifest)).

## srm/v1 manifests

srm/v1 is deprecated. `nthlayer migrate-manifest` (nthlayer-generate) upgrades a v1 file to v2, writing `*.v2.yaml` beside it, or printing it with `--dry-run`. Some v1 fields have no v2 home (v1 `critical: true` becomes a `fallback` you write yourself), so read [AUTHORING §7](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#7-migrating-from-v1) before you migrate.

## Full examples

- [`checkout-api.yaml`](../examples/checkout-api.yaml): an `api` service with classical SLOs, a contract and two dependencies.
- [`refund-approver.yaml`](../examples/refund-approver.yaml): an `ai-gate` with judgment SLOs and thresholds.

## Sources

- opensrm: `spec/v2/AUTHORING.md` §2 (lines 77-118), §3.1 (184-240), §4.1-4.3 (246-300), §4.7 (467-492), §7.5 (1350-1390)
- opensrm: `spec/v2/schema.json` (`Dependency`, `Contract` definitions; no `tier` key)
- nthlayer-common: `src/nthlayer_common/manifest/parser/v2.py:161-166` (envelope check), `:246` (owner required), `:250-268` (tier), `:230-240` (service type required), `:1180-1245` (dependencies)
- nthlayer-common: `src/nthlayer_common/manifest/models.py:39-44` (accepted tier values)
- nthlayer-common: `src/nthlayer_common/manifest/parser/v2.py:405-431` (team from the owner group ref), `src/nthlayer_common/manifest/parser/_refs.py:93` (`$ref` outside the manifest's directory refused)
- `team: sre-checkout` on alerts: `alerts.yaml` from `nthlayer apply checkout-api.yaml`, published nthlayer-generate 7.2.3, run 2026-12-28
- `nthlayer validate` and `nthlayer migrate-manifest --help` output: published nthlayer-generate 7.2.3, run 2026-12-28
