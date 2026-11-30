# NthLayer Plugin Architecture — Design Spec

Status: draft for review · 2026-11-30 · ecosystem-wide (generate, workers, bench, common; core excluded on purpose)

## 1. Goal

One small, uniform plugin mechanism across the ecosystem, so every component's
core stays narrow and every integration with a third-party system (Loki,
PagerDuty, Backstage, Tempo, Devin, Slack, …) lives in a plugin with the same
shape.

The mechanism should be learnable in one sitting:

- each extension point is **one entry-point group**, tied to **one protocol
  the component already has** (`Ingester`, `TraceBackend`, `ResourceHandler`, …);
- a plugin contributes an implementation by declaring **one entry point** in
  that group: the name is the key users write in config, the value is a
  factory;
- there is **no registration function and no `api` object**. What a plugin
  provides is declared in package metadata and can be read without running
  its code.

One mechanism everywhere. Plugin authors learn one rule, and every loader
rule (ordering, failures, collisions, provenance) is written once.

Status note: an earlier draft used a Sphinx-style `register(api)` function
for generate alongside per-interface groups for workers. That was rejected
(2026-11-30) because two conventions are worse than one.

Correlating more signals later (logs, k8s events, deploys, cloud alarms) is a
signal plugin for workers. Workers and core do not change for it.

### Non-goals

- No new repos. Built-in plugins ship inside their component's package; the
  seven-repo topology stays.
- No plugin API in **nthlayer-core** (see §5.4).
- No dynamic install, remote fetch or sandboxing. Plugins are ordinary
  installed distributions.
- No behaviour change in phase 1 beyond the dispatch rewiring. Goldens must
  stay byte-identical except where §7 names a re-bless.

## 2. What the code says today (verified 2026-11-30)

| Finding | Where | Consequence |
|---|---|---|
| Loki is cleanly isolated: three lines in `demo.py` (import, `register_loki_parser`, dispatch). | `nthlayer-generate` `demo.py:26,816,1230` | Ideal proof case. |
| A `ResourceHandler` protocol and `ResourceRegistry` already exist. | `generate/orchestration/registry.py` | Reuse it; don't invent a new handler type. |
| But **which** handlers run is hard-coded in `detect_resource_types()`, and success messages special-case `dashboard`/`pagerduty`. | `generate/orchestrator.py`, `orchestration/engine.py:_log_success` | A plugin handler would be found but never run. Fix first (Phase G0). |
| Grafana push lives inside `DashboardHandler`. | `orchestration/handlers.py:_push_dashboard_to_grafana` | Split: core emits JSON; Grafana plugin pushes. |
| The `pagerduty` SDK is a hard dependency used by one handler and one command. | `generate/pyproject.toml`, `pagerduty/` | Moving it to an extra is the one real breaking change. |
| Generate's 'pure, no network' rule 7 is not true today: `dashboards/resolver.py` imports `MetricDiscoveryClient`, and `validation/metadata.py` uses `httpx` (runbook HEAD checks). | generate | A 'core imports no httpx' guard can only land after discovery becomes a provider (Phase G5). |
| `ProviderRegistry` in common is populated by side-effect imports. | `nthlayer_common/providers/registry.py` | Replace with an `ExtensionPoint`. |
| Workers already defines the right protocols: `Ingester`, `TraceBackend`, measure `Adapter`, `NotificationBackend`, `SafeActionRegistry`. | `workers/correlate/ingestion/protocol.py`, `correlate/traces/protocol.py`, `measure/adapters/protocol.py`, `respond/notification_backends/protocol.py` | Plugin seams exist; only selection is hard-wired. |
| …selected by `if/elif` chains on config strings. | `workers/measure/cli.py` (`gastown`/`devin`/else webhook), `correlate/cli.py` (`WebhookIngester`, `TempoTraceBackend`), `workers/cli.py:105` | Replace each chain with an extension-point lookup. |
| `SitRepEvent` is already a generic signal envelope (`source`, `type`, `service`, `severity`, `payload`). | `workers/correlate/types.py` | New signal sources need no schema change. |
| Dependency-discovery providers (consul, etcd, k8s, prometheus, zookeeper, backstage) **exist twice**, near-identical (11–14 differing lines per file); metric discovery `client.py` likewise (~140 lines differ). | `generate/dependencies/providers/` vs `workers/observe/dependencies/providers/` | One provider set, loaded by both, removes the fork. |

## 3. The mechanism (lives in nthlayer-common)

### 3.1 Contract

An extension point is an entry-point group plus a protocol. An entry point's
value is a **factory**: a callable that takes the validated config section
for that name (or nothing) and returns an object implementing the group's
protocol. A class whose constructor takes its config section counts.

The shared loader in common is one generic, typed function:

```python
# nthlayer_common/plugins.py
T = TypeVar("T")

@dataclass(frozen=True)
class Extension(Generic[T]):
    name: str            # entry-point name = config key, e.g. "tempo"
    group: str           # e.g. "nthlayer.workers.trace_backends"
    distribution: str    # e.g. "nthlayer-workers"
    version: str
    factory: Callable[..., T]

class ExtensionPoint(Generic[T]):
    def __init__(self, group: str, protocol: type[T]) -> None: ...
    def names(self) -> list[str]:                  # from metadata only, no imports
    def describe(self) -> list[ExtensionInfo]:     # name, dist, version, target; no imports
    def create(self, name: str, **config: Any) -> T:   # imports one entry point, builds, checks protocol
    def create_all(self, **config: Any) -> list[T]:    # sorted by name; for fan-out points
```

Each component declares its extension points once, as module constants:

```python
# nthlayer_workers/extension_points.py
TRACE_BACKENDS = ExtensionPoint("nthlayer.workers.trace_backends", TraceBackend)
```

and replaces each `if/elif` chain with:

```python
backend = TRACE_BACKENDS.create(cfg.trace_backend, **cfg.trace_backend_options)
```

### 3.2 Authoring a plugin

The full Loki plugin, covering both components, is declarations and
ordinary classes:

```toml
# nthlayer-generate/pyproject.toml (built-in plugin)
[project.entry-points."nthlayer.generate.commands"]
generate-loki-alerts = "nthlayer_generate.plugins.loki.command:LokiAlertsCommand"

# a workers-side Loki signal source (later, W2 or similar)
[project.entry-points."nthlayer.workers.signal_sources"]
loki = "nthlayer_workers.plugins.loki:LokiLogIngester"
```

```python
# nthlayer_generate/plugins/loki/command.py
class LokiAlertsCommand:                      # implements Command
    help = "Generate LogQL alert rules for Loki Ruler"

    def configure(self, parser: argparse.ArgumentParser) -> None: ...
    def run(self, args: argparse.Namespace) -> int:
        from nthlayer_generate.plugins.loki.generator import LokiAlertGenerator  # heavy import here
        ...
```

The command's name is the entry-point name, so it is not repeated in code.
There is no registration call to forget, and nothing runs until the
component asks for that name.

### 3.3 Loader rules (in `ExtensionPoint`, written once)

1. **Deterministic order.** `names()` and `create_all()` sort by entry-point
   name. (The Loki dry-run golden already flaked on `PYTHONHASHSEED`, so
   ordering stays explicit.)
2. **Lazy by construction.** Listing reads metadata only. A plugin's module
   is imported only when it's created. A structural test imports every
   built-in entry point with extras uninstalled, so module top-levels stay
   free of optional imports.
3. **Failure posture: fail open, loudly, except for the one asked for.**
   A plugin that fails to import in `create_all()` is skipped with a
   structured `plugin_load_failed` event naming distribution, group, entry
   point and exception. In `create(name)`, the user named it, so failure
   is an error: exit 2 with an install hint (`nthlayer-generate[pagerduty]`)
   when it's an `ImportError` for a declared extra.
4. **Protocol check.** The created object is checked against the group's
   protocol (`runtime_checkable`). A mismatch is an error naming the
   distribution.
5. **Collisions are errors.** The same name in the same group from two
   distributions fails at load and names both. A collision can be found
   from metadata without importing either. Names used by core are reserved.
6. **Opt-out.** `NTHLAYER_DISABLE_PLUGINS=loki,pagerduty` (by entry-point
   name; `group:name` to be precise), and `--no-plugins` for CI goldens,
   which loads only entry points owned by the component's own distribution.
7. **Introspection.** Every component gains `plugins list`, built on
   `describe()`. It shows group, name, distribution, version, target and
   whether its extras are satisfied, all without importing plugin code.
8. **Provenance.** The extensions used in a run (group, name, distribution,
   version) go into its decision record and plan output. They can be read
   from metadata, so recording them can't fail because a plugin misbehaves.

### 3.4 One distribution, several components

A distribution can declare entry points in any number of groups, across
components. **One Loki plugin** can therefore ship both halves: LogQL alert
rules (generate) and a Loki log-signal ingester (workers). This is how
'correlate other signals' grows without new repos or new concepts.

### 3.5 Why this over `register(api)` or pluggy

- **Inspectable.** What every installed plugin provides is known from
  metadata before any of its code runs. That suits audit-grade provenance
  and makes `plugins list` and collision checks safe.
- **Standard.** It's the packaging entry-point spec and
  `importlib.metadata`, the pattern stevedore formalised, with no custom
  `api` object to version.
- **One rule.** Selecting one implementation by name (most of workers) and
  fanning out over all of them (generate's handlers and commands) are the
  same mechanism: `create(name)` versus `create_all()`.
- **Cost accepted.** A plugin contributing three things declares three entry
  points rather than making three calls in one function. Load-time logic
  (conditional registration) isn't possible. Nothing in the current code
  needs it.
- **When to revisit.** If many plugins later need to take part in the same
  event with ordering or short-circuiting (for example, every signal plugin
  enriching each SitRep), adopt **pluggy** for that hook rather than
  building one. pluggy also uses entry points for discovery, so the groups
  stay.

## 4. Extension points

Group names are `nthlayer.<component>.<point>`. One group, one protocol.

| Group | Protocol (existing unless marked) | Mode | Built-ins | Replaces |
|---|---|---|---|---|
| `nthlayer.generate.commands` | `Command` (new: `help`, `configure`, `run`) | all | loki, pagerduty, backstage, docs, pint, topology, simulate, identity, setup, legacy-demo, prometheus checks (§5.1) | hand-written `add_parser` and `if args.command ==` blocks in `demo.py` for moved commands |
| `nthlayer.generate.handlers` | `ResourceHandler` (+`applies_to`, `summary`, `options`, `claims`; §6.1) | all | slos, recording-rules, alerts, dashboard, policy (core); backstage, pagerduty, grafana-push (plugins) | `register_default_handlers`, `detect_resource_types` |
| `nthlayer.workers.signal_sources` | `Ingester` → `SitRepEvent` | by name (one per configured source) | webhook | `WebhookIngester` construction in `correlate/cli.py` |
| `nthlayer.workers.trace_backends` | `TraceBackend` | by name | tempo | `TempoTraceBackend` in `correlate/cli.py`, `workers/cli.py` |
| `nthlayer.workers.agent_adapters` | measure `Adapter` | by name | webhook, devin, gastown, prometheus | `if agent.adapter == …` in `measure/cli.py` |
| `nthlayer.workers.notifiers` | `NotificationBackend` | by name | stdout, ntfy, slack | backend selection in `respond/` |
| `nthlayer.workers.safe_actions` | safe-action entry | by name, **gated** (§6.3) | built-in registry | — (last, optional) |
| `nthlayer.discovery.dependency_providers` | dependency `BaseProvider` (moved to common) | by name | consul, etcd, kubernetes, prometheus, zookeeper, backstage | both forked copies |
| `nthlayer.discovery.metric_sources` | `MetricSource` (new, extracted from `MetricDiscoveryClient`) | by name | prometheus | direct import in `dashboards/resolver.py` |
| `nthlayer.bench.*` | — | — | reserved, nothing built (§5.3) | — |

Core's own implementations are listed through the same groups, declared in
the component's own `pyproject.toml`. Core and plugins are found the same
way. "Core" means "owned by this distribution, cannot be disabled", not a
separate code path.

## 5. Per-component split

### 5.1 nthlayer-generate — core is the compiler

**Core** (no plugin can remove these): manifest load/validate/migrate
(`validate`, `validate-spec`, `migrate`, `migrate-manifest`), SLO and
recording-rule generation, SLO-derived and judgment-threshold alerts,
Prometheus/Grafana dashboard JSON emission, policy gate, `plan`/`apply`,
`init`/templates/environments, `config`.

**Built-in plugins** (same package, `nthlayer_generate/plugins/<name>/`):

| Plugin | Moves | Extra |
|---|---|---|
| `loki` | `loki/`, `cli/generate_loki.py` | none |
| `pagerduty` | `pagerduty/`, `integrations/pagerduty.py`, `PagerDutyHandler`, `setup-pagerduty` | `[pagerduty]` |
| `grafana` | dashboard push, `grafana` demo command | none (SDK stays core for JSON) |
| `backstage` | `BackstageHandler`, `generate-backstage` | none |
| `docs` | `generate-docs` | none |
| `pint` | `lint` | none (binary) |
| `topology` | `topology` | none |
| `simulate` | `simulate` | none |
| `identity` | `identity`, `ownership` | none |
| `setup` | interactive `setup` wizard, `secrets` | `[aws]` for its backend |
| `legacy-demo` | `list-services`, `list-teams`, `reconcile-team`, `reconcile-service`, `prometheus-alerts` | none (candidates for deletion, §8 D3) |
| `prometheus` | `validate-slo`, `slo collect`, `alerts evaluate`, `recommend-metrics` live checks | none |

The `nthlayer` command keeps every command name in a default install, because
built-in plugins are always present. Only `[pagerduty]` changes what
`pip install nthlayer-generate` gives you.

### 5.2 nthlayer-workers — the signal plugins live here

This is the high-value seam for the 'eventually' goal. Five extension points (§4) replace
five hard-wired choices:

| Registry | Built-ins today | Plausible next plugins |
|---|---|---|
| signal sources (`Ingester` → `SitRepEvent`) | `webhook` | `loki` (log-pattern signals), `alertmanager`, `k8s-events`, `github-deploys`, `cloudwatch-alarms`, `otel-genai` (A1 addendum spans) |
| trace backends | `tempo` | `jaeger` (the `backend` literal already names it) |
| agent adapters (measure) | `webhook`, `devin`, `gastown`, `prometheus` | `claude-platform`, other AI SRE agents for the third-party demo |
| notifiers | `stdout`, `ntfy`, `slack` | `pagerduty`, `omarchy-desktop` |
| safe actions | built-in registry | **gated**, §6.3 |

Signal plugins stay **pure transport**. They normalise into `SitRepEvent` and
never score. Severity classification stays deterministic and in core
correlate (workers rule 7). New signal types need no change to correlation,
core or bench, which is how the design keeps its promise.

### 5.3 nthlayer-bench — defer

Bench is a thin Textual client over the core API, with a small surface
(three screens). A panel/screen plugin API would be speculative. The one
concrete candidate is the Omarchy OS-notification idea, and that is a
**notifier** in workers, not a bench plugin. Recommendation: reserve the
`nthlayer.bench.*` group prefix and build nothing yet.

### 5.4 nthlayer-core — no plugins, by design

Core is the single writer, stateful and reliability-critical. Its extension
point is the HTTP API. Anything that wants to extend core is a client (a
worker module or a sidecar like override-adapter), not in-process code.
Allowing third-party code into the verdict-store process would undercut the
audit-grade claim. State this in core's CLAUDE.md as a hard rule.

## 6. Changes to existing contracts

### 6.1 `ResourceHandler` (generate)

Add two members so a handler decides for itself whether it runs. This
replaces `detect_resource_types()` and `_log_success`:

```python
def applies_to(self, manifest: ReliabilityManifest) -> bool: ...
def summary(self, count: int, ctx: OrchestratorContext) -> str: ...
```

A handler that needs a flag (Grafana's `--push-grafana`) declares
`options: Sequence[Option]`, and core adds them to `plan`/`apply`. The flag
stays the same for users.

Handlers are listed from the `nthlayer.generate.handlers` group, core and
plugin alike. Core handlers run first in a fixed order; plugin handlers
follow, sorted by name. Reading `options` means importing the handler, so
`plan`/`apply` create all handlers before building their parser. That's
acceptable because rule §3.3-2 keeps handler modules cheap to import.

### 6.2 Unclaimed manifest sections

If a manifest declares `ownership.pagerduty` and no installed handler claims
it, `plan` must say so. Handlers declare `claims: tuple[str, ...]`. Core warns
on unclaimed optional sections and exits 1 under `--strict`. An audit-grade
compiler should not drop declared intent without saying so.

### 6.3 Safe actions are a governance boundary

`respond/agents/base.py` enforces an approval ratchet: the model can
escalate, never downgrade `requires_approval`; novel actions are rejected.
Plugin-supplied actions must:

- default `requires_approval=True`, and only a core allow-list in config can
  relax it;
- show up in the decision record with plugin name and version.

Recommendation: open the `nthlayer.workers.safe_actions` group last, or not at
all in this epic.

## 7. Phases (bead-sized; each one merges green on its own)

**C0 — common: `ExtensionPoint`.** `nthlayer_common.plugins.ExtensionPoint`
with rules §3.3 1–8, plus tests using fake distributions (ordering, metadata-only
listing, failure isolation in `create_all`, hard failure in `create`, protocol
check, collision, disable, `--no-plugins`). Migrate `ProviderRegistry` from
side-effect imports to an extension point, keeping the shim. *Accept:*
existing provider tests pass unchanged; `describe()` imports no plugin
module (asserted via `sys.modules`).

**G0 — generate: make handlers self-selecting.** `applies_to`/`summary`
replace `detect_resource_types`/`_log_success`. Declare the existing
handlers in `nthlayer.generate.handlers` and list them through the extension
point instead of `register_default_handlers`. Keep `detect_resource_types` as
a thin wrapper for its existing tests. Commands from
`nthlayer.generate.commands` are added to the parser and dispatched through
`set_defaults(_run=…)`; core's `if` chain is untouched for now. *Accept:*
all goldens byte-identical.

**G1 — generate: Loki → plugin.** Move `loki/` and `cli/generate_loki.py`
under `plugins/loki/`, wrap the command as `LokiAlertsCommand`, declare it
in `nthlayer.generate.commands`, keep a re-export shim at
`nthlayer_generate.loki`, and remove the 3 lines from `demo.py`. *Accept:* `test_loki`,
`test_cli_generate_loki` and the Loki goldens unchanged; `plugins list`
shows `loki`.

**G2 — generate: Backstage, docs, topology, simulate, identity, pint,
legacy-demo → plugins.** Mechanical moves following G1. *Accept:* goldens
unchanged except plan resource order, where Backstage moves after core
handlers (**one reviewed re-bless**).

**G3 — generate: Grafana push → plugin** via handler `options`.
*Accept:* `apply --push-grafana` behaves identically.

**G4 — generate: PagerDuty → plugin; `pagerduty` dep → `[pagerduty]`
extra; unclaimed-section warning (§6.2).** This is the `feat!`. *Accept:*
base install without PD warns on `ownership.pagerduty`; `[pagerduty]`
install matches today.

**D1 — common: discovery providers de-forked.** Move the dependency
providers and a `MetricSource` protocol into common, declared in
`nthlayer.discovery.dependency_providers` and
`nthlayer.discovery.metric_sources`. Generate and workers both consume them. Delete both
copies. *Accept:* both repos' discovery tests pass against the common
implementation; diff the two forks first and record every behavioural
difference as a ruling.

**G5 — generate: purity guard.** Dashboard resolver takes a `MetricSource`
injected by the `prometheus` plugin. Add a structural test: no module outside
`plugins/` imports `httpx`. Rule 7 becomes mechanically true.

**W1 — workers: extension points.** Declare `signal_sources`,
`trace_backends`, `agent_adapters` and `notifiers` (§4) with the built-ins as
entry points in workers' own `pyproject.toml`. Replace the `if/elif`
selection in `measure/cli.py`, `correlate/cli.py` and `cli.py` with
`<POINT>.create(name, **config)`. *Accept:* worker tests unchanged; config
keys unchanged.

**W2 — workers: first new signal plugin** (proof of the 'other signals'
goal). Suggested: `alertmanager` (low effort, high demo value) or `loki`
(pairs with G1 as one distribution). *Accept:* signals from it appear in a
SitRep with no correlate/core/bench change.

**Last / optional: S1 — safe-action hook (§6.3). B0 — reserve the `nthlayer.bench.*` prefix.**

## 8. Decisions for Rob

- **D1 Order vs the no-scope-creep rule.** C0+G0+G1+W1 form a small,
  behaviour-preserving slice (roughly the current bead size). W2 is the only
  part that serves the third-party-AI-SRE demo directly. Suggest doing C0 → W1
  → W2 first if the demo is the priority, and generate's G-phases after.
- **D2 Release shape.** Everything except G4 is `refactor:`/`feat:`. Only G4
  needs `feat!` (generate major). Option: keep `pagerduty` in base deps for a
  release with a deprecation warning, then move it.
- **D3 Legacy demo commands.** Move them to a plugin, or delete them
  (`reconcile-*`, `list-teams`, and so on look like pre-OpenSRM demo
  scaffolding)?
- **D4 Fork resolution in D1.** Which copy of the discovery providers is
  canonical where they differ?
- **D5 Plugin naming for third parties.** Reserve `nthlayer-plugin-*` on
  PyPI now?

## 9. Guards to add

- Structural: every declared entry point (core and built-in plugin) imports
  with extras uninstalled.
- Structural: every entry point's group is a declared `ExtensionPoint`;
  typos in group names fail CI rather than silently never loading.
- Structural: no `if … == "<adapter name>"` selection chains in workers CLI
  modules (grep lint).
- Structural (after G5): no `httpx` import outside `plugins/` in generate.
- Golden: plan output lists the extensions used (group, name, distribution,
  version).
- Core CLAUDE.md hard rule: no in-process plugins.
