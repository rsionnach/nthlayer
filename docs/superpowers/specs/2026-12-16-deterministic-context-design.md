# Design: Deterministic Context on Every Case

**Status:** Accepted as epic opensrm-tko8 (2026-12-21). Written from a read of the repos at the commits below; nothing was run. What the check before building found is under "Verified 2026-12-21", and it changes the rollout.
**Date:** 2026-12-16
**Repos touched:** nthlayer-common (added by the verification), nthlayer-core, nthlayer-workers, nthlayer-bench, nthlayer (front door, one test)
**Follow-up filed separately:** opensrm (see "OpenSRM")
**Companion:** the Night Shift design (2026-12-16, not in this repo yet), which this was split out of

## Read at

Every file and line reference below is to these commits. Re-check a reference before relying on it.

| Repo | Version | Commit |
|---|---|---|
| nthlayer (front door) | n/a | `9150afd` (2026-12-16) |
| nthlayer-workers | 5.5.0 | `2de92ab` (2026-12-15) |
| nthlayer-core | 4.6.0 | `2ccf770` (2026-12-14) |
| nthlayer-bench | 1.12.0 | `69b3793` (2026-12-15) |
| nthlayer-common | 5.23.0 | `d09855e` (2026-12-16) |
| opensrm | v2 draft | `c668287` (2026-12-16) |
| nthlayer-generate | n/a | `5f99f86` (2026-12-16) |

In opensrm, the v2 core spec, Addendum A1's header and summary, and `conventions/` were read. In nthlayer-generate, the alert and Backstage generators were read. Not read: nthlayer-override-adapter, nthlayer-site.

## Overview

When an alert opens an incident for a service, NthLayer attaches the context that service's manifest says the alert needs: its runbook, its documentation and the breached SLO's own query, next to the changes correlate already attaches. The context is resolved by fixed rules, stored on the correlation snapshot, shown in the Bench's case detail and given to respond's agents.

v1 is pointers only. It fetches nothing and holds no credentials.

## Why

- Rob's direction (2026-12-16): arm NthLayer and the Bench with as much deterministic context as possible, and use the manifest to know exactly what a given alert on a given service needs.
- The manifest already names a runbook, and nothing at runtime reads it. The compiler already derives a runbook and a dashboard link for every alert, and they stop at the alert rule.
- The Bench is now the demo. A case that shows where to look is a better case.
- It keeps NthLayer on the right side of a line. AI SRE agents investigate: a model decides what to query next. NthLayer assembles, and can hand the same assembled context to its own agents or to any other.

## The rule

**Assembled, never investigated.** Every context item is produced by a fixed rule from the manifest (and, later, from what the compiler derived). No model decides what to fetch. Every item says which rule and which field produced it.

## Goals

- Every case for a service whose manifest declares pointers shows them in the Bench.
- The same items reach the triage and investigation agents.
- What was shown at decision time is recorded in core.
- No behavior change for a service whose manifest declares nothing.

## Non-Goals

- **Fetching content from other platforms.** No calls to Confluence, Grafana, Loki, Tempo or a source host, and no credentials for them.
- **A model choosing what to look at.**
- **A snapshot of source code.** A commit or diff link in a change's `details` covers the useful part.
- **A new manifest field.** v1 reads fields the manifest has today.
- **A change to nthlayer-generate.** The compiler's context index is a later step (see "Later").
- **An OpenSRM spec change in this design.** The follow-up is its own bead.

## Constraints (what the code does today)

- **The manifest already names a runbook, and nothing at runtime reads it.** `Ownership.runbook` and `Ownership.documentation` are parsed (`nthlayer_common/manifest/models.py:320-321`; the v1 to v2 mapping makes them the annotations `opensrm.nthlayer.io/runbook` and `opensrm.nthlayer.io/documentation`, `manifest/opensrm_v1.py:558-559`). No file under `src/` in core, workers or the Bench contains the word "runbook".
- **Core does not serve ownership pointers.** `manifest_to_dict` (`nthlayer_core/catalogue.py:131`) serves name, team, tier, type and the SLOs with their `indicator_query`, among others. `catalogue.py` mentions neither ownership nor documentation. That function's own comment says the closed OpenAPI item schemas and `docs/api/openapi.json` must change when its output does.
- **The compiler already derives per-alert context, and it stops at the alert rule.** generate writes a `runbook` annotation (`{runbook_url}/{service}/{alert name}`) and a `dashboard` annotation (`{grafana_url}/d/{service}-overview?var-service={service}`) on each alert (`nthlayer_generate/alerts/models.py:143-151`). Those reach Prometheus and Alertmanager. Core, respond and the Bench never see them.
- **generate derives the dashboard link two ways.** The alert annotation uses `/d/{service}-overview`; the Backstage generator uses `/d/{name}` with no suffix (`generators/backstage.py:237`), while the dashboard's own default UID is `{name}-overview` (`cli/dashboard.py:89`). The runbook also has two sources: a CLI base URL for alerts, the manifest's `ownership.runbook` for Backstage. Read, not run.
- **The manifest already declares what a service must emit.** `Instrumentation` with `required_traces` (span names) and `required_logs` (fields) is parsed in common (`manifest/models.py:860-876`), per OpenSRM core v2 §8.
- **The snapshot is where respond's agents get what broke.** Correlate puts `breaches` in `snapshot_data` (`correlate/worker.py:199`, opensrm-pf17.1) and respond builds the agents' service context from it (`respond/agents/base.py:283`).
- **Changes are already attached.** Correlate ranks the deploy and config changes before a breach onto the snapshot (opensrm-l6qh) and the investigation prompt renders them (`respond/agents/investigation.py:165-174`).
- **A case needs an anchor.** An incident opened from an infrastructure SLO breach gets no case today (`respond/worker.py:604-615`). The Night Shift design's prerequisite bead fixes that. Until it ships, context for such an incident is on the snapshot and in the prompts but has no case to appear on in the Bench.

## Design

### A context item

```yaml
- kind: runbook                 # v1 kinds: runbook | documentation | slo_query
  title: "Runbook"
  ref: "https://runbooks.example.com/payment-api"   # a URL or a query string
  source: "manifest:ownership.runbook"              # the rule and field it came from
  applies_to: {service: payment-api, slo: null}     # slo is set for SLO-specific items
```

### The rules (v1)

Applied for each breach in a snapshot:

| Rule | Reads | Produces |
|---|---|---|
| 1 | the service's `ownership.runbook` | one `runbook` item, service-wide |
| 2 | the service's `ownership.documentation` | one `documentation` item, service-wide |
| 3 | the breached SLO's `indicator_query` | one `slo_query` item for that SLO |

- A field that is absent produces no item.
- A manifest that cannot be read produces no items and a counted, logged miss.
- Two breaches on the same service produce each service-wide item once.
- Context resolution never fails a snapshot, an incident or a case.
- Changes are not copied into `context`. They stay where correlate already puts them, and the Bench shows the two together.

### Where it lives

- **nthlayer-core:** `manifest_to_dict` also serves `ownership.runbook` and `ownership.documentation` when present. The OpenAPI manifest schema and `docs/api/openapi.json` change with it.
- **nthlayer-workers, correlate:** a pure function, `resolve_context(manifest, breaches) -> list[dict]`, and a `context` key in `snapshot_data` beside `breaches`. The snapshot is an assessment stored in core, so it is the record of what was on the table when a decision was made.
- **nthlayer-workers, respond:** the items are rendered as plain lines into the service context the triage and investigation agents already get. A snapshot without `context` behaves exactly as today.
- **nthlayer-bench:** a "Context" block in the case detail, plain lines, URLs in full, in the Bench's existing `markup=False` style.

```
Context
  Runbook         https://runbooks.example.com/payment-api      (manifest: ownership.runbook)
  Documentation   https://docs.example.com/payment-api          (manifest: ownership.documentation)
  SLO query       availability: sum(rate(http_requests_total{...}[5m])) / ...
  Changes         2 in the 30 minutes before the breach (shown below)
```

Be plain about who this helps in v1. A link helps the person in the Bench. It does little for the model, which cannot open it. Content is what helps the model, and content is a later step.

### Effect on the eval

Eval topologies declare an owner group and nothing else (`eval/harness.py:_manifest`), so their context is empty and their prompts do not change. A front-door test asserts that. If a case ever does carry context, the eval report must say so.

## Later, in this order (not built here)

1. **A context index from the compiler.** generate emits one machine-readable file per service listing, per SLO and per alert, what it derived: the dashboard and its URL, rule and recording-rule names, the alert's runbook URL. Core loads it beside the manifest, and the resolver gains `dashboard` and `alert` kinds with `source: "derived:generate"`. This also leaves one rule for the dashboard link where there are two today.
2. **Queries derived from `instrumentation`.** A trace query from a `required_traces` span name, a log query from `required_logs` fields, as `traces` and `logs` kinds.
3. **Pushed evidence.** A tool posts a piece of content (a runbook page's text, a log excerpt, a trace summary) to core, the way a deploy tool posts a change today. Pushed, never pulled, so NthLayer holds no credentials for other platforms, and whatever an agent was shown is in the record.

## OpenSRM

No spec change in this design. The pointers v1 reads are already expressible: v1 `ownership.runbook` and `documentation`; in v2, the `opensrm.nthlayer.io/runbook` and `/documentation` annotations.

**Follow-up: opensrm-tko8.8.**

**Correction to what was proposed in chat.** The home first suggested was `conventions/incident-context/`, beside `change-events` and `decision-telemetry`. On reading `conventions/README.md`: that directory holds proposed OpenTelemetry semantic conventions, each aimed at an OTel SIG. Incident context is a rule for resolving a manifest, not telemetry, so it does not belong there as the directory is defined today. The bead therefore starts by settling the home:

- **An addendum to core v2, in A1's form (recommended).** It matches how Rob chose to extend v2 in October, it can name the core sections it touches (§2.2 Backstage, §3 annotations, §8 instrumentation), and it can stay informative until v1 has been seen running.
- **`conventions/`, with its README widened** beyond OTel proposals. Smaller, but it blurs what that directory is for.

The convention it drafts states three principles. (1) The manifest carries only pointers the owner knows: runbook, documentation, repository. (2) Where a Backstage entity is referenced, catalogue facts stay in Backstage (core v2 section 2.2). (3) Anything a compiler can derive (dashboards, rule names, alert runbook URLs, trace and log queries from the instrumentation block) is derived and never authored. It defines the context item (kind, title, ref, source, applies_to), the item kinds and the resolution rules: by fixed rule, no model in the loop, every item naming the rule and field that produced it. Draft only: no `schema.json` change and no change to core v2 normative text until NthLayer's v1 has been seen running in the Bench.

## Tests (CI, no paid calls)

- **core:** a manifest with ownership pointers serves them; one without serves none; the served manifest still validates against the OpenAPI schema.
- **workers, `resolve_context`:** one test per rule; an absent field gives no item; an unreadable manifest gives no items and a counted miss; two breaches on one service give each service-wide item once; every item carries `source` and `applies_to`.
- **workers, snapshot and prompts:** a breach on a service with pointers puts `context` on the snapshot and its lines in the triage and investigation prompts; a snapshot without `context` opens an incident exactly as today.
- **bench:** the Context block renders from a hand-written snapshot, and is absent, with no error, when there is none.
- **front door:** the eval's prompts are unchanged. The change ingestion seam test (`test/test_change_ingestion_seam.py`) gains one assertion that a declared runbook reaches the investigation prompt.

Derive fixtures from what the spec or a real manifest says, not from the code under test (`nthlayer/AGENTS.md`, "Conventions").

## Rollout

Each is a bead in `opensrm`, labeled by repo, and passes R5 on its own (as a single bead or in its repo's batch).

0. **nthlayer-common** (opensrm-tko8.2, added by the verification): the v2 parser maps the runbook and documentation annotations into `Ownership`. Released before 1.
1. **nthlayer-core** (opensrm-tko8.3): serve the manifest's ownership pointers. Released before 2 raises its floor.
2. **nthlayer-workers:** `resolve_context` and `context` on the snapshot in correlate (opensrm-tko8.4), then the context lines in respond's prompts (opensrm-tko8.5). Needs 1.
3. **nthlayer-bench** (opensrm-tko8.6): the Context block in the case detail. Needs 2.
4. **nthlayer** (opensrm-tko8.7): the eval-unchanged test and the seam test assertion. Needs 2.
5. **opensrm** (opensrm-tko8.8): the follow-up above. Independent; a draft, not a dependency of 0 to 4.

For infrastructure incidents to show their context in the Bench, the Night Shift design's bead 1 (an infrastructure breach gets a case) must also ship.

## Verify before building

These could not be settled from reading alone. Check each and say what you found before writing code that depends on it.

1. How a v2 manifest's `opensrm.nthlayer.io/runbook` and `/documentation` annotations reach `Ownership.runbook` and `.documentation` in common's v2 parser. The v1 mapping was read; the v2 parse path was not.
2. Whether correlate already holds the service's manifest when it emits a snapshot, or `resolve_context` needs a `GET /manifests/{service}` of its own, and what that costs per window.
3. Where the Bench's case detail reads the snapshot from today, and whether the Context block can be fed without a new fetch per refresh.
4. Whether generate's Backstage dashboard link (`/d/{name}`) resolves, given the dashboard's default UID is `{name}-overview`. If it does not, file it as its own bug bead; do not fix it here.
5. Whether the demo specs (`nthlayer/demo/specs/*.yaml`, `srm/v1`) should declare a runbook and documentation so the demo shows context. `payment-api.yaml` declares neither today.

## Verified 2026-12-21

The five items above were checked by reading, not running, the repos' `main` on 2026-12-21. Each finding and what it decided:

1. **The v2 parser does not fill the pointers.** common's `_parse_v2_owner` (`parser/v2.py`) leaves `Ownership.runbook` and `.documentation` empty; the `opensrm.nthlayer.io/runbook` and `/documentation` annotations stay in `metadata.annotations`. Only the v1 parser fills them. Decision: map them in common's v2 parser, so every consumer reads one field, and release common before core. That is rollout step 0 (opensrm-tko8.2), a child this design did not have.
2. **Correlate already reads each affected service's manifest** (`correlate/change_lookup.py`, `get_manifest`). `resolve_context` reuses that read and adds no request per window.
3. **The Bench's case detail reads no correlation snapshot today** (`screens/case_detail.py` has no snapshot or changes read), so the Bench child adds one snapshot read.
4. **generate's Backstage link `/d/{name}` does not match the dashboard's default UID `{name}-overview`.** Filed as its own bug, opensrm-u9z8, outside this epic.
5. **The demo specs stay as they are.** They are srm/v1, which is being deprecated, and v1 gets no new work. Demo context waits for v2 demo specs.

Still out of scope, as under Constraints: an infrastructure-SLO incident gets no case, so its context reaches the snapshot and the prompts but not the Bench until the Night Shift design's first bead ships. No bead for that exists yet.

## Left to the Builder

- The exact wording and order of the context lines in the prompts.
- The layout of the Bench's Context block, within the Bench's plain-text style.
- The name of the miss counter, following the existing `errors_total` labels.

## Decided Without Asking (check these)

- **v1 is pointers only**, and only from fields the manifest has today.
- **Context is resolved in correlate and stored on the snapshot**, so what was shown at decision time is in core. Resolving it in the Bench at read time would be simpler and would lose that record.
- **Changes are not copied into `context`.**
- **The compiler's context index comes after v1**, even though the dashboard link is the most visual item. It needs a new generate output and a new thing for core to load.
- **Only the breached service's pointers are attached**, not its dependencies'. A dependency's runbook matters when the cause is upstream; that is a rule to add once v1 has been used.
- **The OpenSRM follow-up is recommended as an addendum**, not a `conventions/` entry, for the reason under "OpenSRM".
