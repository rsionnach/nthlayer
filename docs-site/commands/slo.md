# nthlayer slo

`nthlayer slo` (from nthlayer-generate) prints the SLOs a manifest declares, with the error budget each target allows, and with `collect` queries Prometheus for the budget actually left. It is a quick look from a terminal; the error budgets NthLayer acts on are computed at runtime by [nthlayer-workers](../runtime/workers.md) from the recording rules generate writes.

Each subcommand takes a service **name**, not a file. Without `--file` it looks for `services/<name>.yaml`, then `examples/services/<name>.yaml`, relative to the current directory.

## Usage

```
usage: nthlayer slo [-h] {show,list,collect} ...

    show               Show SLO details and budget
    list               List all SLOs
    collect            Collect metrics and calculate error budget
```

| Subcommand | Arguments and flags |
|---|---|
| `show` | `service`, `--file FILE` |
| `list` | none: scans `services/*.yaml` and `examples/services/*.yaml` |
| `collect` | `service`, `--file FILE`, `--prometheus-url URL` (or `NTHLAYER_PROMETHEUS_URL`, default `http://localhost:9090`) |

## show

```bash
nthlayer slo show checkout-api --file examples/checkout-api.yaml
```

```
SLO: checkout-availability
  Objective: 99.95%
  Window: 30d
  Error Budget: 21.6 minutes (0.05%)

  Indicator: availability

SLO: checkout-latency-p99
  Objective: 99.0%
  Window: 30d
  Error Budget: 432.0 minutes (1.00%)

  Indicator: latency
  Query: (sum(rate(http_request_duration_seconds_bucket{service="c...

────────────────────────────────────────────────────────────────────────────────
Total: 2 SLO(s) defined
```

For `examples/refund-approver.yaml` it also lists the two [judgment SLOs](../concepts/judgment-slos.md), with the ratio complemented into an objective: `maximum_reversal_rate: 0.05` shows as `Objective: 95.0%`, `Window: 7d`. They are labeled `Indicator: judgment (reversal_rate)` and `judgment (high_confidence_failure)`.

## list

```bash
nthlayer slo list
```

With `checkout-api.yaml`, `refund-approver.yaml` and `slos/` under `services/`:

```
Service                   SLO                  Objective    Window    
----------------------------------------------------------------------
checkout-api              checkout-availability 99.95        30d       
checkout-api              checkout-latency-p99 99.0         30d       
refund-approver           refund-approver-availability 99.9         30d       
...
Total: 6 SLO(s)
```

## collect

```bash
nthlayer slo collect checkout-api --file examples/checkout-api.yaml --prometheus-url http://127.0.0.1:9
```

```
Prometheus: http://127.0.0.1:9

[-] SLO: checkout-availability (99.95%)
    Window: 30d rolling
    Error: No query defined in SLO indicator

[E] SLO: checkout-latency-p99 (99.0%)
    Window: 30d rolling
    Error: All connection attempts failed

------------------------------------------------------------
Summary: 0/2 SLOs healthy
```

Nothing listened at that address. An SLO needs a query to be measured: here the inline availability SLO declares no indicator, so only the latency SLO from `slos/checkout-latency-p99.yaml` is queried.

## Exit codes

| Code | When |
|---|---|
| 0 | `show` printed; `list` printed and every manifest loaded; `collect` measured at least one SLO and every query it ran was answered |
| 1 | No manifest found for the name, it does not load, or it has no SLOs; `list`: a manifest failed to load; `collect`: a query failed or returned no data, or no SLO was measured |

## Limits

- `collect` reports an SLO with no query of its own but does not count it, so exit `0` means the SLOs it could query were answered, not that every SLO was measured, nor that their budgets are healthy.
- `show` on a manifest with no SLOs suggests srm/v1 and legacy shapes; write srm/v2 instead (see [SLOs](../concepts/slos.md)).

## Sources

- nthlayer-generate 7.2.3, run 2026-12-28: `nthlayer slo --help` and each subcommand's `--help`; `show` on `docs-site/examples/checkout-api.yaml` and `refund-approver.yaml`, `show` without `--file`, `list` with and without `services/` and with a manifest that does not load, `collect` with the default URL and an unreachable one
- nthlayer-generate: `src/nthlayer_generate/cli/slo.py:95-199` (show; `services/` and `examples/services/` at `:115-116`, not found or load error return 1 at `:121-133`, no SLOs: v1 and legacy hints and return 1 at `:137-151`), `:202-292` (list: load failures printed and exit 1 at `:255-258`, `:292`), `:295-396` (collect: default URL at `:308`, exit code at `:388-396`), `:545-571` (flags)
