# Technology templates

nthlayer-generate bundles templates for common technologies: dashboard panels, Prometheus alert rules and Loki log patterns. This page lists what exists in nthlayer-generate 5.0.14 and how a v2 manifest selects it.

**The short version.** A v2 manifest selects templates by its service type, `spec.service.type`. It cannot select a dependency's technology: the v2 schema has no field for it (opensrm-fyo4). So for a v2 manifest the dependency templates below are listed but not reachable.

## Selected by service type

`spec.service.type` is required in v2 and takes `api`, `worker`, `stream`, `ai-gate`, `batch`, `database` or an `x-` extension ([AUTHORING.md](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md)). Three generators read it:

| Generator | Templates | Types without one |
|---|---|---|
| Dashboard health panels (`apply`, [generate-dashboard](../commands/generate-dashboard.md)) | `api` (also `http`, `web`, `service`, `x-web`): HTTP request rate, error rate, latency. `worker` and `stream` have their own. | Fall back to the HTTP panels. |
| Loki service alerts ([generate-loki-alerts](../commands/generate-loki-alerts.md)) | `api`, `worker`, `stream`: the three application log patterns | Fall back to the application patterns. |
| Metric recommendations ([recommend-metrics](../commands/recommend-metrics.md)) | `api`, `worker`, `gateway`, `grpc`, `cache`, `queue-consumer`, `database-client`, and aliases | Fall back to `api`. There is no ai-gate or stream metric template (opensrm-8sa6). |

For `checkout-api.yaml` (type `api`) the dashboard's health row is `Request Rate`, `Error Rate`, `Request Latency (p95)`. `refund-approver.yaml` (type `ai-gate`) gets the same row by fallback.

## Selected by dependency technology

These are the templates a dependency's technology would select:

**Dashboard panels** (`TECHNOLOGY_TEMPLATES`): `postgres`/`postgresql`, `mysql`/`mariadb`, `mongodb`/`mongo`, `redis`, `kafka`/`redpanda`, `rabbitmq`/`rabbit`, `nats`, `pulsar`, `elasticsearch`/`elastic`, `kubernetes`/`k8s`, `etcd`, `consul`, `nginx`, `haproxy`, `traefik`.

**Prometheus alerts** ([generate-alerts](../commands/generate-alerts.md)): 46 rule files adapted from [awesome-prometheus-alerts](https://github.com/samber/awesome-prometheus-alerts) (CC BY 4.0), in twelve groups: brokers (kafka, nats, pulsar, rabbitmq), databases (cassandra, clickhouse, couchdb, elasticsearch, mongodb, mysql, postgres, redis, sql-server), proxies (apache, caddy, haproxy, nginx, traefik), orchestrators (istio, kubernetes, linkerd, nomad), infrastructure (consul, coredns, etcd, vault, zookeeper), observability (cortex, loki, prometheus, promtail, thanos), and cicd, runtimes, security, storage and systems. `pg`, `postgresql`, `mariadb`, `mongo` and `k8s` are accepted as aliases.

**Loki log patterns** ([generate-loki-alerts](../commands/generate-loki-alerts.md)): `postgresql`/`postgres`/`pg`, `mysql`/`mariadb`, `redis`, `kafka`, `kubernetes`/`k8s`, `mongodb`/`mongo`, `elasticsearch`/`elastic`, `rabbitmq`/`rabbit`, `nginx`, `nats`, `pulsar`, `haproxy`, `traefik`, `etcd`, `consul`.

**The alert rule files are missing from the published 5.0.14 package** (opensrm-ekx5). They are in the nthlayer-generate repository, but the package build declares no package data, so the installed package has no `alerts/templates/` directory. Any dependency alert fails with `Error loading alerts - [Errno 2] No such file or directory`, and the run continues without it.

## Why v2 dependencies select nothing (opensrm-fyo4)

A v2 dependency is an entity reference plus what you expect of it:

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

The schema's `Dependency` has `service`, `contract_ref`, `expected_availability`, `expected_latency_p99` and `fallback`, and nothing that names a technology. The spec says a database is shown by the entity ref's kind, `resource:` rather than `component:` ([AUTHORING.md §7.5](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#75-dependencies-lose-critical-and-type)). nthlayer-common does not read the kind. It loads every v2 dependency as type `api`, and generate maps an `api` dependency to no technology.

The v2 parser does read a `type` key on a dependency, which the schema does not declare. With `type: cache` or `type: queue`, generate guesses the technology from the dependency's name (`redis`, `memcached`; `kafka`, `rabbitmq`, `sqs`) and otherwise defaults to `redis` or `kafka`. `type: database` still selects nothing, because v2 has no key for a database's technology. That key is the disagreement opensrm-fyo4 records: do not rely on it until the bead decides whether the schema or the parser moves.

## Sources

- opensrm: `spec/v2/schema.json` (`definitions.Dependency`, `definitions.ServiceType`), `spec/v2/AUTHORING.md` §7.5
- nthlayer-common: `src/nthlayer_common/manifest/parser/v2.py:1180-1245` (`type` defaults to `api`, line 1209; the ref kind is not kept)
- nthlayer-generate: `src/nthlayer_generate/specs/helpers.py:14-70` (dependency technology)
- nthlayer-generate: `src/nthlayer_generate/dashboards/templates/__init__.py:42-79` (dashboard templates)
- nthlayer-generate: `src/nthlayer_generate/dashboards/builder_sdk.py:358-370` (service-type fallback to HTTP)
- nthlayer-generate: `src/nthlayer_generate/dashboards/manifest_builder.py:26-42` (no v2 technology key), `:149-205`
- nthlayer-generate: `src/nthlayer_generate/alerts/templates/` (46 files), `alerts/loader.py:85-110` (aliases)
- nthlayer-generate: `src/nthlayer_generate/loki/templates.py:839-878`
- nthlayer-generate: `src/nthlayer_generate/metrics/templates/registry.py:22-43`, `metrics/recommender.py:65-68`
- nthlayer-generate: `pyproject.toml:179-183` (no package data); the installed 5.0.14 package has no `alerts/templates/`
- Real output: 5.0.14 `apply` dashboards for both examples; `generate-alerts` against a scratch copy of `checkout-api.yaml` with a `type: cache` dependency (the missing-file error)
