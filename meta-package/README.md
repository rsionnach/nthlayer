# nthlayer

**Your dashboards say it's up. NthLayer tells you whether it was right.**

NthLayer records decisions that no test can check (an AI SRE's triage, an approval, a release), waits for the outcome, and turns how often they hold up into judgment SLOs and alerts in the Prometheus and Grafana you already run. See [nthlayer.io](https://nthlayer.io).

This package is a meta-package that installs all four tiers:

- **`nthlayer-core`** (Tier 1) — reliability-critical state, verdicts, assessments, manifests, change-freezes (HTTP API server)
- **`nthlayer-workers`** (Tier 2) — observe / measure / correlate / respond / learn worker modules
- **`nthlayer-bench`** (Tier 3) — operator interface (Textual TUI)
- **`nthlayer-generate`** — manifest compiler and CI/CD generator (specs → Grafana dashboards, Prometheus alerts, SLOs, recording rules, Backstage entities)

## Installation

```bash
pip install nthlayer
```

This installs all four sub-packages at the newest releases within each one's
current major version (core 5.x, workers 9.x, bench 1.x, generate 7.x). A new
major of any tier needs a new meta-package release.

## ⚠️ Upgrading to 7.0.0: workers 9 runs a module only while it holds a lease

`pip install nthlayer` now installs nthlayer-workers 9.x. Several workers
processes can share one core, and each module runs in one of them at a time:

- **workers 9:** a process takes a lease in core for each module and stands by
  for a module another process holds. It needs nthlayer-core 5.3.0 or later.
  With an older core no module runs, and the log says `lease_unsupported`. If
  core runs on another host, upgrade it first.
- Stop the old workers before starting the new ones. Workers 8.x takes no
  lease, so both would run every module.
- A workers process that was killed waits up to 35 seconds for its old leases
  to expire when it starts again. After a clean stop there is no wait.
- Give each process its own `--instance-id`.
- Not ready? Pin `nthlayer<7`, which keeps workers 8.x.

Details:
[upgrading to 9.0](https://github.com/rsionnach/nthlayer-workers/blob/main/docs/upgrading-9.0.md)
and the release notes for
[nthlayer-workers 9.0.0](https://github.com/rsionnach/nthlayer-workers/releases/tag/v9.0.0).

## ⚠️ Upgrading to 6.0.0: workers 8 removes respond's approval server

`pip install nthlayer` now installs nthlayer-workers 8.x. It removes a command
and changes which approvals count:

- **workers 8:** `python -m nthlayer_workers.respond serve` (it called itself
  `nthlayer-respond serve`), an approval server on `0.0.0.0:8090` with no
  authentication, is removed. If you ran it, decide its incidents with
  `python -m nthlayer_workers.respond approve <incident>` or
  `reject <incident> --reason <why>`. The Bench shows only the incidents
  `nthlayer-workers serve` opened in core.
- With `RESPOND_APPROVED_ACTIONS` on (default off), `nthlayer-workers serve`
  counts an approval only when core stamped it with the principal that made it
  (`recorded_by`):
  - Core with a tokens file (`NTHLAYER_CORE_TOKENS_FILE`,
    [format](https://github.com/rsionnach/nthlayer-core/blob/main/docs/deploying.md#authentication))
    takes approvals only from an `operator` token. Give one to each person who
    approves: `NTHLAYER_CORE_TOKEN=<token> nthlayer-bench`. Set the same
    variable for the workers, which refuse to start without it, to a `writer`
    token, never `operator`.
  - Core without one lets anyone who can reach it approve.
- An approval stored before core stamped records no longer counts, and the
  Bench cannot approve the same proposal twice, whatever the workers guide
  says. Reject the proposal in the Bench (`x`) and handle that incident by hand.
- Not ready? Pin `nthlayer<6`, which keeps workers 7.x.

Details: the workers guide,
[upgrading to 8.0](https://github.com/rsionnach/nthlayer-workers/blob/main/docs/upgrading-8.0.md),
and the release notes for
[nthlayer-workers 8.0.0](https://github.com/rsionnach/nthlayer-workers/releases/tag/v8.0.0).

## ⚠️ Upgrading to 5.0.0: workers 7 escalates an approved action it cannot verify

`pip install nthlayer` now installs nthlayer-workers 7.x. It matters only with
`RESPOND_APPROVED_ACTIONS` on (default off):

- **workers 7:** an approved action whose call succeeded resolves its
  incident only when its `verify_after` check passes
  ([upgrading to 7.0](https://github.com/rsionnach/nthlayer-workers/blob/main/docs/upgrading-7.0.md)):
  - a failed, empty or missing check escalates it (`verification_failed`);
  - an unfilled `{{variable}}` refuses the call (`execution_failed`);
  - the packaged `rollback` is a stub that escalates (`stub_binding`);
  - variables in a URL are percent-encoded, and each call sends
    `Idempotency-Key: <approval id>`.

  Write verify queries as boolean comparisons (`< bool 0.01`).
- Not ready? Pin `nthlayer<5`, which keeps workers 6.x.

Details: the release notes for
[nthlayer-workers 7.0.0](https://github.com/rsionnach/nthlayer-workers/releases/tag/v7.0.0).

## ⚠️ Upgrading to 4.0.0: core requires auth off loopback, checks fail closed

`pip install nthlayer` now installs nthlayer-core 5.x, nthlayer-workers 6.x
and nthlayer-generate 7.x. Each is a new major because something that used to
pass quietly now stops:

- **core 5:** `nthlayer-core serve` binds 127.0.0.1 by default. A non-loopback
  bind (the container image's `--host 0.0.0.0` included) refuses to start,
  exit 2, unless `NTHLAYER_CORE_TOKENS_FILE` names a tokens file or
  `--insecure-no-auth` is passed. With a tokens file every route but `/health`
  needs `Authorization: Bearer <token>`. Write and mount a tokens file, or
  pass `--insecure-no-auth` on a trusted network.
- **workers 6:** `nthlayer-workers gate` exits 1 where it used to approve: no
  reading, stale readings, an unknown or missing tier
  ([upgrading to 6.0](https://github.com/rsionnach/nthlayer-workers/blob/main/docs/upgrading-6.0.md)).
- **generate 7:** `validate-spec`, `validate-slo`, `alerts evaluate`,
  `slo collect`, `slo list` and `lint` exit nonzero when they checked nothing
  (no legacy spec, no measurements, no Prometheus URL, no data, no rule files).
  `alerts evaluate` drops `--prometheus-url`, `--dry-run` and `--no-notify`;
  `alerts test` drops `--prometheus-url` and `--no-notify`.
- Not ready? Pin `nthlayer<4`, which keeps core 4.x, workers 5.x and
  generate 6.x.

Details: the release notes for
[nthlayer-core 5.0.0](https://github.com/rsionnach/nthlayer-core/releases/tag/v5.0.0),
[nthlayer-workers 6.0.0](https://github.com/rsionnach/nthlayer-workers/releases/tag/v6.0.0)
and
[nthlayer-generate 7.0.0](https://github.com/rsionnach/nthlayer-generate/releases/tag/v7.0.0).

## ⚠️ Upgrading to 3.0.0: `nthlayer apply` fails when requested work did not happen

`pip install nthlayer` now installs nthlayer-generate 6.x. `nthlayer apply`
exits 1 when anything it was asked to do did not happen: a generator that
fails, an `--only` type the manifest does not produce, a metric-discovery
error, or a `--push-grafana`, `--push-ruler` or `--lint` that could not run.
These used to print a warning and exit 0, so a pipeline that relied on that
now fails.

- Drop the flag (or the `--only` type) that asks for what cannot happen.
- A failing generator or a metric-discovery error is now a real failure: fix
  it, as its error output says.
- Not ready? Pin `nthlayer<3`, which keeps generate 5.x.

Details: the
[nthlayer-generate 6.0.0 release notes](https://github.com/rsionnach/nthlayer-generate/releases/tag/v6.0.0).

## ⚠️ Upgrading to 2.0.0: generate 5 reads the `nthlayer_*` series

`pip install nthlayer` now installs nthlayer-generate 5.x. Its judgment
recording rules read the Prometheus series the OpenSRM Telemetry Addendum
(A1 §4.5) names (`nthlayer_decisions_total`, `nthlayer_reversals_total`,
`nthlayer_decision_confidence`, `nthlayer_calibration_ece`,
`nthlayer_calibration_brier`, `nthlayer_feedback_latency_seconds`) in place of
the `ai_gate_*` names, with no fallback. **Export the new names**, or those
rules read no data.

- One exception: `ai_gate:high_confidence_failure:ratio` still reads
  `ai_gate_decisions_total` with its `confidence_bucket` and `outcome` labels,
  so keep exporting that series while you use that rule.
- Recording-rule output names (`ai_gate:...`, `service:ai_gate_...`) do not
  change.
- Not ready to export the new names? Pin `nthlayer<2`, which keeps generate 4.x.

The old-to-new table is in the
[nthlayer-generate README](https://github.com/rsionnach/nthlayer-generate#readme),
section "Upgrading to 5.0.0: judgment rules read the `nthlayer_*` series".

## ⚠️ Upgrading to 2.0.0: workers 5 sends measure's verdicts in the canonical shape

`pip install nthlayer` also installs nthlayer-workers 5.x. Measure's
`quality_breach` and `autonomy_change` verdicts are now the one verdict shape
every producer sends (`nthlayer_common.verdicts.Verdict.to_dict`): the values
that sat under a top-level `data` key move to `metadata.custom.<key>`, and the
human summary to `subject.summary`.

- Core, bench and the workers' own respond and learn read the new shape;
  nothing to change if you only run the tiers.
- **If you read these verdicts from core yourself by `data.<key>`, read
  `metadata.custom.<key>` and `subject.summary`**, falling back to `data` for
  verdicts written before the upgrade.
- Not ready? Pin `nthlayer<2`, which keeps workers 4.x (and generate 4.x).

The full table is nthlayer-workers'
[Upgrading to nthlayer-workers 5.0](https://github.com/rsionnach/nthlayer-workers/blob/main/docs/upgrading-5.0.md).

## When to install the meta-package vs. individual components

For most production deployments, install the **specific tier(s) you need** rather than the meta-package:

```bash
pip install nthlayer-core      # Tier 1 only
pip install nthlayer-workers   # Tier 2 only
pip install nthlayer-bench     # Tier 3 only
pip install nthlayer-generate  # Compiler only
```

The meta-package is a friendly entry point for **evaluators, demos, and local development** where you want the full ecosystem available with a single command.

## CLI binaries

Sub-packages provide their own console scripts:

- `nthlayer` / `nthlayer-generate` — compile manifests (from `nthlayer-generate`; the two names are aliases)
- `nthlayer-core serve` — start the Tier 1 HTTP API server (from `nthlayer-core` >= 4.0.0; earlier releases named this script `nthlayer`)
- `nthlayer-workers serve` — start the worker runtime (from `nthlayer-workers`)
- `nthlayer-learn` — verdict-learning CLI (from `nthlayer-workers`)
- `nthlayer-bench` — launch the operator TUI (from `nthlayer-bench`)
- `nthlayer-override-adapter` — override-event sidecar (from `nthlayer-override-adapter`; not a dependency of this meta-package, install it separately)

The meta-package itself contributes no Python modules and no console scripts.

## Documentation

See https://github.com/rsionnach/nthlayer for the project front door, architecture overview, and links to each component repo.

## Licence

Apache 2.0. See [LICENSE](LICENSE).
