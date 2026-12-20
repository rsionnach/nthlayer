# Docs restructure plan (opensrm-wwfc.2)

Source of truth: the audit (docs/superpowers/specs/2026-12-20-docs-site-audit.md) and the architecture hub (docs-site/architecture/index.html): the loop (declare, compile, record, learn the outcome, measure), four parts (compiler; core, workers, bench; override adapter sidecar), reader levels (leadership, architects, engineers). Pitch and status stay on nthlayer.io.

## Proposed nav

- **Home** (hand-built, hub style): routes by reader level. Leadership: the loop, then the hub. Architects: system map, Concepts. Engineers: Quick start, then the part they run.
- **Get started**: Installation (`pip install nthlayer` vs per-tier), Quick start (one v2 manifest through `generate`, real output), Run the stack locally (`demo/demo.sh start` / `demo`).
- **Concepts**: The manifest (srm/v2), Verdicts, Outcomes and overrides, Judgment SLOs, Classical SLOs and error budgets, Service tiers (table generated from `nthlayer_common.tiers`).
- **Build time: generate**: `init`, `apply`/`plan`, the `generate-*` commands, `validate-*`, `lint`, `migrate-manifest`, technology templates; integrations (CI/CD and the GitHub Action, Prometheus, Mimir, Grafana).
- **Runtime**: Core (`serve`, config, the HTTP API surface), Workers (`serve`, the five modules and their timers, `gate`, approvals default off), Bench (cases, situation board, approve/reject), Override adapter (canonical, batch, webhook mapping, privacy).
- **Reference**: generate CLI reference, manifest field reference (v2, from the schema), env vars per package.
- **Architecture**: the hub (unchanged).

Removed (8, per the audit): blast-radius, check-deploy, deps, drift, portfolio, scorecard, verify, demo. Their concepts that survive (the deploy gate) move into the Workers page. Redirects: mkdocs-redirects for any removed URL linked from the README, nthlayer.io or the hub (check before adding).

## Checkpoints (each a PR, doc-only, stop and ask between)

1. **Skeleton**: new mkdocs.yml nav, removed pages deleted with redirects, moved pages at their new paths unchanged, stub pages for new sections. `mkdocs build --strict` green. Memory: nav decision.
2. **Concepts + Get started**: rewritten from source, one real v2 example manifest under docs-site/examples used by every page, outputs pasted from real runs.
3. **Build time**: generate command pages and integrations rewritten (the 1 current page kept), against generate main.
4. **Runtime**: four operator pages written from core/workers/bench/adapter source.
5. **Reference + Home**: field and env reference, hand-built landing page; final link check.

Each page cites its sources (file:line), so wwfc.5's drift checker has something to read.

## Decisions

- 2026-12-20, Rob: nav and the five checkpoints approved as above.
- CP1: surviving pages keep their paths, so the external links (reference/cli, reference/service-yaml, getting-started/quick-start, concepts/opensrm) keep working and no redirects plugin is needed; nothing outside docs-site links to the eight removed pages. Their inbound links point at the Workers page, which will cover the deploy gate.
