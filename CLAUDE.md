# nthlayer — project front door + ecosystem hub

This repo is the **project front door + ecosystem hub**. It hosts the
GitHub Action, the PyPI meta-package, ecosystem-wide documentation,
integration test infrastructure, demo materials, and the architectural
design corpus. **Implementation code does not live here** — it lives
in the per-tier component repos.

## Stack

- Documentation, shell scripts, YAML, and a meta-package
  `pyproject.toml`. No application code.
- Bash for `demo/`, `test/`. Python is brought in via `uv run
  --directory <repo>` against sibling component repos.

## Build / test / lint / run commands

→ See `AGENTS.md`: the commands CI runs, the layout, conventions, the
git workflow and where beads live (rewritten for the front door under
opensrm-n3u9; the generator-era content went with the generator).

## NthLayer at a glance

NthLayer records decisions that no test can check (an AI SRE's triage,
an approval, a release), waits for the outcome, and turns how often they
hold up into judgment SLOs and alerts in the Prometheus and Grafana teams
already run. Agentic SRE is the flagship case: measuring an AI SRE the way
you measure your services. Built on the
[OpenSRM specification](https://github.com/rsionnach/opensrm). The
README and nthlayer.io carry the current pitch; keep this paragraph in
line with them.

The ecosystem spans eight active repositories: one specification
(`opensrm`), one shared library (`nthlayer-common`), one compiler
(`nthlayer-generate`), three runtime tiers (`nthlayer-core` /
`nthlayer-workers` / `nthlayer-bench`), the override adapter
(`nthlayer-override-adapter`), and this front door (`nthlayer/`). The
marketing site (`nthlayer-site`) is a separate concern.

Status (matches the README's ecosystem table): `opensrm` is a v2 draft;
`nthlayer-generate` and `nthlayer-common` are stable; `nthlayer-core`
and `nthlayer-workers` are implemented (respond proposes only:
execution, notifications and escalation are not wired); the override
adapter is early; `nthlayer-bench` is usable against a running core.

## Components

Each active component has its own `CLAUDE.md`.

- `nthlayer/` — project front door + ecosystem hub (this repo).
  Hosts `meta-package/` (PyPI source — `pip install nthlayer`),
  `action.yml`, `test/`, `demo/`, `docs/`, project documentation. No
  implementation code.
- `nthlayer-generate/` — pure deterministic compiler: specs →
  artifacts (Python, stateless, no runtime).
- `nthlayer-core/` — Tier 1 reliability-critical HTTP API server:
  verdict store, case management. CLI: `nthlayer-core serve`.
- `nthlayer-workers/` — Tier 2 consolidated runtime process (Apache
  2.0): five internal modules — observe, measure, correlate, respond,
  learn. Communicates with core via HTTP API only.
- `nthlayer-bench/` — Tier 3 Textual TUI operator interface.
  Communicates with core via HTTP API only.
- `nthlayer-override-adapter/` — ingests human overrides over HTTP (one
  canonical override, a batch, or any tool's webhook through a configured
  field mapping) and binds each to its verdict by decision ID. It has no
  Slack- or Jira-specific code; a native Slack adapter is deferred
  (opensrm-jmy.17).
- `opensrm/` — OpenSRM specification (no code deps).
- `nthlayer-common/` — shared library: LLM wrappers, providers,
  identity resolution, errors, tier definitions, manifest parser,
  decision records, verdict model.

Active sibling repo: `nthlayer-override-adapter/` — override-event
sidecar (opensrm-jmy.7 + jmy.18). Own repo, own release-please, own
Dockerfile. Console script: `nthlayer-override-adapter serve`.

Separate concern (not in the active count):
`nthlayer-site/` — marketing site (HTML/JS, no Python).

Deprecated standalone repos (`nthlayer-observe`, `nthlayer-learn`,
`nthlayer-measure`, `nthlayer-correlate`, `nthlayer-respond`) were
consolidated into nthlayer-workers 2026-04-26 and removed from local
disk 2026-05-08 under `opensrm-hty.7` (RM.7). Each has a PyPI
deprecation release (`v1.0.0`) emitting `DeprecationWarning`; upstream
GitHub repos remain for historical reference. **Do not reintroduce
them.**

## What does NOT live here

Implementation code, build system, deployment artefacts, generator
examples, generator-specific scripts.

| Looking for… | Now lives in… |
|---|---|
| Generator code (alerts, dashboards, SLOs, OpenSRM parser) | [`nthlayer-generate`](https://github.com/rsionnach/nthlayer-generate) |
| Verdict model, manifest parser, LLM wrapper, CoreAPIClient | [`nthlayer-common`](https://github.com/rsionnach/nthlayer-common) |
| HTTP API, verdict store, case management | [`nthlayer-core`](https://github.com/rsionnach/nthlayer-core) |
| observe / measure / correlate / respond / learn workers | [`nthlayer-workers`](https://github.com/rsionnach/nthlayer-workers) |
| Operator TUI (situation board, case bench) | [`nthlayer-bench`](https://github.com/rsionnach/nthlayer-bench) |
| OpenSRM specification | [`opensrm`](https://github.com/rsionnach/opensrm) |

## What this repo hosts

- `README.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `AGENTS.md`,
  `ATTRIBUTION.md`, `LICENSING_COMPLIANCE.md` — project metadata.
- `action.yml` — GitHub Action for `uses: rsionnach/nthlayer@<sha>`;
  delegates to nthlayer-generate at a pinned version and runs `plan`,
  `validate` or `apply`, failing closed on a result it cannot read
  (opensrm-crpf).
- `mkdocs.yml`, `docs-site/`, `documentation/` — docs site source.
  Dark only, styled by `docs-site/stylesheets/nthlayer.css` to match the
  architecture hub, with the hub's self-hosted fonts (opensrm-wwfc.3).
  `docs/assets/` holds the README banner.
- `docs/` — project-level documentation:
  - `docs/specs/` — current NthLayer specifications.
  - `docs/roadmap/` — proposed/upcoming feature specs.
  - `docs/archived-specs/` — superseded/shipped specs preserved as
    historical record.
  - `docs/superpowers/` — architectural design docs
    (`plans/` + `specs/` + `decisions/`). `decisions/` holds durable
    records of choices and their rejected alternatives; see its
    `README.md` for the required structure. Spec docs describe the
    canonical state, decision docs describe the choices that produced
    it.
  - `docs/testing.md`, `docs/COSTOPTIMISATION.md`,
    `docs/metrics-contract.md` — cross-cutting operational docs.
  - `docs/integration-testing.md` — seven-test-surface harness
    cross-reference (new under the auto-memory retirement).
  - `docs/release-runbook.md` — operator runbook for the full
    ecosystem-wide release pipeline (Phase 5).
  - `docs/r5-gate.md` — the R5 review gate every bead passes before
    merge: pass roster and order, fix-loop, provenance kill checks,
    lock and state files [opensrm-xf73].
- `test/` — cross-repo integration test infrastructure (see
  `docs/integration-testing.md`). Also `test_eco_doctor.sh`, the
  regression suite for `scripts/eco_doctor.py`, and `otel-collector.yaml`,
  the collector config that turns the A1 §4 log events into the §4.5
  `nthlayer_*` counters and the `nthlayer_decision_confidence` gauge
  (opensrm-taz2), tested by `test_otel_collector.py` (opensrm-s4ui),
  which also drives `fake-service.py`'s ai-gate events through it and
  evaluates the demo's `nthlayer_*` queries in Prometheus, the
  verdict-accuracy dashboard's reversal-rate panel included (opensrm-sz3a).
  Also `reviewer_adapter.py` (opensrm-lw3j): the R5 gate's AI reviewer as
  an ai-gate. It reads the archived `r5-state-*-completed.json` records
  through `scripts/r5_record.py` (a record it refuses emits nothing) and
  emits one A1 §4.1 `nthlayer.decision` per blocking lens's review
  (`decision_type` = the lens, `pass` | `block`) and per verdict recorded
  after a review (`decision_type` = `gate`), with no confidence or reversals, at
  each event's own time, paced. A gate pass gets an A1 §4.3
  `nthlayer.outcome` (opensrm-qfdv): `incorrect` (`marked_escape`) at the
  time a `KNOWN_ESCAPES` entry's `determined` names. An entry's `gate_head`
  limits it to the gate whose verdict head it prefixes; without one, a bead
  that passed more than one gate gets no outcome (`escape_ambiguous_record`,
  opensrm-ipem). Or `correct`
  (`escape_window_silence`) once the manifest's `outcome_signal.window` has
  passed with no escape and no candidate in `PENDING_ESCAPE_CANDIDATES`;
  none at all before the first confirmed escape. `demo/specs/r5-gate.yaml`
  (v2) measures it with A1's outcomes ratio and `demo/demo.sh reviewer`
  replays it; the demo Prometheus runs `created-timestamp-zero-ingestion`
  so `increase()` counts a replay's burst. The collector test checks the
  ratio returns a replay's counts. Tests: `test/test_reviewer_adapter.py`,
  run by `ci.yml`.
- `scripts/` — tooling that operates ON the workspace, the category
  hard rule 1 was amended to permit:
  - `eco_doctor.py` + `eco-doctor.sh` — the dependency-range and
    sibling-currency drift detector [opensrm-8hn3]. Depends on nothing
    in the ecosystem, deliberately: a checker that imported the packages
    it checks would fail exactly when they are broken. The workspace
    root's `.claude/bin/eco-doctor.sh` is a shim that execs this.
    `--workspace <dir>` checks the members in another directory than the
    current one: a gate folder, where each path source resolves to the
    pinned sibling, which `SIBLING<FLOOR` holds to the declared floor
    (opensrm-d7ky.2). It also checks each skill the front door ships
    (`skills/<name>/`) against the ecosystem root's `.claude/skills/<name>`:
    a symlink to the front door's copy, or an identical copy, is current;
    absent is `SKILL-MISSING`, different `SKILL-DRIFT` (opensrm-pcb2.2). The
    reference is always `<root>/nthlayer`, the main checkout the links
    target, never `$NTHLAYER_FRONT_DOOR` (a gate changing `skills/` points
    that at the change under review); `--skills-root` names the root
    (default: the current directory, which the shim makes the root), and a
    directory with no `.claude/` is skipped.
    Public surface, all 22 module-level functions:
    - entry point — `main`
    - summary — `finding_class`, `class_counts`, `footer_lines` (opensrm-ttcr)
    - discovery / reporting — `discover_repos`, `check_repo`,
      `check_currency`, `duplicate_name_findings`,
      `duplicate_script_findings`, `skill_findings`
    - repository identity — `repo_identity`, `recorded_common_dir`,
      `unidentified`, `is_main_checkout`
    - manifest and lock reading — `path_sources`, `locked_versions`,
      `version_at`, `working_project`, `canonical`, `git`
    - range arithmetic — `parse_bounds`, `release_tuple`

    The four identity functions arrived with [opensrm-bnal], which made
    REPOSITORY identity rather than directory identity the key a
    duplicate-name finding groups by, so a repo and its worktrees
    collapse to one entry while genuinely distinct repos claiming one
    name still report. `DUPLICATE-SCRIPT` [opensrm-dww5] applies the same
    identity rule to `[project.scripts]` names: two members declaring one
    console script means a co-install's binary depends on install order.

    Finding classes (the `/r5-supervise` pre-flight classifies by prefix;
    the authoritative list is `eco_doctor.py`'s `RANGE_PREFIXES` and
    `CURRENCY_PREFIXES`, which its docstring table and
    `test/test_eco_doctor_classes.py` keep in step; the summary under the
    findings says what is true of each class present, opensrm-ttcr):
    - range, aborts a gate — `STALE`, `LOCK<FLOOR`, `SIBLING<FLOOR`, `SIBLING>CEILING`,
      `NO-CEILING`, `DUPLICATE-NAME`, `DUPLICATE-SCRIPT`,
      `SIBLING-MISSING`, `PARSE-ERROR`, `SKILL-MISSING`, `SKILL-DRIFT`
    - currency, logged only (`--fetch`) — `BEHIND`, `FETCH-FAILED`,
      `NO-UPSTREAM`
  - `install-skills.sh` — links each skill under `skills/` into the
    ecosystem root's `.claude/skills/` (opensrm-pcb2.1): absent is linked, a
    current link is left, another or broken link is replaced, a real
    directory or file is refused (exit 1) and kept. The link targets the
    front door's main checkout (`<root>/nthlayer`, `--front-door` to
    override), so pulling main updates the procedure. Tests:
    `test/test_install_skills.sh`, run by `ci.yml`.
  - `r5_baseline.py` — the baseline of the sequential R5 gate from the
    archived `.claude/r5-state-*-completed.json` records (R5 Gate v2
    Phase A, opensrm-6kqs.1): per bead and lens, reviews, findings by
    severity per review, model steps, lens order;
    `--json` for the replay corpus's `sequential_steps`; `steps_source` says
    which derivation each pass used, `rounds` for a record that carries
    `rounds[]` (opensrm-6kqs.14). Its hook-refused dispatches are
    `r5_record.py`'s `KNOWN_REFUSED`, read by import, not a copy
    (opensrm-6kqs.16). It names every archive it refuses, then exits 2
    (opensrm-edix). A grouped gate is one row, the batch bead's, with its
    `members`, `changed_lines` and `steps_per_member`; a single-bead gate is
    one member, and the summary reports steps per member beside steps per
    gate (opensrm-thm6.6). Standard library
    only. Tests: `test/test_r5_baseline.py`, run by `ci.yml` on the runner's
    Python and on 3.9 (as the shim runs), over synthetic fixtures, one per
    archive pattern (opensrm-6kqs.8). The
    workspace root's `.claude/bin/r5-baseline.sh` is a shim.
  - `r5_corpus.py` — the replay corpus (R5 Gate v2 Phase A.2,
    opensrm-6kqs.2; spec section 6): one entry per archived gate record and
    repo (`meta.json`, `brief.md`, `diff.patch`, `recorded.json`), with a
    fidelity (recorded / derived / counts_only) and `blocking_findings`,
    and with `--bundles` one synthetic git bundle per repo plus
    `bundles.json`. The bundles are release assets on this repo under a
    `corpus-v*` tag (rule 4), never committed; `bundles.json` is copied
    beside the entries, in cúramóir's `fixtures/r5-replay/`. The one
    publishing command, `gh release create corpus-v<N> <DIR>/*.bundle
    --latest=false ...`, is written out in its module docstring
    (opensrm-6kqs.9). A grouped gate's entry is one entry, with none of its
    grouped fields; `KNOWN_ESCAPES` is looked up under each member's id, then
    the batch's, and a build for corpus-v1 (frozen) that would include a
    grouped gate is refused (opensrm-thm6.7). Reads reviewer
    reports and their extractions from the private archive
    `.claude/r5-handbacks/`; only findings and briefs leave it. Standard
    library and git only. Tests: `test/test_r5_corpus.py`, on the runner's
    Python and on 3.9.
  - `r5_findings.py` — the section 6 finding parser (R5 Gate v2 Phase A.3,
    opensrm-6kqs.3). `parse` reads a reviewer report's last line,
    `R5-FINDINGS: [...]`, into findings, the open set, counts, UNPROVEN,
    closures and their rejections; exit 2 means the reviewer is UNAVAILABLE.
    `compare` checks a dry-run replay against a corpus entry's
    `recorded.json`, recomputing fingerprints on both sides. It ports
    cúramóir's `.claude/hooks/lib/r5_findings.py`, which is normative, and
    holds the one claim normaliser `r5_corpus.py` imports, and `schema_lens`
    (r5-state's `edge-cases` to the schema's `edge_cases`), which
    `r5_record.py` and `r5_baseline.py` use. r5-supervise
    calls it through the workspace shim `.claude/bin/r5-findings.sh`.
    Tests: `test/test_r5_findings.py`, on the runner's Python and on 3.9.
  - `r5_record.py` — the section 6 round record (R5 Gate v2 Phase A.4,
    opensrm-6kqs.4). `build` derives `rounds[]` (and the top-level `bead`,
    `repo`, `branch`, `base`, `head`) from an `r5-state.json`'s
    `audit_trail`, keeping every existing field; `validate` checks the shape;
    `sweep <dir>` re-derives every archive in a directory;
    `refused_dispatches` lists the dispatches the hook refused, by a
    `reviewer_dispatch_blocked` event in a record started before
    `STEP3_CUTOFF` or by a row of the history-only `KNOWN_REFUSED` table
    (opensrm-6kqs.14), the one table of hook-refused dispatches, which
    `r5_baseline.py` imports too (opensrm-6kqs.16). It never edits its
    input and refuses, with a reason from a fixed set, a record whose rounds
    would contradict its own `completed_passes`, or one of whose pass
    summaries has no `name` (opensrm-edix). `archive <state> --root <root>`
    is Final step 3a in one command: build, validate, the archive name
    (after the two 3a names, the repo name numbered from 2, opensrm-m57x),
    a move that never overwrites, then the state file removed. r5-supervise
    calls it through the workspace shim `.claude/bin/r5-record.sh`, and
    `r5_baseline.py` re-derives a record's rounds to check them.
    `step <name> [--cwd <dir>] -- <argv...>` runs one round-0 tool and prints
    its measured step (opensrm-6kqs.21). Tests:
    `test/test_r5_record.py`, on the runner's Python and on 3.9.
    A `round0_completed` audit event becomes a `preflight` round, round 1
    (opensrm-6kqs.5), in the spec's v1.16 shape that cúramóir validates:
    the R5-R33 hits under `lenses.provenance` with `model` null, and
    `preflight: {"steps": [...]}` with each tool run's argv, exit, duration,
    output tail and byte count. Events logged before opensrm-6kqs.20 carry
    no steps, so their round has no `preflight` object. A `verdict_recorded`
    event, logged last, becomes the record's `verdict` (state, `tree_sha`,
    `head_sha`); `check <record or
    verdict.json> (--repo <path> [--ref <rev>] | --tree <sha>)` is section 6's
    verdict check, which r5-supervise and epic-executor run before `bd close`:
    exit 0 when the verdict is CLEAN for that exact tree, 2 refused (naming
    the state or the mismatch; a multi-repo record always refuses), 1 could
    not run (opensrm-6kqs.6). A grouped gate's `batch_declared` and
    `member_dropped` events become three optional top-level fields,
    `members`, `batch_size` and `dropped` (opensrm-thm6.3; spec section 6
    v1.20); a record without them is a single-bead gate, and a batch over the
    soft cap is a note.
    A `fixes_applied` event's optional `dispute_actors` (fingerprint to
    `human` or `service`) becomes the fix round's `dispute_actors`, kept for
    the findings that round left `disputed` (opensrm-ra58; spec section 6
    v1.21); a round with no actor has no key.
    A gate run in a gate folder names the commit of every member it read:
    `round0_completed` and `verdict_recorded` carry `pinned_inputs`
    (member to 40-hex commit, the folder's `inputs.json`), and the
    verdict's becomes `verdict.pinned_inputs`. Once round 0 carries them, or
    the state names its `gate_folder`, a verdict without them refuses
    (opensrm-d7ky.2); a `gate_folder` that is not a non-empty string refuses
    too (`bad_gate_folder`). A mid-gate repin is two audit events, never a
    round: `input_repinned` and `round0_rerun` (opensrm-d7ky.12). No
    dispatch and no CLEAN verdict may follow a repin until a re-run is
    green, and the verdict must name the inputs in force. Not spec section 6's `verdict.inputs`, which
    holds optional digests that never refuse.
  - `r5_merge_check.py` — the PR merge check (opensrm-6kqs.6, R5-R49), run by
    the workspace's PreToolUse hook `.claude/hooks/r5-merge-gate.sh` before a
    `gh pr merge`: the PR (named by number with `-R`, or URL) merges only when
    every bead in its commit subjects has an archive for this repo (or an
    epic-executor run's `verdict.json`) whose verdict is CLEAN for the PR
    head's tree (from `gh api`), or one grouped gate's archive covers them all
    as its batch bead, members and dropped members (opensrm-thm6.4), and the
    merge is bound to that head
    (`--match-head-commit`, no `--auto`). Doc-only (`.md`, `.rst`,
    `.txt`, and static `.html`/`.svg`/`.png`/`.jpg`/`.gif`/`.webp`/`.woff2` under
    `docs-site/`, opensrm-73q8), release-please and dependabot PRs are exempt,
    and so is a lock refresh, a PR that only modifies the root `uv.lock`
    (opensrm-hecqw), if it is bound to its head too. A merge it cannot
    judge is refused. It judges with main's `r5_record.py`, never a PR's, so a
    PR that changes the record format is refused with that case named, and
    the owner merges it by hand (opensrm-pu5l). It reads the command with
    `shell_scan.py`. A verdict whose tree is not the head's still covers its
    bead (or batch) with a `merge_verified` record for that head from
    `r5_merge_queue.py`, while GitHub's compare of the PR's base with the head
    is `ahead` or `identical` (opensrm-d7ky.8). Standard library only. Tests:
    `test/test_r5_merge_check.py`, on the runner's Python and on 3.9.
  - `r5_merge_queue.py` — the merge queue (opensrm-d7ky.8; decision
    `docs/superpowers/decisions/gate-folders.md`, "Parallel gates, serial
    merges"; procedure in `docs/r5-gate.md`): `compare` decides whether a gated
    change came through a merge of `main` unchanged (the gated and updated
    `git diff -U0`, `index` lines and hunk positions dropped, byte-identical
    but for a hunk `main` already made at the same line, and `uv.lock` compared
    by the packages it resolves); `verify` checks that and a green round 0 on
    the updated tree, and writes `.claude/r5-merge-verified/<bead>/<head>.json`
    (never over one); `lock` is the per-repo merge lock
    (`.claude/r5-merge-<repo>.lock`, 15-minute lease). Standard library and git
    only. The workspace shim is `.claude/bin/r5-merge-queue.sh`. Tests:
    `test/test_r5_merge_queue.py`, over real git merges, on the runner's
    Python and on 3.9.
  - `install-hooks.sh` — writes one stub per hook under `hooks/` into the
    ecosystem root's `.claude/hooks/` (opensrm-uwvw; decision
    `docs/superpowers/decisions/r5-hooks-in-front-door.md`). The stub runs the
    front door's main-checkout hook with `R5_ECOSYSTEM_ROOT` set to its own
    root, and exits 2 when that hook is missing, so a guard fails closed.
    Absent is installed, the current stub left, another stub or any symlink
    replaced, an identical real copy replaced, a differing real file refused
    (exit 1) and kept, or moved to `.claude/hooks-preinstall/` under
    `--migrate`; writes are a rename over the target. Tests:
    `test/test_install_hooks.sh`, run by `ci.yml`.
  - `shell_scan.py` — the shell scanner both R5 hooks read a Bash command
    with (opensrm-o930): `r5_merge_check.py` for each `gh pr merge`'s
    arguments, `r5_state.py`'s `hook` for a write to a state file. It reads
    bash(1)'s control operators, quoting (`$'...'` included), comments,
    redirections, command substitutions (quoted or not, to `MAX_DEPTH`) and
    heredoc bodies, and raises on an unclosed quote unless told to read to
    the end. Before it each hook had its own tokenizer, and they disagreed: a
    merge inside `"$(...)"` was not seen by the merge check. Standard library
    only. Tests: `test/test_shell_scan.py`, on the runner's Python and on 3.9.
  - `r5_state.py` — the only writer of a gate's state file,
    `.claude/r5-active-<repo>--<bead>.json`, one per gate beside the gate's
    lock `.claude/r5-supervisor-<repo>--<target>.lock` (opensrm-flni;
    per gate since opensrm-d7ky.6, decision
    `docs/superpowers/decisions/per-gate-locks.md`): `init` and `write` read
    the new state on stdin and refuse (exit 2) unless the gate's lock is
    held for that bead (or its epic, `--lock-target`) and the state names
    it, a state written under another bead's lock (an epic's) naming that
    lock as `lock_target`, which the dispatch hook finds it by; a repo or
    bead holding `--` is refused (exit 1); `init` never
    overwrites, `write` refuses a file naming another bead or an
    `audit_trail` that does not begin with the one on disk; `path`
    prints the file. `hook` is the workspace's PreToolUse hook
    `.claude/hooks/r5-state-guard.sh` (opensrm-uhq8): it refuses a Write,
    Edit, MultiEdit or NotebookEdit on an `r5-active-*.json` path, and a
    Bash command in which a literal such path is a write target
    (redirection, `tee`, `mv`, `rm`, `unlink`, `truncate`, `shred`,
    `cp`/`install`/`ln` destination, `sed -i`, `perl -i`, `dd of=`; a
    glob naming `r5-active-` counts); a computed path is not seen. Standard
    library only; `hook` reads the command with `shell_scan.py`, imported
    only for a payload naming a state file. The
    workspace shim is `.claude/bin/r5-state.sh`. Tests:
    `test/test_r5_state.py`, on the runner's Python and on 3.9.
  - `r5_gate.py` — the gate's bookkeeping, one subcommand per transition
    (opensrm-d7ky.5): `pass-start`, `dispatched`, `report-path`, `findings`,
    `unavailable`, `fixes`, `tests`, `commit`, `repinned`, `round0-rerun`
    (a mid-gate repin, opensrm-d7ky.12), `pass-done`, `advisory`,
    `verdict`, `close`. Each appends its event through `r5_state.write` (the
    lock and append-only checks unchanged) with counts from `r5_findings.py`
    and the trail, never typed. The reviewer writes its report to the path
    `report-path` prints; `fixes` refuses a blocking finding left with no
    status, `pass-done` a blocking open set; `verdict`
    refuses a dirty checkout and trial-builds, validates and checks the
    record before logging; after the verdict only `close` runs, and it
    trial-builds the record too. Exit 2 refused (an UNAVAILABLE review included),
    1 could not run. Standard library and git only. The workspace shim is
    `.claude/bin/r5-gate.sh`. Tests: `test/test_r5_gate.py`, a whole
    synthetic gate over a real git repo, on the runner's Python and on 3.9.
  - `r5_provenance_checks.py` — round 0's provenance mechanical checks
    (R5 Gate v2 Phase A.5, opensrm-6kqs.5; R5-R1, R5-R33): over the test
    files changed in `BASE..HEAD`, static checks read at HEAD with `ast`
    (module-level skip, layout-relative path, early return in a test body,
    swallowing except, collection-time parametrise without a minimum) and,
    unless `--static-only`, runtime checks in the repo's own environment
    (zero-collecting module, changed test SKIPPED or deselected). Each hit is
    a blocking section 6 provenance finding; exit 0 clean (or `--help`,
    which prints no JSON), 2 hits, 1 a check that could not run. Standard library and git only. Tests:
    `test/test_r5_provenance_checks.py`, on the runner's Python and on 3.9.
  - `eco_gate.py` — the gate folder builder (opensrm-d7ky.1; decision
    `docs/superpowers/decisions/gate-folders.md`): `build` makes
    `<eco>/.gates/<batch>/`, the gated repo as a worktree on its branch and
    each member the gate reads as a detached worktree at a recorded SHA
    (`--pin`, else the main checkout's upstream as last fetched), writes
    `inputs.json` (the SHAs and the absolute roots the gate runs under), and
    verifies it; `verify` re-checks the folder (`--json` gives each check's
    id); `env` prints the roots as `export` lines; `repin` moves one input
    and keeps the history; `teardown` refuses while an `r5-active-*.json`
    names the folder or a worktree is dirty. `scratch` makes the provenance
    pass's throwaway detached copy of the gated head at
    `<folder>/<repo>.scratch`, `scratch-remove` throws it away (dirty or
    not), and `postcheck --head <sha>` checks the gate worktree is on its
    branch at that head and clean, with the scratch copy gone
    (opensrm-d7ky.4); teardown removes a scratch copy too. `build --at <sha>`
    makes the merge queue's `<batch>-merge` folder, the gated repo detached at
    the updated head, which `verify` checks as `gated-at` (opensrm-d7ky.8).
    Never fetches. Standard library
    only. The workspace shim is `.claude/bin/eco-gate.sh`. Tests:
    `test/test_eco_gate.py`, on the runner's Python and on 3.9.
  - `gate_overlap.py` — the kickoff overlap check (opensrm-d7ky.9): the files
    a new batch's branch shares with each branch in flight in its repo (gate
    folders on a branch, and each of the repo's `r5-active-<repo>--*.json`
    heads), each
    read as `git diff --name-only merge-base..tip` against `main@{upstream}`.
    Advisory, exit 0 whatever it finds (3 when a repo or ref cannot be read):
    it steers batch formation, and the merge queue is the guarantee. Standard
    library and git only. The workspace shim is `.claude/bin/gate-overlap.sh`.
    Tests: `test/test_gate_overlap.py`, on the runner's Python and on 3.9.
  - `three_tier_refs.py` — the commit each component is checked out at in
    one leg of `integration-three-tier.yml` (`main`, or `released`: the
    latest published, non-prerelease release), with `refs` overrides that
    must name an existing tag or branch, never a SHA; it
    writes the tag, commit and how far main is ahead to the job summary
    (opensrm-1uth). Standard library and `gh`. Tests:
    `test/test_three_tier_refs.py`, on the runner's Python and on 3.9.
  - `docs_drift.py` — the docs drift check (opensrm-wwfc.5; decision
    `docs/superpowers/decisions/docs-drift-check.md`). Pages declare what
    they describe in front matter (`sources:` with `path`, `symbol`, `env`,
    `field`, `command`: a console script, subcommand and flags read
    statically from the member's argparse CLI, opensrm-ross), or in
    `docs/docs-sources.yaml` for files that cannot carry it;
    `docs-drift.yaml` names the roots, members and v2 schema. `check`
    exits 2 on a citation that no longer holds in the member checkouts
    under `--root`, 1 when it cannot run, and `--list-uncited` names the
    pages that cite nothing (opensrm-5ju4); `affected --changed` lists the
    pages citing changed paths, or a command citation whose member
    `pyproject.toml` or (with `--root`) console-script module changed
    (opensrm-ejor), which `/r5-supervise` round 0 logs as the advisory
    `docs_drift_advisory` event. Reads files and parses Python with `ast`;
    runs nothing. Needs PyYAML. Tests: `test/test_docs_drift.py`, run by
    `docs-drift.yml`.
  - `canary_watch.py` — the consumer canary watcher (opensrm-nzs2.10;
    decision `docs/superpowers/decisions/canary-alerting-and-floor-script.md`):
    for core, workers, bench, override-adapter and generate, the newest
    completed `common-main-canary.yml` run on `main` (red when it did not
    succeed, none finished in 48 hours, or the workflow is missing) and
    `scripts/common_floor_tag.py` compared with core's by git blob SHA. It also
    reads the newest weekly `lock-refresh.yml` run (opensrm-hecqw): red when it
    failed or is over 8 days old. A consumer that has not copied the workflow
    yet is not red; `LOCK_REFRESHERS` names those that have. A failed read is
    red, never green. `--issue` keeps one front-door issue with a fixed title
    open while red and closes it on green. Standard library and `gh`. Tests: `test/test_canary_watch.py`, on the runner's
    Python and on 3.9.
  - `meta-resolve-check.sh` — fails when `pip install nthlayer` would
    hold a tier below its newest in-range release, or a tier's newest
    release is outside its range [opensrm-z1kq], or a range spans more
    than one major [opensrm-jz03].
- `hooks/` — the R5 gate's workspace hooks, versioned here for the reason
  `skills/` is (opensrm-uwvw): `r5-lock.sh` (the per-gate supervisor lock; `wait`
  blocks in the background until a gate lock, or with `--lock` the merge lock,
  is freed, stale or timed out, opensrm-qk8w),
  `r5-parallel-block.sh` (one reviewer in flight per gate), the shims
  `r5-merge-gate.sh` and `r5-state-guard.sh`, and `lib/resolve-ecosystem-root.sh`,
  which finds the root from `$R5_ECOSYSTEM_ROOT` (the installed stub sets it),
  else the working directory, never from `$NTHLAYER_ECOSYSTEM_ROOT`
  (opensrm-d7ky.13). Installed by `scripts/install-hooks.sh`; tested by
  `test/test_r5_hooks.sh`, which runs them through installed stubs.
- `skills/` — the procedure skills every session in the workspace runs,
  versioned and reviewed here because the ecosystem root, where Claude Code
  loads them, is in no repo (opensrm-pcb2). `skills/lane/SKILL.md` is
  `/lane <repo>`: a lane's kickoff, work, gate, merge, release cadence and
  loop. `skills/r5-supervise/`, `skills/audit-supervise/` (with its four
  reviewer templates) and `skills/handoff/` are the R5 gate supervisor, the
  four-pass audit supervisor and the session handoff (opensrm-f7iv).
  Installed by `scripts/install-skills.sh`; eco-doctor reports drift.
- `eval/` — the respond eval (opensrm-pf17): incident cases from public
  postmortems (`cases/`, two synthetic `sample-*` cases that never count),
  `harness.py` (one case once through real core and workers in one
  process; `post_signals` and `drive` also take a caller's core client,
  clock and long-lived modules, for Night Shift, opensrm-tmws; and
  `service_manifest` builds the eval's v2 manifest, which `sim/fleet.py`
  extends, opensrm-b845.2),
  `grade.py` (scores from the pipeline's structured results),
  `run_eval.py` (all cases N times to a JSON and Markdown report in
  `reports/`; the report names any case whose snapshot carried manifest
  context, and `test_eval_harness.py` checks no case's manifest gives any,
  opensrm-tko8.7), and `models.yaml` (model to training cutoff, and the price
  Night Shift's cap needs; a model missing there stops a run before any paid
  call). An operator tool, never imported
  by a component. Spec:
  `docs/superpowers/specs/2026-12-10-respond-eval-design.md`; how to run:
  `eval/README.md`.
- `sim/` — Night Shift (epic opensrm-b845): a fictional fleet whose
  generated incidents run through the real pipeline to fill the Bench.
  `fleet.py`, `recipes.py` (shapes and clarity in the eval's case schema),
  `schedule.py` (the cooldown rule) and `night_shift.py plan`
  (opensrm-ukja), `simulated_operator.py` (decides a proposal by the answer
  key and writes through the Bench's own functions, under its decision lease
  (opensrm-ej77t), as `nthlayer-sim`) and
  `report.py` (the morning report) (opensrm-xjgb.1). `run_loop.py` runs a
  night's incidents and resumes one stopped at any point, `core_process.py`
  starts and stops the night's own core, `meter.py` counts tokens for the
  spend cap, and `night_shift.py run` and `bench` are the commands
  (opensrm-xjgb.2). Output in `sim-output/<run-id>/`
  (gitignored). An operator tool, never imported by a component. Spec:
  `docs/superpowers/specs/2026-12-16-night-shift-design.md`; how to run:
  `sim/README.md`.
- `demo/` — runnable cascading-failure scenario, `demo.sh`
  orchestrator, example OpenSRM specifications.
- `.github/workflows/`:
  - `docs.yml` — docs site build + GitHub Pages deploy.
  - `ci.yml` — `bash -n` across `demo/`, `test/`, `scripts/` and `hooks/` *.sh
    (opensrm-0buj); `ruff check` over the same three directories
    (opensrm-u5dw.1), `eval/` (opensrm-pf17.2) and `sim/` (opensrm-ukja);
    the `test_eco_doctor.sh` regression suite
    (opensrm-8hn3); `test/test_eco_doctor_classes.py` (opensrm-ttcr);
    `test/test_install_skills.sh` (opensrm-pcb2.1);
    `test/test_r5_baseline.py` (opensrm-6kqs.1);
    `test/test_r5_corpus.py` (opensrm-6kqs.2);
    `test/test_r5_findings.py` (opensrm-6kqs.3);
    `test/test_r5_record.py` (opensrm-6kqs.4);
    `test/test_r5_provenance_checks.py` (opensrm-6kqs.5);
    `test/test_shell_scan.py` (opensrm-o930);
    `test/test_r5_merge_check.py` (opensrm-6kqs.6);
    `test/test_r5_state.py` (opensrm-flni);
    `test/test_install_hooks.sh` and `test/test_r5_hooks.sh` (opensrm-uwvw);
    `test/test_eco_gate.py` (opensrm-d7ky.1);
    `test/test_r5_merge_queue.py` (opensrm-d7ky.8);
    `test/test_r5_gate.py` (opensrm-d7ky.5);
    `test/test_gate_overlap.py` (opensrm-d7ky.9);
    `test/test_reviewer_adapter.py` (opensrm-lw3j);
    `test/test_three_tier_refs.py` (opensrm-1uth);
    `test/test_canary_watch.py` (opensrm-nzs2.10);
    `test/test_action.py` (opensrm-crpf: action.yml's run step against a
    fake nthlayer replaying `test/fixtures/action/`, recorded from the
    pinned generate by `record.sh`);
    `test/test_workflow_actions.py` (opensrm-zfji3: outside actions pinned to
    commits, no workflow merging a pull request, and the privileged jobs with
    their steps and permissions; a new one is added to its lists on purpose);
    `test/test_release_please_tags.py` (opensrm-j6ou);
    `test/test_meta_readme.py` (opensrm-1yk3: the meta-package README's
    stated majors and newest upgrade section match the ranges and manifest); and
    `test/test_docs_site_assets.py` (opensrm-wwfc.3: every extra_css file
    and every url() in it exists, which `mkdocs build --strict` does not
    check).
  - `meta-resolve.yml` — `scripts/meta-resolve-check.sh`, nightly and on
    PRs (opensrm-z1kq).
  - `error-budget-seam.yml` — `test/test_error_budget_seam.py` against
    the published nthlayer-generate and nthlayer-workers, nightly and
    on PRs (opensrm-h0at); per request-ratio kind, with a witness per kind
    and generate's deliberate skips pinned by bead (opensrm-zo0o). The
    test takes the ecosystem root from `NTHLAYER_ECOSYSTEM_ROOT`, which the
    workflow sets; a local run must set it too (opensrm-x7y2).
  - `slo-kind-seam.yml` — `test/test_slo_kind_selection_seam.py`: every
    read of an SLO's kind in generate, workers, core and bench src/ either
    leaves judgment SLOs out (they load as `availability`, opensrm-5r2q) or
    is in its `LEDGER` with a reason, and no entry is stale; consumer
    source at `main`, nothing installed; nightly and on PRs (opensrm-gsln).
  - `demo-specs.yml` — `test/test_demo_specs_load.py`: every manifest in
    `demo/specs` loads through the published nthlayer-common; every SLO of
    an srm/v1 demo spec must declare `indicator.query`, and the loaded SLOs
    must be exactly the file's, each with that query (opensrm-gx3e);
    `r5-gate.yaml` is v2, its `outcomes` judgment SLO held to its own shape
    (opensrm-qfdv). Also
    `test/test_demo_specs_migrate.py`: the srm/v1 files migrate with the
    published nthlayer-generate, keeping their SLOs: classical ones by name
    and query, judgment ones by type, loaded as `{service}-{type}`
    (opensrm-jg1e, opensrm-a742).
    Nightly and on PRs.
  - `otel-collector.yml` — `test/test_otel_collector.py` against the
    pinned otelcol-contrib image, with `fake-service.py --type ai-gate` (published
    nthlayer-common[otel]) and the pinned Prometheus evaluating the demo's
    `nthlayer_*` SLI query and alert rules, on PRs (opensrm-s4ui).
  - `demo-paths.yml` — `cmd_start` path-resolution regression test
    (opensrm-oey5), plus demo.sh's core start commands checked against
    core main's declared scripts and subcommands via a sparse checkout
    (opensrm-92z3.1); push/PR and nightly (opensrm-7bmn). Also
    `test/test_demo_live_view.sh`: `demo.sh demo` is the live view,
    nthlayer-bench against the demo core plus Grafana and Prometheus's
    error-budget graph, with bench's script and flags read from a sparse
    checkout of bench and the series from common (opensrm-a5dh); it starts
    bench with an operator name (opensrm-b0pd0).
    And `test/test_demo_frozen_locks.sh`: every `uv run` demo.sh points at
    a sibling is `--frozen`, so a lock made stale by a common release is
    never rewritten in a sibling's checkout (opensrm-rav4).
    And `test/test_demo_scrape_targets.sh`: `demo.sh start` waits until
    every Prometheus scrape target is up and fails naming the ones that
    are not, against a stub of the documented `/api/v1/targets` answer
    (opensrm-adza; `test_demo_generate.sh` checks the real Prometheus).
    And `test/test_demo_model.sh`: which model `demo.sh` runs the workers
    with; an Anthropic key alone leaves nthlayer-common's default
    (opensrm-s6f4m).
  - `demo-start-lock.yml` — `cmd_start` concurrent-invocation lock
    regression test (opensrm-36es).
  - `demo-generate.yml` — `test/test_demo_generate.sh`: `demo.sh start`
    runs nthlayer-generate's `generate-recording-rules` over `demo/specs`
    and the demo Prometheus loads the files through
    `test/docker-compose.yml`'s `NTHLAYER_GENERATED_RULES_DIR` mount
    (observe's error budgets come from them); real generate and common at
    `main`, pinned Prometheus and promtool; push/PR and nightly
    (opensrm-oj7a). Also `test/test_demo_dashboards.sh`: `demo.sh start`
    runs generate's `generate-dashboard` over `demo/specs` and POSTs each
    file, as written, to the pinned Grafana's `/api/dashboards/db`; every
    dashboard is then readable by the anonymous viewer (opensrm-ama5).
  - `release.yml` — meta-package release to PyPI (triggered on
    `meta-v*` tags).
  - `integration-three-tier.yml` — cross-repo three-tier integration
    test, and in its `thresholds` job `test/integration-thresholds.sh`
    (judgment thresholds via core and workers, opensrm-x0r9)
    (`workflow_dispatch` + nightly cron). The three-tier run ends by
    playing the operator (it resolves the incident's case through the API)
    and asserting learn's retrospective closes by `quiet` with respond's
    verdicts in its timeline (opensrm-mtxr). Each job runs a `main` leg and
    a `released` leg (latest releases, resolved by
    `scripts/three_tier_refs.py`); see `docs/integration-testing.md`
    (opensrm-1uth).
  - `retrospective-seam.yml` — `test/test_three_tier_retrospective.py`, the
    retrospective commands of `test/three_tier_assertions.py` against the
    real core app in one process, siblings at `main`; and
    `test/test_three_tier_lib.sh`, the harness library's quiet-period
    floor. Nightly, and on PRs/pushes touching either test, the helper or
    the library (opensrm-mtxr). Also `test/test_three_tier_content.py`:
    the content checks the three-tier run makes on the breach, snapshot,
    case, heartbeat and bench result, each shown to refuse a wrong row
    (opensrm-yze8).
  - `r5-record-curamoir.yml` — `test/test_curamoir_record_seam.py`: a
    preflight round `scripts/r5_record.py` derives goes through cúramóir's
    own `record.start` and `append_round` unchanged, at a pinned cúramóir
    commit (`CURAMOIR_SRC`; unset fails, never skips). On PRs touching
    `r5_record.py`, the `r5_provenance_checks.py` and `r5_findings.py` it
    imports, the test or the workflow, and nightly (opensrm-6kqs.20). Its
    `curamoir-main` job runs the same test against cúramóir's main, nightly
    and on dispatch only, so cúramóir moving shows up there, never on a
    front-door PR (opensrm-6kqs.21).
  - `override-binding-smoke.yml` — `test/test_jmy18_smoke.py`, the real
    override-adapter against the real core app in one process, siblings at
    `main`; nightly, and on PRs/pushes touching the test (opensrm-qgmy).
  - `change-ingestion-seam.yml` — `test/test_change_ingestion_seam.py`: a
    deploy posted to the real core app reaches workers' correlation
    snapshot and respond's investigation prompt, core and workers in one
    process, siblings at `main`; nightly, and on PRs/pushes touching the
    test, the workflow or `pyproject.toml` (opensrm-l6qh.4). The manifest's
    runbook and documentation reach the snapshot and the prompt too
    (opensrm-tko8.7).
  - `infra-case-seam.yml` — `test/test_infra_case_seam.py`: an observe
    `slo_status` breach posted to the real core app becomes correlate's
    snapshot with no `parent_ids`, and respond's late case is anchored on
    triage's verdict (or its degraded escalation when triage fails), with
    `GET /cases/{id}`, the anchor's ancestors and its descendants answered by
    core, core and workers in one process, siblings at `main`; nightly, and on
    PRs/pushes touching the test, the workflow or `pyproject.toml`
    (opensrm-jxp4, from opensrm-czlx).
  - `takeover-seam.yml` — `test/test_takeover_seam.py`: two workers runners
    against the real core app in one process, siblings at `main`; the one
    that stands by takes over when the other is killed or stops, and core
    ends with one snapshot, one case and one verdict per agent step;
    nightly, and on PRs/pushes touching the test, the workflow or
    `pyproject.toml` (opensrm-hkcw).
  - `eval-harness.yml` — `test/test_eval_harness.py`,
    `test/test_eval_grade.py` and `test/test_eval_harness_drive.py`
    (cases on one core with shared modules, opensrm-tmws): the respond
    eval's case files, harness, grader and `run_eval.py`, on the canned LLM stub, core and workers in
    one process, siblings at `main`; nightly, and on PRs/pushes touching
    `eval/`, the tests or the workflow (opensrm-pf17.2).
  - `night-shift.yml` — `test/test_sim_generator.py` and
    `test/test_sim_schedule.py` (fleet, recipes, clarity, isolation),
    `test/test_sim_operator.py` (the decision table through the real core app,
    correlate and respond with scripted model answers, and its records against
    the Bench's), `test/test_sim_report.py` (opensrm-xjgb.1),
    `test/test_sim_run_loop.py` (stub nights on a real core process, killed
    before every write and resumed; the spend caps over a fake model
    transport; opensrm-xjgb.2) and `sim/night_shift.py plan`, no model, in core's environment with
    workers and bench; nightly, and on PRs/pushes touching `sim/`, `eval/`,
    the tests or the workflow (opensrm-ukja).
  - `component-state-seam.yml` — `test/test_component_state_seam.py`:
    every module `nthlayer-workers serve` registers saves its state to the
    real core app and restores it into a fresh module unchanged, through
    the runner's own save and restore, core and workers in one process,
    siblings at `main`; nightly, and on PRs/pushes touching the test, the
    workflow or `pyproject.toml` (opensrm-gjf0, from opensrm-youu).
  - `core-feed-lease-seam.yml` — `test/test_core_feed_lease_seam.py`:
    common's `CoreAPIClient` change feed (`get_events`, `iter_events`) and
    named leases against the real core app in one process, siblings at
    `main`: paging, resume, the kinds filter, an unknown kind's 422, a
    drained long poll, and a lease granted, renewed, held, released and gone,
    with names that need quoting; nightly, and on PRs/pushes touching the
    test, the workflow or `pyproject.toml` (opensrm-emlf.2, from opensrm-4m8e).
  - `canary-watch.yml` — `scripts/canary_watch.py --issue`, nightly and
    on dispatch: every consumer's common-main canary and floor-tag script,
    one issue kept open while red; on PRs touching the script, its test or
    the workflow, only the tests run (opensrm-nzs2.10).
  - `action-smoke.yml` — the GitHub Action run as consumers run it
    (`uses: ./`) against the nthlayer-generate release it pins: `plan` passes a
    valid v2 manifest and fails one the parser refuses, `validate` passes
    the valid one and fails one only the v2 schema refuses; nightly and on
    PRs touching `action.yml` (opensrm-crpf, opensrm-3r0b).
  - `docs-drift.yml` — `test/test_docs_drift.py` and
    `scripts/docs_drift.py check` over this repo's citations, every member
    checked out at `main` side by side; nightly and on PRs (opensrm-wwfc.5).
  - `publish-docker.yml` — Docker image publish.
- `meta-package/` — source for `pip install nthlayer`. Dependency-
  only; pins core / workers / bench / generate at matching versions.
- Git tags `v0.1.0a2`–`v0.1.0a20` — preserved; pinned consumers
  continue to resolve to historical commits.

## Hard rules

These are load-bearing — wrong-side mistakes break downstream
consumers, scramble the release pipeline, or pollute the ecosystem
hub with implementation drift.

1. **No component implementation in this repo.** Implementation lives in
   the per-tier repos. The test is **who consumes it**:

   | | belongs here | belongs in a component repo |
   |---|---|---|
   | consumer | the ecosystem, an operator, or CI | end users, via an installed package |
   | imported by a component? | never | yes |
   | ships in a wheel? | no | yes |

   So integration harnesses (`test/`), demo orchestration (`demo/`), and
   tooling that operates ON the workspace (`scripts/`) belong here, in
   any language. A module a component imports, or that ships to a user,
   does not — if you are reaching for `src/`, you are in the wrong repo.

   **AMENDED 2026-09-28 (opensrm-8hn3). This deliberately widens the
   previous rule, which read:**

   > No application code in this repo. Implementation lives in the
   > per-tier repos. If a change feels like Python source, you are in
   > the wrong repo. The exception is `meta-package/pyproject.toml`,
   > which is dependency-only (no modules).

   That meant no Python outside `meta-package`, and it was intended
   literally. Two things followed from keeping it: the four Python files
   already in `test/` (`three_tier_assertions.py`,
   `webhook-receiver.py`, `fake-service.py`, `test_jmy18_smoke.py`,
   all linted by `ci.yml`) were drift against it, and workspace tooling
   had nowhere to live but the ecosystem root — which is not a git repo
   (rule 5), so anything there is unversioned, untested, and lost with
   the directory. `eco-worktree.sh` still sits there for that reason
   (the r5 hooks moved to `hooks/` under opensrm-uwvw).

   The widening buys version control and CI for tooling whose job is
   catching silent failure. Judging it worth the cost is a decision, not
   an observation; recorded here rather than left implicit. Exceptions
   still named explicitly: `meta-package/pyproject.toml` is
   dependency-only (no modules), and `scripts/eco_doctor.py`
   deliberately depends on nothing in the ecosystem — a checker that
   imported the packages it checks would fail exactly when they are
   broken.

   **Reviewed 2026-11-18 (opensrm-qgmy):** the six Python files in
   `test/` and `demo/` that predate the amendment all stay. Five are
   load-bearing helpers for `demo.sh` and the integration scripts.
   Four of the six import ecosystem packages. The integration and demo
   scripts resolve them from the sibling checkouts (`uv run
   --directory`), at `main` in CI; that coupling is deliberate, a
   harness for the seam on `main`. `otel-collector.yml` runs
   `fake-service.py` against published `nthlayer-common[otel]`, and the
   error-budget seam test covers published packages too.
   `test_jmy18_smoke.py` was the real drift (ruff-excluded, run by no
   CI). It needs core and the override-adapter in one environment, which
   no component repo has, so it stays and now runs in
   `.github/workflows/override-binding-smoke.yml`.

2. **`action.yml` consumers are external production CI.** Pin the
   action's delegated invocation to a specific `nthlayer-generate`
   tag, **never `main`** — drift in the delegated version is a
   silent regression for every consumer. The pinning invariant and
   the option-2 delegation rationale are in
   `docs/superpowers/specs/2026-04-26-nthlayer-frontdoor-cleanup-proposal.md`.

3. **The repo URL and stars are first-class social proof — do not
   change them.** Consumer pinning lives at this URL. Same applies
   to legacy tag `v0.1.0a*`: preserved for historical pinning,
   resolves to historical commits, not updated.

4. **Tag namespaces are disjoint.**
   - `v0.1.0a*` — legacy generator releases (historical).
   - `meta-v*` — PyPI meta-package releases. Triggers `release.yml`.
   - Sub-package `v*` tags live in their own repos.
   - `corpus-v*` — R5 replay corpus releases: the synthetic per-repo
     bundles `scripts/r5_corpus.py --bundles DIR --release-tag corpus-vN`
     writes, as release assets (opensrm-6kqs.2). One release per corpus
     version, never edited after publication (a changed corpus is a new
     N), created with `--latest=false` so the meta-package stays the latest
     release. No workflow runs on it, which
     `test/test_r5_corpus.py::test_no_workflow_runs_on_a_corpus_tag` checks.

   Do not push a tag in the wrong namespace.

5. **The workspace root is not a git repo.** The parent dir
   (`nthlayer-ecosystem/`) hosts sibling clones of every active
   member plus three local-only convenience files (`pyproject.toml`,
   `CLAUDE.md`, `README.md`). Never committed. CI and per-repo
   `uv sync` use each member's own `pyproject.toml` + `uv.lock`. The
   workspace pyproject is dev-convenience only. Rationale:
   `opensrm-hty.6` (RM.6).

6. **`docs/superpowers/specs/` and `docs/superpowers/plans/` are
   load-bearing planning surfaces, not historical notes.** Adding to
   them is fine; rewriting an existing decision record is not — it
   destroys the audit trail.

## When working in this repo

Most changes are documentation, ecosystem specs, or test/demo
infrastructure. Implementation work goes in the relevant component
repo (each has its own CLAUDE.md describing its conventions).

- README / CHANGELOG edits — straightforward markdown.
- Docs site changes — edit `docs-site/`, push, watch `docs.yml`
  deploy to GitHub Pages.
- Spec and design doc edits — files under `docs/specs/`,
  `docs/roadmap/`, `docs/archived-specs/`, `docs/superpowers/`.
  Update relevant cross-references in CLAUDE.md when shape or
  location changes.
- Test/demo infrastructure — `test/integration-three-tier.sh`
  exercises the three-tier stack; `demo/demo.sh` drives the
  cascading-failure scenario. See script headers for invocation,
  `docs/integration-testing.md` for the cross-reference, and
  `docs/superpowers/specs/` for design rationale.

## PyPI meta-package

`meta-package/` is the authoritative source for
`pip install nthlayer`:

- **Purpose:** friendly entry point for evaluators, demos, and local
  dev. For production, install individual tiers.
- **Content:** dependency-only (`packages = []`); no Python modules,
  no console scripts.
- **Pinning:** compatible ranges, one per tier: floor = the release
  current when the range was last set, ceiling = the next major
  (opensrm-z1kq, ruling 2026-11-02). Patch and minor releases flow to
  `pip install nthlayer` without a meta release; a new major of any
  tier needs one. `nthlayer-common` is a transitive dep.
  `scripts/meta-resolve-check.sh` (nightly, `meta-resolve.yml`) fails
  when a tier would be installed below its newest in-range release, or
  when its newest release is outside the range (raise it, cut a meta
  release).
  (Exact pins, the earlier policy,
  left 1.0.2 installing core/workers/bench 1.6.0.)
- **Tag namespace:** `meta-v*` (e.g. `meta-v1.0.0`). Separate from
  legacy `v0.1.0a*` and from sub-package tags.
- **First release:** `meta-v1.0.0` — published;
  `pip install nthlayer==1.0.0` resolves the full ecosystem closure.
- **Workflow:** `.github/workflows/release.yml` (triggered on
  `meta-v*` push + `workflow_dispatch`). Trusted publishing.

## CI / Release pipeline

The nthlayer front-door repo uses `googleapis/release-please-action`
for the meta-package. Config: `release-please-config.json` (package
type `python`, component `meta`, package path `meta-package/`) +
`.release-please-manifest.json` (version anchor at `meta-package/`).
Tags follow `meta-v*` (e.g. `meta-v1.0.0`), kept separate from the
legacy `v0.1.0a*` generator tags and from sub-package tags.
`meta-vv1.0.1`–`meta-vv1.0.3` are the exception: `tag-separator` was
`-v` with `include-v-in-tag` on, and release-please's own tag parser
cannot read a `vv` tag back. Since opensrm-j6ou the separator is `-`;
a `last-release-sha` bridge carried release-please across to
`meta-v2.0.0`, the first release it can read, and was removed after it
(opensrm-j7uw). Never push a `meta-v1.0.x` tag: `release.yml` publishes
on any `meta-v*` tag.
`test/test_release_please_tags.py` checks the next tag against
release-please's parser and `release.yml`'s filter. Commit
taxonomy: `feat` / `fix` / `perf` / `deps` / `docs` surface in the
changelog; `chore` / `test` / `ci` / `build` / `style` / `refactor`
are hidden (refactor also hidden here, unlike the library repos).

**No smoke gate.** The meta-package is dependency-only
(`packages = []`, no Python modules, no console scripts). Nothing to
smoke-test at install time — the gate pattern used by the four library
repos does not apply here. `release.yml` goes straight from
`twine check` to PyPI trusted-publishing.

**Dependabot** (`.github/dependabot.yml`): declares the `uv` ecosystem
pointing at `/meta-package` (`pyproject.toml` only; there is no
lockfile) on a Monday-morning Europe/Dublin schedule, with
`versioning-strategy: increase-if-necessary`. Since the tiers are
compatible ranges, patch and minor releases reach installs without a
PR; dependabot opens one only for a new major, grouped across
`nthlayer-*` (opensrm-z1kq). A `github-actions` entry covers the
workflows' action versions.

**Outside actions are pinned** [opensrm-zfji3]. An action from outside GitHub
is pinned to a commit, with its version in a comment, in every workflow;
GitHub's own `actions/*` and `github/*` stay on a major tag. Dependabot
proposes updates on Mondays and nothing merges them by itself. Before merging
one, read the action's changes and check that its new commit is what the
version's tag names (`gh api repos/<owner>/<repo>/commits/<tag> --jq .sha`): no
test can. A job that can write, publish or read a secret keeps no uv cache,
because other jobs write it.

`release-please.yml` mints a short-lived GitHub App token
(`actions/create-github-app-token@v3`, App `nthlayer-release-bot`,
secrets `RELEASE_APP_ID` / `RELEASE_APP_PRIVATE_KEY`) and passes it to
`release-please-action` as `token:`, so release PRs are authored by
the App identity rather than `GITHUB_TOKEN`. This makes PR CI run
ungated and lets the `meta-v*` release tag auto-fire `release.yml` — it
retires the former manual `GITHUB_TOKEN` cascade-block workaround
(opensrm-l58r / lt91). NOTE: `release.yml` here is single-trigger
(`push: tags: meta-v*` + `workflow_dispatch`), so the l58r
double-trigger dedup does **not** apply.

For the full cross-repo release procedure — coordinating per-library
release-please runs, bumping the meta-package pins, and post-release
PyPI verification — see `docs/release-runbook.md` (added Phase 5).

## Spec + planning references (canonical entry points)

Architectural design docs live under `docs/superpowers/`. The
following are the load-bearing references; the full list is in
`docs/superpowers/specs/` and `docs/superpowers/plans/`.

- Three-tier architecture decision:
  `docs/superpowers/specs/2026-04-21-spec-revision-summary.md`.
- Six-repo consolidation rationale:
  `docs/superpowers/specs/2026-04-21-repo-consolidation-recommendation.md`.
- Front-door cleanup proposal:
  `docs/superpowers/specs/2026-04-26-nthlayer-frontdoor-cleanup-proposal.md`.
- v1.5 epic plan:
  `docs/superpowers/plans/2026-04-21-nthlayer-v1.5-epic-tree.md`.
- Phase 0 decisions ratified:
  `docs/superpowers/plans/2026-04-21-phase-0-decisions.md`.
- V2 reconciliation report:
  `docs/superpowers/specs/2026-04-20-v2-reconciliation-report.md`.
- Core API security audit (P4-SEC.1):
  `docs/superpowers/specs/2026-05-06-core-api-security-audit.md`.
- Dependency security audit (P4-SEC.3):
  `docs/superpowers/specs/2026-05-06-dependency-security-audit.md`.
- Override Adapter Sidecar design + plan (opensrm-jmy.7):
  `docs/superpowers/specs/2026-05-15-jmy7-override-adapter-sidecar-design.md`
  + `docs/superpowers/plans/2026-05-15-jmy7-override-adapter-sidecar.md`.
- Override Verdict-Binding Path design + plan (opensrm-jmy.18):
  `docs/superpowers/specs/2026-05-20-jmy18-override-verdict-binding-design.md`
  + `docs/superpowers/plans/2026-05-20-jmy18-override-verdict-binding.md`.

OpenSRM specification (the format itself) lives in
[`opensrm`](https://github.com/rsionnach/opensrm).

## v1.5 vs v2 boundary (summary)

| Capability | v1.5 | v2 |
|-----------|------|-----|
| Verdict identity | String IDs (`vrd-...`) | IPLD CIDv1 (canonical CBOR) |
| Verdict encoding | JSON TEXT | Canonical CBOR BLOB |
| Tamper evidence | Hash chain (nthlayer-common/records) | Rekor daily Merkle root anchoring |
| Correlation engine | asyncio session windows | Bytewax dataflow (optional) |
| Authorisation | Respond owns execution (safe-actions) | authorise + executor in core (Regorus, Biscuit) |
| LLM wrapper | `llm_call()` + Instructor additive | `LLM` class refactor |
| Bench delivery | Local terminal only | textual-serve SaaS |

Per-spec reconciliation in
`docs/superpowers/specs/2026-04-20-v2-reconciliation-report.md`.

## Where to find detail

- Integration testing harness, demo.sh guards, three-tier boot
  sequence: `docs/integration-testing.md`.
- AGENTS.md (short working guide): commands, layout, conventions, git
  workflow, beads.
- Per-component CLAUDE.md files describe each component's conventions.
- Project memory / Rob's preferences across sessions:
  `~/.claude/projects/-Users-robfox-Documents-GitHub-nthlayer-ecosystem/memory/MEMORY.md`.
- Beads: `cd opensrm && bd ready --json`.
