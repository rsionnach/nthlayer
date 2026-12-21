# Docs drift check: pages cite their sources, a checker flags stale ones

Bead: opensrm-wwfc.5 (batch opensrm-9zcq). Taken under "Decide, don't block"
(Rob, 2026-12-21). The three open questions the bead named were decided by
Claude, not ruled by Rob. Reverse any of them by editing this file and the
bead.

## Decision

A docs page declares the things it describes. `scripts/docs_drift.py` checks
each declaration against the member repos' checkouts and reports the ones
that no longer hold. The check is deterministic and runs no model.

### What a page cites

There are four kinds of citation. Each one is a string, and each names its
member repo first, so the checker resolves it the same way from any
checkout:

| kind | form | holds when |
|---|---|---|
| `path` | `nthlayer-generate/src/nthlayer_generate/orchestrator.py` | the file or directory exists |
| `symbol` | `nthlayer-common/src/nthlayer_common/manifest/parser/loader.py::load_manifest` | the Python file defines it at module level (a `def`, a `class`, or an assignment), or `Class.method` inside a class. Read with `ast`, never run. |
| `env` | `nthlayer-workers:RESPOND_APPROVED_ACTIONS`, or `nthlayer-workers:MEASURE_AUTONOMY_*` | the name appears as a string literal in a `.py` file under that member's `src/`; a trailing `*` matches a literal starting with the prefix, f-string parts included (names built as `f"MEASURE_AUTONOMY_{x}"`) |
| `field` | `spec.dependencies[].service` | the dotted path resolves in `opensrm/spec/v2/schema.json` from `ServiceManifest`, following `$ref`, `allOf`/`anyOf`/`oneOf`, `if`'s `then`/`else` branches and array `items`; a property a branch forbids (`false`) does not count. v2 only; v1 is deprecated. |
| `command` | `nthlayer-generate:nthlayer apply --output-dir` | the member's `pyproject.toml` declares the console script; its module (under `src/`) is an argparse CLI in which the subcommand is an `add_parser` literal and each flag an `add_argument` option string of that subcommand's parser, or of the root parser when no subcommand is cited (`-h`/`--help` always hold). Read with `ast`, nothing installed or run; one subcommand at most, flags without values (opensrm-ross). |

### Where citations live: front matter, plus a manifest for the rest

- **Markdown pages under `docs-site/`** use YAML front matter, under one
  key: `sources: {path: [...], symbol: [...], env: [...], field: [...]}`.
  MkDocs reads front matter as page metadata and renders none of it, so
  readers see nothing.
- **Files that cannot carry front matter** are listed in a manifest,
  `docs/docs-sources.yaml`, with the same shape keyed by the file's
  repo-relative path. That covers the archify JSON sources under
  `docs/architecture-sources/` (their schema is archify's) and READMEs
  (GitHub renders front matter as a table).

Rejected: **inline markers** (`<!-- cites: ... -->` beside each claim). They
are finer-grained, but they spread through the prose, and a page edit can
drop one silently. Rejected: **parsing the existing free-text `Source:`
lines** in the diagrams. They are prose ("orchestrator.py
detect_resource_types"), so a parser has to guess, and a guess either goes
quiet or cries wolf. The manifest entries for the diagrams are written from
those lines once, by hand.

### Config makes it generic

`docs-drift.yaml` at the repo root names the doc roots (globs), the
manifest, the members a citation may name, and the schema file for `field`.
The checker has no NthLayer names in its code. Cúramóir adopts it with its
own config (cm-exes).

### Runs

1. **`check`: every declaration against the checkouts under `--root`.**
   Exit 0 means all hold. Exit 2 means some are stale, with one line per
   finding: the page, the citation, and why. Exit 1 means it could not run
   (bad config, unreadable manifest, a named member missing). Exit 1 is
   never a pass.
2. **`affected --changed <path>... [--root <dir>]`** lists the pages that
   cite any of the given paths, or a symbol in them, or a command read from
   one of them (the member's `pyproject.toml`, and with `--root` the console
   script's module). This is the input for the R5 round-0 advisory below.
   It always exits 0 when it ran.
3. **Nightly CI job (`docs-drift.yml`).** Every member is checked out at
   `main` side by side, as the seam tests do, and `check` runs. A stale
   citation turns the job red, and the job summary lists the findings. It
   runs on PRs too, so a page edit that cites something absent fails before
   merge.

### The open questions, decided

- **Citation syntax:** front matter, plus the manifest, as above.
- **What the nightly job does with drift:** it goes red with a job summary.
  It does not file beads or open issues. The beads DB is local Dolt, which
  CI cannot reach. A red nightly is what the seam tests already do, and the
  lane that sees it files the bead. This is the easiest option to reverse:
  adding an issue step later is one job step.
- **Round 0 and an advisory finding:** the gate logs it as its own audit
  event, `docs_drift_advisory {pages: [...]}`, never as a round-0 finding.
  Round 0's `PREFLIGHT_FAILED` rule and the record shape `r5_record.py`
  validates (and cúramóir mirrors) stay as they are. Wiring that event
  into `/r5-supervise` is a skill edit outside the repo, and it waits until
  this script is on `main`. It is follow-up bead work, not part of this
  batch. (Done under opensrm-5ju4: round 0 runs `affected` over the gate's
  changed paths and logs the event; `r5_record.py` derives the same rounds
  and verdict with or without it.)

## What ships with gaps

- **`command` reads one module.** Added under opensrm-ross as a static read
  rather than installing each member and running `--help`, which would cost
  network and time in CI. The CLI is read in the one function (or module
  body) that calls `ArgumentParser`, with parsers told apart by name (an
  argument group's flags count as its parser's). A CLI built across modules
  or functions, one with more than one `ArgumentParser` (a `parents=[...]`
  helper), or one that binds a parser or group name twice, by any binding
  (`p = sub.add_parser(...)` per subcommand, a walrus, a `for`, `with`,
  `except ... as`, `import ... as` or `match` capture), reads as stale with
  that reason; cite the handler's `symbol` for it instead. `-h`/`--help`
  hold only on a parser that keeps them: no `add_help`, or a literal
  `add_help=True`, and a `prefix_chars` with `-`; a computed value,
  `**kwargs` or a positional past `prog` reads as no help (opensrm-ejor).
  `affected` matches a command citation to its member's `pyproject.toml`,
  and with `--root` to the console script's module too; a CLI change in
  another module of the member is not matched.
- **Only pages that cite something are checked.** The checker reports how
  many pages under the roots cite nothing, as a count (`--list-uncited`
  names them, opensrm-5ju4), and does not fail on it. The wwfc.1 audit
  and the rewrites in wwfc.2/.4 add citations as they go. This batch
  seeds the five architecture diagrams, the CI/CD page and the
  environment variable reference (`reference/env-vars.md`).

## When this unwinds

If citations prove too coarse (a page cites a file, but the claim is about
one function that changed), add finer kinds rather than moving to inline
markers. If the beads DB becomes reachable from CI, the nightly job can
file beads instead of going red.

## Cross-references

- `scripts/docs_drift.py`, `test/test_docs_drift.py`, `docs-drift.yaml`,
  `docs/docs-sources.yaml`, `.github/workflows/docs-drift.yml`.
- `docs/superpowers/specs/2026-12-20-docs-site-audit.md` (wwfc.1).
- Seam-test workflow layout: `.github/workflows/slo-kind-seam.yml`.
