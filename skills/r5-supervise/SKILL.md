---
name: r5-supervise
description: >-
  Supervises a sequential 3-pass Rule-of-Five review (Correctness / Edge Cases /
  Fixture Provenance), after advisory Clarity and Excellence reads, on a target
  bead. Wraps the existing
  rule-of-five-review skill: each blocking pass dispatches a fresh reviewer
  subagent, applies the resulting fixes, runs pytest + ruff + mypy in affected
  repos, commits with a structured message, then re-dispatches until zero
  findings. Closes the bead once the advisory reads are settled and all three
  blocking passes are clean. Activate when the user
  invokes /r5-supervise <bead-id> or asks to "supervise the R5 review."
---

# /r5-supervise — sequential R5 review supervisor

Automates the manual sequential R5 discipline. Runs in main thread (this
session); dispatches reviewer subagents one at a time per pass.

## Pass roster (revised 2026-11-12; order revised 2026-12-30)

First **clarity** and **excellence**, advisory: one dispatch each on the tree
round 0 passed, then one fold-in of their notes, no fix-loop.
Then blocking, in order: **correctness → edge-cases → provenance**.

The advisory reads ran last until 2026-12-30 [opensrm-v72rq]. No blocking lens
could then read a fix for their notes, so a note whose fix changed behaviour
became a bead and a gate of its own. Run first, their fold-in is reviewed by
all three blocking lenses. The cost: they do not see the blocking passes' fixes.

Clarity moved to the advisory roster on 2026-11-12 [opensrm-6kqs.11, R5 Gate
v2 spec v1.9 Phase A bead 9, R5-R12]: over corpus-v1's 91 records it was 256
of 1,107 sequential model steps, with a fix round in 69 of them, and it raised
no CRITICAL in 478 findings over the whole record.

The fourth blocking slot used to be excellence. Across the 20 beads recorded in
`.claude/r5-state-*.json` (274 findings) all 9 CRITICALs came from correctness (5)
and edge-cases (4); excellence produced 0 CRITICAL and 1 IMPORTANT in 18 runs
against 21 MINORs. Meanwhile `opensrm-oh27`'s never-firing predicate and
`test_manifest_v2_archetypes.py`'s silent skip cleared every lens, because no lens
asked whether the tests exercised reality. Provenance takes the slot; excellence
keeps its voice but loses its veto.

## Inputs

```
/r5-supervise <bead-id> [--dry-run] [--base <sha>] [--head <sha>] [--folder]
/r5-supervise --batch <batch-bead-id> [--dry-run] [--folder]
```

- `<bead-id>` — required. Format `opensrm-X.Y[.Z]`. Bead must be open or in_progress.
- `--batch <batch-bead-id>` — a **grouped gate** [opensrm-thm6]: one gate over a
  batch of related beads in ONE repo, the batch bead being an epic whose
  children are the members. Every step below applies, with the deltas in
  "Grouped gate (`--batch`)" near the end; `<bead-id>` below means the batch
  bead throughout. Decision: `nthlayer/docs/superpowers/decisions/grouped-gate.md`.
- `--folder` — run the gate in a **gate folder** [opensrm-d7ky]: the gated
  branch and every input it reads, pinned, under `<ECOSYSTEM_ROOT>/.gates/<bead-id>/`,
  so nothing another session pulls can change what the gate tests. Every step
  applies, with the deltas in "Gate folder (`--folder`)" near the end. **The
  default since per-gate locks (opensrm-d7ky.6)**: two gates in one repo run at
  once, so a gate must not share a checkout with another; run every gate with
  it. Not with `--dry-run`, whose frozen `/tmp` worktrees are already its own.
- `--dry-run` — optional. No commits, no bead state transitions, no
  state-file writes outside `audit_trail`. The supervisor still dispatches
  reviewers and produces a trail; useful for testing the supervisor against
  closed beads. Dry-run additionally materialises each affected repo's HEAD
  range into a temporary worktree at `/tmp/r5-dryrun-<bead-id>-<repo>` so
  reviewers read the **frozen historical state**, not the live HEAD (which
  for a closed bead already contains the fixes). Worktrees are removed on
  supervisor completion (success, failure, or abort).
- `--base <sha>`, `--head <sha>` — optional. Override automatic diff range
  detection (default: walk back from HEAD for commits whose message contains
  the bead-id). The range is always passed explicitly into every reviewer
  brief — see Step 3 — so the reviewer scopes its read to the diff, not
  to whatever is at HEAD.

## Pre-flight checks

Before dispatching pass 1, verify all of these. Abort with a clear message
if any fail:

0. **acquire the shared supervisor lock, naming the repo.** A gate covers
   ONE member repo. `<REPO>` is that repo's name; if you were not told it,
   do pre-flight 1 and 2 first (they change nothing) and come back. Get the
   name the lock uses from the checkout or sibling worktree you are gating:

   ```bash
   bash <ECOSYSTEM_ROOT>/.claude/hooks/r5-lock.sh key <path to the gated checkout or worktree>
   bash <ECOSYSTEM_ROOT>/.claude/hooks/r5-lock.sh acquire r5-supervise <bead-id> --repo <REPO>
   ```

   **Every later lock call in this skill carries `--repo <REPO> --target <bead-id>`.**
   `--repo` makes the call right from any cwd (you will cd into `opensrm/`
   for `bd` and into member repos for tests; without it the helper takes the
   repo from cwd and can address another repo's lock) [opensrm-otq5].
   `--target` keeps the lock yours if `$CLAUDE_CODE_SESSION_ID` changes
   under a long run [opensrm-gamw].

   The lock is **per gate** since opensrm-d7ky.6 (decision
   `nthlayer/docs/superpowers/decisions/per-gate-locks.md`) —
   `.claude/r5-supervisor-<repo>--<bead-id>.lock`, the repo keyed by `git
   rev-parse --git-common-dir` so a sibling worktree names its parent repo.
   Two gates in one repo run concurrently, each in its own gate folder. A
   session runs ONE gate: acquire refuses a session that holds another
   gate's lock (exit 2), which also stops nesting with epic-executor. It was
   per member repo from the opensrm-3470 retrospective to opensrm-d7ky.6, and
   one lock for all eight members before that; a queued gate is what tempts
   a merge-before-gating. While a legacy per-repo lock
   (`r5-supervisor-<repo>.lock`) is live, acquire refuses (exit 2): wait.

   The helper reads `$CLAUDE_CODE_SESSION_ID` from the env. Exit 0 =
   acquired. Exit 1 = it could not tell which repo (pass `--repo`). Exit 2 =
   held by another supervisor (cross-session, a second gate in this
   session, or a nesting attempt) — abort the supervisor run with the helper's stderr
   message; do NOT re-run acquire in a loop, do NOT delete the lockfile
   without confirming with the user. To wait for it instead, run
   `bash <ECOSYSTEM_ROOT>/.claude/hooks/r5-lock.sh wait --repo <REPO> --target <bead-id> --timeout 7200`
   as ONE background command (it blocks in the shell, costing no model
   turns): exit 0 = the lock is gone, 4 = its lease went stale, 5 = the
   timeout passed. Then acquire again; it is the only arbiter [opensrm-qk8w]. The lock keeps r5-supervise and epic-executor mutually
   exclusive across the whole repo.

1. **bead exists and is reviewable.** Run `bd show <bead-id>` (from
   `opensrm/`). Confirm `status` is `open` or `in_progress`. Read
   `description` for context. **A P3 or P4 bead is not gated alone**
   [opensrm-v72rq]: without `--batch`, abort and point to `/lane` section 2,
   unless the user asked for this bead by name (typing `/r5-supervise <bead-id>`
   counts; a lane or another skill invoking it does not), it is urgent, or it
   blocks other work. Say which in the final summary. Not under `--dry-run`, and not when
   resuming a gate already in flight.
2. **diff range identified.** If `--base`/`--head` not provided:
   - For each member repo (every directory in the root CLAUDE.md "Active
     members" table, `nthlayer/` and `opensrm/` included), and for the
     sibling worktree you are gating, collect the commits that name the
     bead id as a whole word (a plain `--grep "$BEAD_ID"` is a substring
     match, so `opensrm-in3m` would also match a commit that names only
     `opensrm-in3m.2` [opensrm-r6vd gate]). The id ends at anything but a
     letter, a digit or `.<digit>`, so "Close opensrm-r6vd." matches and
     "opensrm-r6vd.2" does not:

     ```bash
     re="$(printf '%s' "$BEAD_ID" | sed 's/\./\\./g')([^.0-9a-z]|\.([^0-9]|\$)|\$)"
     git -C <repo> log --oneline -E --grep "$re" -n 20
     ```
   - BASE = parent of the earliest matching commit.
   - HEAD = newest matching commit.
   - If no matches in any repo: abort, say "no commits reference <bead-id>;
     pass --base/--head explicitly or commit first."
   - **If matches are in more than one repo: abort.** A gate covers ONE
     member repo, the one whose lock pre-flight 0 took: the lock, the state
     file and the verdict are all that repo's, so a second repo's commits
     would be reviewed and fixed with nothing excluding a gate there
     [opensrm-r6vd gate]. Say which repos matched, and gate each on its own,
     the shared library first (CLAUDE.md "Cross-repo beads"). A worktree and
     its parent repo are one repo here (`r5-lock.sh key <dir>` names both
     the same).
3. **state file writable.** The state file lives at the ECOSYSTEM ROOT and
   is **per gate, as the lock is** [opensrm-r6vd, opensrm-d7ky.6]:
   `<ECOSYSTEM_ROOT>/.claude/r5-active-<REPO>--<bead-id>.json`. It is
   `<STATE_FILE>` below; the helper prints it:

   ```bash
   bash <ECOSYSTEM_ROOT>/.claude/hooks/r5-lock.sh state-path --repo <REPO> --target <bead-id>
   ```

   **Never** the `.claude/` of whatever directory you happen to be in. A supervisor running from a
   sibling worktree that writes to its own `.claude/` loses the audit trail
   when the worktree is reaped, and the file is untracked so nothing warns
   you. That nearly destroyed opensrm-oh27's record of a four-pass gate.
   Ensure `<STATE_FILE>` is writable (mkdir -p `.claude` if needed). If it
   already exists with `status: in_progress`, this bead's gate is in flight
   already: resume it with /r5-resume, or ask the owner to delete
   <STATE_FILE>. Another gate, in this repo or another, has its own
   `r5-active-<repo>--<bead>.json` and is not a reason to abort.
4. **clean working tree per affected repo.** `git status --short` in each
   affected repo must be empty. Abort otherwise — uncommitted prior-phase
   work would contaminate the review (Git Hygiene rule).
5. **siblings current and ranges honest.** Run, from any cwd inside the
   ecosystem (the shim cd's to the workspace root itself), for the checkout
   you are gating and the shared library it imports:

   ```bash
   bash <ECOSYSTEM_ROOT>/.claude/bin/eco-doctor.sh --fetch <gated checkout or worktree dir> nthlayer-common
   ```

   Scoped, not workspace-wide: with gates running in several repos at once,
   a range finding in a repo this gate neither changes nor imports (another
   lane mid-release, say) would otherwise abort it. (Gating `nthlayer-common`
   itself: name it once.)

   **Classify the output by prefix; do NOT branch on the exit code.** The
   tool exits 1 for any finding, and the two classes have opposite
   consequences for a review:

   | class | prefixes | action |
   |---|---|---|
   | **range** | `STALE` `LOCK<FLOOR` `SIBLING<FLOOR` `SIBLING>CEILING` `NO-CEILING` `DUPLICATE-NAME` `DUPLICATE-SCRIPT` `SIBLING-MISSING` `PARSE-ERROR` `SKILL-MISSING` `SKILL-DRIFT` | **ABORT** |
   | **currency** | `BEHIND` `FETCH-FAILED` `NO-UPSTREAM` | log and CONTINUE |

   Range findings abort because the gate would otherwise test the wrong
   thing. That is not hypothetical: opensrm-p3bm ran four full passes with
   the nthlayer-common sibling two commits behind, so every test in the gate
   exercised a version older than the floor the package declared. Nothing
   failed, because a path source resolves regardless of the declared range.
   It surfaced by luck, in the last pass, from a reviewer noticing a
   `uv.lock` line in the diff.

   Currency findings must NOT abort. Verified while writing this: a plain
   `--fetch` today reports `BEHIND` for nthlayer-generate and
   nthlayer-override-adapter — two repos unrelated to whatever bead you are
   gating, behind only because their release commits landed upstream and the
   local checkouts have not pulled. Aborting on exit code would refuse every
   gate in the workspace until someone pulled two unrelated repos. A
   `FETCH-FAILED` is a network blip and must likewise not block a review;
   eco-doctor reports it explicitly rather than letting a failed fetch read
   as "up to date".

   On a range finding: abort, print eco-doctor's output verbatim, and
   **release the lock** (the release-on-exit invariant below). Say which
   repo and which finding, and that `uv sync` cannot show it — only
   `uv pip install --no-sources` evaluates a published range.

   **In `--dry-run` mode every finding is advisory.** A dry run replays a
   closed bead against frozen history, where the sibling has legitimately
   moved on since; aborting there would make replay impossible for exactly
   the beads most worth replaying.

   Append `{ts, event: "preflight_drift_checked", blocking: <int>,
   advisory: <int>}` to `audit_trail`, and on abort
   `{ts, event: "preflight_drift_found", findings: [...]}`.

   The tool itself is `nthlayer/scripts/eco_doctor.py`, versioned and tested
   in the front door (`nthlayer/test/test_eco_doctor.sh`, run by its CI);
   `.claude/bin/eco-doctor.sh` is a shim [opensrm-8hn3, opensrm-px23]. If the
   shim reports it cannot find the real tool, the front-door checkout is
   missing — that is a workspace problem, not a reason to skip the check.

6. **toolchain present.** Verify `pytest`, `ruff`, `mypy` exist in each
   affected repo's venv. If any missing, log a `tests` key with that tool
   absent rather than aborting (some repos legitimately don't have mypy).
7. **dry-run worktrees (dry-run mode only).** For each affected repo,
   `git -C <repo> worktree add --detach /tmp/r5-dryrun-<bead-id>-<repo> <head-sha>`.
   Record the worktree path in the state file (see schema below). If any
   worktree creation fails (e.g. path already exists from a stale prior
   run), `git worktree remove --force` the leftover path and retry; abort
   on second failure. Reviewer briefs in dry-run mode point at the
   worktree path, not the repo path — this is what makes the frozen-history
   replay accurate.

## State file schema

Write `<STATE_FILE>` (pre-flight 3: `<ECOSYSTEM_ROOT>/.claude/r5-active-<REPO>--<bead-id>.json`)
**only through `r5-state.sh`, never with a bare redirect or `mv`** [opensrm-flni]:

```bash
S=<ECOSYSTEM_ROOT>/.claude/bin/r5-state.sh
# create it, once, after the lock is acquired:
printf '%s' "$INITIAL_JSON" | $S init --repo <REPO> --target <bead-id>
# every later change, an append or a field update:
jq '<filter>' "$($S path --repo <REPO> --target <bead-id>)" | $S write --repo <REPO> --target <bead-id>
```

Both refuse (exit 2, reason on stderr) unless the repo's lock is held for
`<bead-id>` and the state names it; `init` never overwrites; `write` refuses a
file on disk that names another bead and a trail that does not extend the one
on disk, or a missing file (archived). A refusal means another gate owns the
file or the lock, or this gate is already archived: stop, write nothing else,
and surface it. Exit 1 means the new state was unreadable (the jq filter
failed): fix the filter; never fall back to `init`, which would recreate a
state the archive removed. On 2026-12-17 a gate created this file over
another bead's gate in flight, and the first gate's jq appends then landed in
the second gate's file, unnoticed until `r5-record.sh build` refused the
record.

The schema:

```json
{
  "supervisor": "r5-supervise",
  "version": 2,
  "target_bead": "opensrm-X.Y",
  "started_at": "<ISO-8601 UTC>",
  "passes": ["correctness", "edge-cases", "provenance"],
  "advisory_passes": ["clarity", "excellence"],
  "current_pass": null,
  "completed_passes": [],
  "advisory_results": [],
  "audit_trail": [],
  "status": "in_progress",
  "dry_run": false,
  "verification_floor": "script",
  "diff_range": {
    "<repo-name>": {"base": "<sha>", "head": "<sha>", "worktree": "<path or null>"}
  }
}
```

`status` values: `in_progress` | `awaiting_user_confirmation` | `completed`
| `failed` | `aborted`. Audit trail entries: `{ts, event, ...}` where
`event` is one of `pass_started | reviewer_dispatched | findings_received |
fixes_applied | tests_passed | tests_failed | commit_made | pass_completed
| reviewer_unavailable | supervisor_blocked | supervisor_completed | worktree_removed |
worktree_remove_failed | advisory_pass_completed | provenance_checks_skipped
| round0_completed | verdict_recorded | input_repinned | round0_rerun`.

`version` is now `2` — the schema gained `advisory_passes`, `advisory_results`,
and the `provenance` pass-summary keys below. Version-1 state files (the 21
archived `r5-state-*-completed.json`) remain readable: treat a missing
`advisory_passes` as `[]` and a `completed_passes` entry named `excellence` as a
historical blocking pass. A record written before 2026-11-12 lists
`clarity` in `passes`: it ran as a blocking pass then, and is read as one.

Append-only: every event adds to `audit_trail`. `current_pass` and
`completed_passes` advance as passes run.

## Round 0 — deterministic pre-pass [opensrm-6kqs.5, R5-R1, R5-R33]

After the state file is written and BEFORE pass 1, with no model dispatched. Per
affected repo, in its checkout at HEAD (the dry-run worktree in dry-run mode):

1. **Tools.** Run the repo's lint, its type check (where configured) and its FULL
   suite, with the commands its `AGENTS.md` / `CLAUDE.md` give. Run each as an argv
   list (no shell string), and measure, per run: its `argv`, its integer `exit`
   (null only if it had none), `duration_s` from a monotonic clock, the last 4,000
   characters of its combined output as `output_tail`, and the full output's length
   in bytes as `output_bytes`, so truncation shows [opensrm-6kqs.20, spec §6].
   Measure with the tool, never by hand [opensrm-6kqs.21]: each run is
   ```bash
   <ECOSYSTEM_ROOT>/.claude/bin/r5-record.sh step <name> --cwd <checkout> -- <argv...>
   ```
   which prints exactly that step object (no shell, no stdin; exit null with the
   reason as its tail when the tool cannot start). Collect the printed objects,
   in order, as the event's `steps`. Its own exit is 0 whenever a step was
   recorded, the tool's failure included; 1 is a usage error. It has no timeout:
   bound a tool that may hang with your own.

   **Run the suite on every Python the repo's CI runs** (one step each, named
   `pytest-3.11`, `pytest-3.12`, ...), and give every `uv run` the repo's dev
   extra: `uv run --frozen --extra dev --python 3.11 pytest ...`. A `uv run
   --python <other>` without `--extra dev` rebuilds the checkout's venv without
   the dev tools, so pytest cannot start (exit null) and the provenance checks
   below exit 1 [opensrm-vdd9 gate, 2026-12-17]. Pass the same
   `--pytest "uv run --frozen --extra dev pytest"` to step 2, and if a step has
   already rebuilt the venv, run `uv sync --frozen --extra dev` and redo every
   step before logging round 0.
2. **Provenance mechanical checks.** Run
   ```bash
   python3 <front door>/scripts/r5_provenance_checks.py check --repo <path> --base <base> --head <head>
   ```
   (`<front door>` is `$NTHLAYER_FRONT_DOOR` when the gate's own bead changes the
   script, else `<ECOSYSTEM_ROOT>/nthlayer`). Exit 0: no hits. Exit 2: each hit is
   a blocking provenance finding (§6 shape, `verification_level: script`). Exit 1:
   a check could not run, which is NOT a pass.
3. **Record** ONE event for the whole gate (r5_record refuses a second), the
   shape `scripts/r5_record.py` derives the preflight round from [opensrm-6kqs.20,
   Rob's ruling 2026-11-30: the spec's v1.16 shape, which cúramóir validates]:
   `{ts, event: "round0_completed", head, started, steps: [{name, argv, exit,
   duration_s, output_tail, output_bytes}, ...], checks: {available}, findings:
   [<the checks' findings>], verdict: "ok" | "PREFLIGHT_FAILED"}`.
   - `steps`: one per tool run in step 1, in order, exactly those six keys, never
     empty. With several affected repos, name each `<repo>:<tool>`. The provenance
     script is NOT a step.
   - `checks.available`: false only when `r5_provenance_checks.py` exited 1 (a
     check could not run, which has no finding). Exit 0 or 2: true.
   - `findings`: the checks' hits (exit 2), pooled across repos.
   - `verdict`: `PREFLIGHT_FAILED` exactly when a step's exit is not 0, a check
     hit, or `available` is false (r5_record refuses a mismatch).
   The record's preflight round becomes `lenses.provenance {model: null, status:
   ok | UNAVAILABLE, findings}` plus `preflight: {steps}`. Events logged before
   6kqs.20 carry `results: {<tool>: {ok, command, output_tail}}` instead; they
   still build, with no `preflight` object. Log it before any dispatch, the
   advisory ones included: the preflight round must be round 1.
4. **Decide.**
   - Every tool green and no check hit: round 0 is clean; run the advisory
     stage, then pass 1.
   - A tool red, a check hit, or a check that could not run: the gate ENDS here
     (verdict `PREFLIGHT_FAILED`). Log `verdict_recorded` with state
     `PREFLIGHT_FAILED` (Final step 0a's shape, for the commit round 0 ran on), before the archive.
     Set `status: "failed"`, surface the output and
     the findings, archive the record (Final step 3a's one `archive` command;
     a failed round 0 builds on its own), and release the lock. No reviewer is dispatched:
     the author fixes and re-runs the gate. A hit is never waived in-flight.

Round 0 replaces nothing in pre-flight 5 (eco-doctor) or the provenance pass: the
reviewer still runs its kill check on the behaviour the checks cannot see.

**Docs drift advisory** [opensrm-5ju4; decision
`nthlayer/docs/superpowers/decisions/docs-drift-check.md`, "Runs"]. After a clean
round 0, list the docs pages that cite what this gate changed:

```bash
FD=<ECOSYSTEM_ROOT>/nthlayer
CHANGED=$(git -C <gated checkout> diff --name-only <base> <head> | sed "s|^|<REPO>/|")
uv run --no-project --with pyyaml python "$FD/scripts/docs_drift.py" affected \
  --config "$FD/docs-drift.yaml" --root <ECOSYSTEM_ROOT> --changed $CHANGED
```

`--root` lets a `command` citation match its console script's module, not only
its member's `pyproject.toml` [opensrm-ejor].

`<REPO>` is the member's name as `docs-drift.yaml` lists it (a sibling worktree
still uses its parent repo's name). Log ONE event, `{ts, event:
"docs_drift_advisory", pages: [<each printed page>]}`, empty list included; skip
it, logging nothing, when the script is absent from the front door's main
checkout or exits non-zero (say so in the final report). It is advisory only:
never a round-0 finding, never a blocking finding, never a reason to hold the
gate. `r5_record.py` and `r5_baseline.py` pass over the event. Name the pages in
the final report and the PR body, so the docs lane can re-read them.

## Transitions through `r5-gate.sh` [opensrm-d7ky.5]

From round 0's `round0_completed` on, **every state change below goes through
`.claude/bin/r5-gate.sh`, not a hand-written jq filter.** Each subcommand reads
the state, appends one event and writes it through `r5_state.write` (lock and
append-only checks unchanged), with counts from the parser and the trail. The
jq snippets in the steps below describe the event each one writes; run the
command instead. `init`, `preflight_drift_checked`, `batch_declared`,
`round0_completed` and `docs_drift_advisory` are still written with
`r5-state.sh` as before.

`G="<ECOSYSTEM_ROOT>/.claude/bin/r5-gate.sh"` and `A="--repo <REPO> --target <bead-id>"`:

| step | command |
|---|---|
| 1 set current_pass | `$G pass-start $A --pass <pass>` |
| 3 brief | `$G report-path $A --pass <pass>` prints the report file. Put it in the brief: "Write your full report, ending with the `R5-FINDINGS:` line, to `<path>`; reply with one line naming it." |
| 3 dispatched (right after the launch returns) | `$G dispatched $A --pass <pass> --brief <brief file>` |
| 4 parse | `$G findings $A --pass <pass> [--tokens N] [--mutations RUN SURVIVED]`. Exit 2 = UNAVAILABLE, already logged: re-dispatch once, to the new `report-path` (`-retry`). A stall with no report: `$G unavailable $A --pass <pass> --reason <why>` |
| 5 fixes | `$G fixes $A --pass <pass> --status FP=fixed\|fixed_in_passing\|could_not_fix\|disputed ... [--actor FP=human\|service] [--files ...]`. Every open CRITICAL and IMPORTANT needs a status; a later ruling in the same round may name its finding alone |
| 6 tests | `$G tests $A` and, after 7b, `$G tests $A --suite r5_provenance_checks --hits 0` |
| 7 commit (also an advisory fold-in) | `$G commit $A --checkout <gated checkout>` |
| a repin, between reviews ("Gate folder", "A repin") | `$G repinned $A`, round 0 again, `$G round0-rerun $A --checkout <gated checkout> --results <file>` |
| 9 pass complete | `$G pass-done $A --pass <pass>`; provenance adds `--provenance mutations_run=N mutations_survived=N silent_skips_found=N zero_collect_modules=N untraceable_fixtures=N` |
| advisory | `$G advisory $A --pass clarity\|excellence --verdict "<verdict word>" [--tokens N]`; it prints ESCALATE on NEEDS WORK, FAIL or a CRITICAL |
| final 0a verdict | `$G verdict $A --checkout <gated checkout>` (refuses a dirty tree; trial-builds, validates and checks the record first; pins the folder's inputs) |
| close | after `bd close`: `$G close $A --reason "<the bd close reason>"`, then archive and release as before |

Reports live in `<ECOSYSTEM_ROOT>/.claude/r5-reports/<bead-id>/`. A refusal
(exit 2) names its reason: fix the cause, never fall back to jq.

## Advisory stage — clarity, then excellence, before pass 1

After a clean round 0 and before any `pass-start` [opensrm-v72rq], dispatch
each entry of the state file's `advisory_passes`, in order, **once**, both on
the head round 0 passed: no commit between the two. Refresh the lock before
each, as with any dispatch. Each one follows every rule below; `<pass>` is the
entry.

- Template: `~/.claude/skills/rule-of-five-review/<pass>-reviewer.md`.
- Same brief shape as Step 3, with the line: `This pass is ADVISORY and runs
  before the blocking passes. Report findings; it is not looped on and will not
  block bead close.`
- **No fix-loop. No re-dispatch for its findings.**
- Save and parse the report as in Step 4 with the pass's lens (an advisory
  lens is never UNPROVEN). Exit 2: re-dispatch once; a second exit 2 logs
  `{ts, event: "reviewer_unavailable", pass: <pass>}` and proceeds, because an
  advisory pass never blocks.
- Append `{ts, event: "advisory_pass_completed", pass: <pass>, counts,
  findings, verdict: "<PASS|SHIP IT|...>"}` (counts and findings from the
  parser; the verdict word from the prose) and push a record into
  `advisory_results`.

**Then settle the notes of both, once**, by "A bug or note found on the way" in
`nthlayer/docs/r5-gate.md`: fix, drop with a "Not done" line in the PR body, or,
only where that rule says so, file. Confirm a claim before you edit for it.
Behaviour may change here, with a test for it: all three blocking lenses still
read the result.

The fold-in is one commit, `r5(advisory): <N> notes · <bead-id>`. A fix that
changes behaviour a release should carry gets its own commit beside it, `fix:
... (<bead-id>)`, because release-please lists no `r5` commit. Log each commit
as you make it (`$G commit`). After the last, run Step 6's tests and Step 7b's
checks and log both (`$G tests`, and `$G tests --suite r5_provenance_checks
--hits 0`). A red suite is handled as in Step 6. Before pass 1, `git rev-parse
HEAD` in the gated checkout must be the last `commit_made`'s sha: one not logged
is refused only at the verdict. No notes worth fixing: no commit, go to pass 1.

**The tool's ESCALATE** (NEEDS WORK from excellence, FAIL from clarity, or a
CRITICAL from either) must be settled before pass 1. Fix it in the fold-in, and
the blocking lenses check the fix. If you dispute it or cannot fix it there, set
`status: "awaiting_user_confirmation"`, append `{ts, event:
"design_question_raised", pass: <pass>, finding: ...}`, surface the finding, and
ask, keeping the lock. Once the user has ruled, act on it, append `{ts, event:
"design_question_answered", pass: <pass>, ruling: ...}` and set `status` back to
`in_progress` (all through `r5-state.sh write`): `pass-start` refuses until then,
because the parallel-block hook guards only a gate in progress. A question ruled
on here does not stop the auto-close.

In dry-run mode there is no fold-in: report the notes and go to pass 1.

If an advisory reviewer stalls or its dispatch fails, log it (`$G unavailable`)
and send it once more, as for an exit 2. If that fails too, log it, go on to the
next advisory read, and settle the notes you did get. An advisory pass must never be
able to block a clean gate.

## Pass loop

Starts once the advisory stage is settled. Its reviewers read the diff to the
gate's current head, the advisory fold-in included.

For each `pass_name` in `["correctness", "edge-cases", "provenance"]`:

### Step 1 — set current_pass

Update state file: `current_pass = pass_name`. Append
`{ts, event: "pass_started", pass: pass_name}` to audit_trail. **Write the
state file BEFORE dispatching the reviewer** — the parallel-block hook
reads `current_pass` to detect in-flight reviews.

### Step 2 — read reviewer template

Read `~/.claude/skills/rule-of-five-review/<pass-name>-reviewer.md`. The
template is a self-contained brief; treat its body as the reviewer's
focus instructions.

### Step 3 — dispatch reviewer subagent

**Before dispatching, refresh the supervisor lock** (cheap; per-dispatch
cadence keeps the lease fresh and tracks live activity):

```bash
bash <ECOSYSTEM_ROOT>/.claude/hooks/r5-lock.sh refresh r5-supervise --repo <REPO> --target <bead-id>
```

If refresh exits 1, read its message before doing anything. "You hold the
lock for X, not Y" means a wrong `--repo`: fix it and refresh again. Only
"held by <another supervisor or another target>" means the lock was lost
(another session reclaimed a stale lease) — then abort the supervisor run;
do not continue with stale state.

Use `Task` (Agent in v2.1.63+) with `subagent_type:
"pr-review-toolkit:code-reviewer"`. Brief shape:

```
PASS <N> ({pass_name uppercase}) sequential R5 review on bead {bead_id}.

Template body (read from ~/.claude/skills/rule-of-five-review/<pass>-reviewer.md):
<inline the template>

Your review scope is THE DIFF, not the whole file at HEAD.
For each affected repo below, run:
  git -C <path> diff <base>..<head>
to see exactly what was changed. Do not raise findings on code outside
that diff. For the pre-change view of any file, use
`git -C <path> show <base>:<file>`; for the post-change view,
read the file directly at <path>.

Affected repos:
{repo}: base={base}, head={head}, path={path}
(repeat per affected repo — `path` is the worktree path in dry-run mode,
the repo checkout otherwise)

Bead description:
{bd show output}

Focus: {pass_name dimension only — do not comment on other dimensions}.

{prior_findings_block — re-dispatch only, see Step 8}

Report format: the template's Output Format (headings, verdict word), then its
last line, `R5-FINDINGS: [...]`, exactly as the template's "Machine-readable
findings" section specifies. Keep the prose under 350 words; the last line
does not count. "No <pass-name> issues found" with `R5-FINDINGS: []` is a
valid result.
```

Right AFTER the Agent launch returns (launch the reviewer in the background,
so the launch returns before the review ends), append `{ts, event:
"reviewer_dispatched", pass: pass_name, brief_chars: <int>}`. Never before
the launch: `r5-parallel-block.sh` refuses any subagent dispatch while
`reviewer_dispatched` is the latest audit event, so logging it first makes the
hook refuse the very dispatch it records (opensrm-6kqs.14). Two cases differ:

- **Refused launch** (the Agent call itself was refused, so no reviewer ran and
  no `reviewer_dispatched` was logged for it): log `{ts, event:
  "reviewer_dispatch_blocked", pass, iteration, reason}` (never
  `supervisor_blocked`, which means the run is paused for the user) before
  re-dispatching.
- **Stalled reviewer** (it was launched and its `reviewer_dispatched` logged,
  but it returned nothing): BEFORE re-sending, log `{ts, event:
  "reviewer_unavailable", pass, iteration, reason: "stall"}`. That closes the
  round as UNAVAILABLE and clears the hook's window, so the re-send is not
  refused. A `reviewer_dispatch_blocked` never stands for a stall: a logged
  dispatch ran.

#### Provenance pass — extra brief clauses

The provenance reviewer is the only pass that **writes to the working tree**: it
mutates code, runs targeted tests, and restores. Append to its brief:

```
You may modify files in order to run the kill check (A1), on the strict
condition that you restore every one of them. Work only in: {repo paths}.
Test invocation per repo: cd {repo} && uv run pytest -q [selection]
Never commit. Never leave a file modified. End by running
`git -C {repo} status --short` in every repo and reporting the output verbatim.
```

Two supervisor obligations around this pass:

1. **Dry-run mode:** point the reviewer at the dry-run worktree paths, as with
   every other pass. Mutating a detached worktree is safe and is exactly what the
   frozen-history replay is for.
2. **Post-pass tree check (mandatory).** After the provenance reviewer returns —
   before Step 5 — run `git -C <repo> status --short` yourself in every affected
   repo. If any repo is dirty, the reviewer failed to restore. **Do not apply
   fixes on top of an unrestored mutation.** Run `git -C <repo> checkout -- .`,
   append `{ts, event: "findings_received", pass: "provenance",
   reviewer_left_tree_dirty: true}`, and re-dispatch. Two consecutive dirty
   returns: abort the pass and surface to the user. A mutation left in place
   would be committed in Step 7 as if it were a fix.

If the reviewer reports it could not run the mechanical checks (no venv, no
runnable selection), append `{ts, event: "provenance_checks_skipped", reason:
...}` and treat the pass as **NOT clean** regardless of its verdict — surface to
the user. An unrunnable kill check is the exact failure mode this pass exists to
catch; auto-passing it would reproduce the oh27 escape at the supervisor level.

### Step 4 — parse findings [opensrm-6kqs.3]

The findings come from the parser, never from reading the prose: the counts
are what `r5_findings.py` prints, not what the supervisor or the reviewer
typed. Spec: `nthlayer/docs/superpowers/specs/2026-11-03-r5-gate-v2-nthlayer-spec.md`
section 6, and the parser is `nthlayer/scripts/r5_findings.py`.

1. Write the reviewer's report, verbatim, to
   `<ECOSYSTEM_ROOT>/.claude/r5-reports/<bead-id>/<pass>-<iteration>.md`
   (`<iteration>` counts reviews of this pass from 1; a retry gets a `-retry`
   suffix). For the provenance pass, the post-pass tree check (Step 3) comes
   first.
2. Parse it, passing this pass's open set from the previous iteration as
   `--prior` (omit `--prior` on iteration 1; the file is the previous
   result's `open_set`, saved as `<pass>-<iteration>.open.json`):

   ```bash
   <ECOSYSTEM_ROOT>/.claude/bin/r5-findings.sh parse <lens> <report> \
       --floor <verification_floor> [--prior <pass>-<prev>.open.json] \
       > <pass>-<iteration>.json
   ```

   `<lens>` is the schema name (`edge_cases`, not `edge-cases`).
   `verification_floor` comes from the state file (default `script`).
   When the gate's own bead changes the parser, set `NTHLAYER_FRONT_DOOR` to
   the worktree that holds the change.
3. **Exit 2 means the reviewer is UNAVAILABLE** (R5-R9): its last non-empty
   line is not the contract, the JSON is malformed, or it closed every prior
   finding with empty evidence. Append `{ts, event: "reviewer_unavailable",
   pass, iteration, reason: <the parser's stderr>}` and re-dispatch the same
   brief ONCE, adding: `Your previous report was rejected: <reason>. End with
   the R5-FINDINGS: line.` A second exit 2 makes the pass **NOT clean**: set
   `status: "awaiting_user_confirmation"` and surface it. Never fall back to
   reading the prose; that is the failure this step exists to remove.
   **Exit 1** is the supervisor's own mistake (wrong lens name, unreadable
   prior). Fix the call; it is not the reviewer's failure.
4. On exit 0, save `open_set` as `<pass>-<iteration>.open.json` and append
   `{ts, event: "findings_received", pass, iteration, counts, findings,
   open_set, unproven, closures, closure_rejected, unaccounted,
   downgrades_refused, prose_unfiled}`, copied from the parser's output.
   `counts` is over the open set, so a finding carried forward unaccounted
   still counts. `prose_unfiled` (`{heading, text}` for each item the prose lists
   under a severity heading with no array entry, and each `Not filed` line
   with no reason) is telemetry: it never blocks, but report its count per
   lens in the final summary.
5. **Measurements for the round record** [opensrm-6kqs.4]. On every
   `findings_received`, `reviewer_unavailable` and `advisory_pass_completed`
   event, also write `tokens_total` from the Agent result's usage
   (`total_tokens`), and `model` / `tier` when the dispatch named them. Write
   nothing you did not measure: a missing field becomes `null` in the record,
   never `0` (Rob, D2). `duration_s` is derived from the dispatch and receipt
   timestamps, so do not type it.

If `critical + important == 0` (the parser's counts): pass is clean. Skip to Step 8 (commit a
no-op marker for audit trail symmetry) or — if no fixes were ever needed —
skip Step 5–7 entirely, go to Step 9.

A clean pass may still leave MINORs open. Settle them before Step 9 by "A bug or
note found on the way" in `nthlayer/docs/r5-gate.md`: fix what fits (Steps 5 to
7b, no re-dispatch), drop the rest with a "Not done" line in the PR body, or file
when that rule says so. After provenance's last review nothing is fixed, only
dropped or filed: no blocking review would read the fix.

### Step 5 — apply fixes

**Before dispatching any fix subagent, refresh the supervisor lock:**

```bash
bash <ECOSYSTEM_ROOT>/.claude/hooks/r5-lock.sh refresh r5-supervise --repo <REPO> --target <bead-id>
```

For each CRITICAL and IMPORTANT finding in the open set (skip MINOR unless
trivially addressable in passing), apply the recommended change. A bug you
notice outside the findings follows the same rule as a MINOR (Step 4, end). Its
fix is its own commit, made and logged (`$G commit`, then `$G tests`) before the
next review is dispatched.

**UNPROVEN first.** A blocking finding whose fingerprint is in `unproven` (its
`verification_level` is below the floor) still blocks, but verify it before
fixing it: reproduce it (read the cited lines, run the failing input), then
either fix it or dispute it. A disputed finding gets status `disputed` with
the reason; it is not fixed, and it stays in the open set for the
re-reviewer to close or re-raise. Never edit code for a claim you could not
confirm.

Record each finding's outcome as its `status` (the fixer sets it, never the
reviewer): `fixed`, `could_not_fix`, `disputed` or `fixed_in_passing`. Use Edit, not Write,
when editing existing files. Keep changes scoped to what the finding calls
out — do not refactor surrounding code.

If a finding is ambiguous or requires a design decision, **pause and ask
the user** (this is one of the few in-flight interruptions allowed; the
supervisor cannot guess design intent). Append `{ts, event:
"design_question_raised", finding: ..., status: "blocked"}` and write
state with `status: "awaiting_user_confirmation"` before asking. Set it back to
`in_progress` once the user has ruled, before the next launch: `pass-start` and
`dispatched` refuse a paused gate, and the parallel-block hook does not guard one.

After fixes: append `{ts, event: "fixes_applied", pass: pass_name,
files_changed: [...], statuses: {<fingerprint>: <status>}}`. For every
`disputed` status add who ruled, as `dispute_actors: {<fingerprint>: "human" |
"service"}`: `human` when the user ruled (a design question answered), `service`
when you disputed it yourself (opensrm-ra58; spec section 6 v1.21). A ruling that
arrives later in the same fix round is a second `fixes_applied` carrying the
status and its actor; the last one wins.

### Step 6 — run tests

For each affected repo, run:
- `cd <repo> && uv run pytest -q` — must pass.
- `cd <repo> && uv run ruff check src/ tests/` — must pass for files
  touched in fixes (existing repo-wide failures are not the supervisor's
  problem; flag if introduced).
- `cd <repo> && uv run mypy <changed-files>` — soft requirement; warn but
  don't block if mypy is not configured.

If any required suite fails: append `{ts, event: "tests_failed", suite:
..., output_tail: <last 20 lines>}`, set `status: "failed"`, write state,
and **stop with an error** for the user. Do not roll back the fixes — they
might be partial work the user wants to inspect.

If all pass: append `{ts, event: "tests_passed"}`.

### Step 7 — commit

Stage only files touched in this pass. Commit message:

```
r5(<pass_name>): <N> findings · <bead-id>

<short prose summary of fixes>

Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>
```

Skip in dry-run mode (still log a `commit_made` audit event with
`dry_run: true`). Append `{ts, event: "commit_made", sha: <sha>, repo: ...}`.

### Step 7b — re-run the round-0 checks on the commit [opensrm-6kqs.5]

After Step 7's commit and before Step 8, per affected repo:

```bash
python3 <front door>/scripts/r5_provenance_checks.py check --repo <path> --base <base> --head <new head> \
    --pytest "<the repo's own pytest prefix, e.g. uv run pytest>"
```

It runs here, not in Step 6, because the script refuses a dirty tree and the
fixes are only clean once committed. Exit 2 (a hit) or 1 (a check could not
run) is handled exactly like a red suite in Step 6: append `{ts, event:
"tests_failed", suite: "r5_provenance_checks", exit, hits}`, set `status:
"failed"` and stop. Exit 0: append `{ts, event: "tests_passed", suite:
"r5_provenance_checks", hits: 0}`. Either way it is not a new round. In dry-run
mode there is no commit; run it against the worktree's HEAD.

### Step 8 — re-dispatch reviewer (fix-loop)

**Refresh the supervisor lock before each re-dispatch** (same pattern as
Step 3):

```bash
bash <ECOSYSTEM_ROOT>/.claude/hooks/r5-lock.sh refresh r5-supervise --repo <REPO> --target <bead-id>
```

Re-run the **same** reviewer subagent (Step 3) with a brief noting the
fixes were applied, and fill `{prior_findings_block}` with the open set
(verify mode):

```
VERIFY MODE. These findings were open after your last review. Account for
each one, as the template's "Re-review (verify mode)" rules say: a closure
(`resolves` = its fingerprint, with the resolving lines as evidence), or the
record copied verbatim if it still holds. Silence keeps it open.
<one line per finding: fingerprint, severity, path:start-end, claim, fixer status>
```

Parse the re-review with `--prior` (Step 4). A finding the re-reviewer
re-raises keeps the higher severity (`downgrades_refused`); only a valid
closure takes a finding down; an unaccounted one stays open and blocks. Loop Steps 3–7 until findings == 0 or a hard limit of
**3 fix iterations** is hit (after 3 rounds, escalate: "pass <name> has
not converged after 3 fix iterations; pausing for review"). Append
each iteration as a new audit_trail entry.

### Step 9 — pass complete

Append `{ts, event: "pass_completed", pass: pass_name, fix_iterations:
<int>}`. Move pass_name into `completed_passes` with the pass-summary shape:

```json
{
  "name": "<pass>",
  "findings_count_initial": <int>,
  "findings_count_final": 0,
  "fix_iterations": <int>,
  "tests": {"pytest": "pass", "ruff": "pass", "mypy": "pass|skipped"},
  "commit_shas": ["<sha1>", "<sha2>"],
  "completed_at": "<ISO-8601 UTC>"
}
```

For the provenance pass, add a `provenance` sub-object recording the mechanical
results, so the corpus can be mined later for escape rates:

```json
"provenance": {
  "mutations_run": <int>,
  "mutations_survived": <int>,
  "silent_skips_found": <int>,
  "zero_collect_modules": <int>,
  "untraceable_fixtures": <int>,
  "checks_runnable": true
}
```

`mutations_survived > 0` at pass entry is the headline number worth tracking —
it is the count of shipped behaviours that had no test at all.

Set `current_pass = null` before continuing (this signals the parallel-
block hook that a new dispatch is allowed).

## Final step — auto-close

After all 3 blocking passes complete with `findings_count_final == 0` and the
advisory stage was settled:

0a. **Record the verdict** [opensrm-6kqs.6, R5-R49]. The gate's outcome is
   settled: no review, fix or commit may follow this event (r5_record refuses
   one, `round_after_verdict`). Advisory fixes went in before pass 1; a
   change after the verdict needs the bead gated again, because `bd close` and
   the `gh pr merge` hook both check the tree. In the gated repo (a gate over
   several repos records no verdict and cannot close by this step: stop and
   ask the user, CLAUDE.md gates each repo on its own):
   ```bash
   git -C <path> status --short          # must be empty: the tree is HEAD's
   git -C <path> rev-parse HEAD          # head_sha; the commit the gate ended on
   git -C <path> rev-parse 'HEAD^{tree}' # tree_sha
   ```
   Append `{ts, event: "verdict_recorded", state: "CLEAN", tree_sha, head_sha}`
   (full 40-hex SHAs).
0b. **Check the round record** [opensrm-6kqs.4, R5-R48]. `rounds[]` is derived
   from `audit_trail`, never written by hand:
   ```bash
   <ECOSYSTEM_ROOT>/.claude/bin/r5-record.sh build <STATE_FILE> > <ECOSYSTEM_ROOT>/.claude/r5-reports/<bead-id>/record.json \
     && <ECOSYSTEM_ROOT>/.claude/bin/r5-record.sh validate <ECOSYSTEM_ROOT>/.claude/r5-reports/<bead-id>/record.json
   ```
   **Any non-zero exit means do NOT close.** Exit 2 (a refusal reason, or
   shape errors) means the audit trail does not say what happened; exit 1
   means the tool did not run (the shim cannot find `r5_record.py`, as when
   the front-door checkout is behind the change that added it). Either way
   do NOT close. Set `status: "awaiting_user_confirmation"`
   and surface the reason. Never edit `rounds[]` to make it pass; fix the
   event that is wrong or missing, with the user. Set `NTHLAYER_FRONT_DOOR`
   when the gate's own bead changes `r5_record.py`.
0c. **Verdict check** [opensrm-6kqs.6]: the tree being closed is the tree the
   verdict holds for.
   ```bash
   <ECOSYSTEM_ROOT>/.claude/bin/r5-record.sh check <ECOSYSTEM_ROOT>/.claude/r5-reports/<bead-id>/record.json --repo <path>
   ```
   Exit 2 names the refusal (`tree_mismatch` with both trees, `not_clean`,
   `no_verdict`, `multi_repo`, `record_refused`); exit 1 means it could not
   run. Either way do NOT close: set `status: "awaiting_user_confirmation"` and
   surface it.
1. `bd close <bead-id>` from `opensrm/` with a reason summarising the
   supervisor run (per-pass findings counts, total commits, fix
   iterations, test status, provenance mutation counts, and a one-line
   note of what was fixed in passing and what was not done).
2. Append `{ts, event: "bead_closed", reason: <summary>}` to audit_trail.
3. Set `status: "completed"`.
3a. **Archive** the gate. Never overwrite an archive: a bead gated once per
   repo (CLAUDE.md's cross-repo rule) has one record per gate, and the first
   gate's record exists nowhere else.
   - Target name: `<ECOSYSTEM_ROOT>/.claude/r5-state-<bead>-completed.json`
     (`<bead>` without the `opensrm-` prefix, the existing name). If that
     file exists, use `r5-state-<bead>-<repo>-completed.json` (the gate's
     repo from `diff_range`, as zo0o-common and tnz3-core are named). If
     that exists too, the tool numbers it: `r5-state-<bead>-<repo>-2-completed.json`,
     then `-3`, and on (a re-gate in one repo, opensrm-m57x); a record with no
     single repo numbers the plain name. Only past 99 does it refuse.
   - Run ONE command, never the steps by hand [opensrm-edix: three archives
     written by hand had no `rounds[]`, and two carried pass summaries keyed
     `pass`, not `name`]:
     ```bash
     <ECOSYSTEM_ROOT>/.claude/bin/r5-record.sh archive <STATE_FILE> --root <ECOSYSTEM_ROOT>
     ```
     It builds the final state, refuses a state whose status is not
     `completed`/`failed` or a record with no rounds, validates, picks the
     name above, writes it without overwriting, and only then removes
     `<STATE_FILE>`; it prints the archive's path. Exit 2 (a named refusal,
     `archive_exists` included, past the 99 numbered names: ask the user for a name) or 1 changes
     nothing: keep `<STATE_FILE>` and surface it. A re-run after an
     interrupted archive finds its own record and only removes the state.
     Set `NTHLAYER_FRONT_DOOR` when the gate's own bead changes `r5_record.py`.
   - Pass summaries in `completed_passes` are keyed `name` (Step 9's shape):
     the build refuses one without it (`summary_without_name`).
4. **Release the supervisor lock:**
   ```bash
   bash <ECOSYSTEM_ROOT>/.claude/hooks/r5-lock.sh release r5-supervise --repo <REPO> --target <bead-id>
   ```
5. Print a one-line confirmation: "/r5-supervise <bead-id>: all 3 blocking
   passes clean, N advisory notes, bead closed (audit trail:
   the archive from step 3a)."

## Release-on-exit invariant (every non-success path)

The supervisor lock MUST be released on every exit path, not only on
clean completion. Each of the following exit transitions calls
`r5-lock.sh release r5-supervise --repo <REPO> --target <bead-id>` immediately before returning to the
user:

- `status: "failed"` (Step 6 test failure)
- `status: "aborted"` (user abort, pre-flight failure other than the
  lock-acquire failure itself — if acquire failed, there is no lock to
  release)
- `status: "awaiting_user_confirmation"` after a `design_question_raised`
  event — **do NOT release here**, because the supervisor run is paused
  pending the user; the lock represents the still-in-flight run. Release
  only happens when the user resumes and the supervisor reaches a
  terminal state, or when the user explicitly aborts.
- Dry-run cleanup path on every dry-run termination.

If the script crashes before reaching one of these handlers, the
lease-based reclaim in `r5-lock.sh` (15 min) covers it. But the explicit
release on known exit paths makes recovery instant for the common case.

The supervisor closes the bead on its own authority. If the user wants
to override (e.g. the bead's intent was not actually achieved despite
clean R5 passes), they re-open with `bd reopen <bead-id>`. The previous
"confirm close" gate was removed once the supervisor's discipline was
trusted in practice — see `feedback_supervisor_invariants.md`.

**Exception — design questions surfaced mid-run.** If a Step 5 fix
escalated a `design_question_raised` event during a pass, the
supervisor is not eligible for auto-close even if subsequent re-runs
report zero findings; at the final step set `status:
"awaiting_user_confirmation"` and surface the question to the user.

## Cleanup (dry-run mode)

On any supervisor exit path in dry-run mode — `status` transitioning to
`completed`, `failed`, or `aborted` — remove every worktree recorded in
`diff_range[*].worktree`:

```
git -C <repo> worktree remove --force <worktree-path>
```

Append `{ts, event: "worktree_removed", repo: ..., path: ...}` per repo.
If removal fails (e.g. the user has the worktree dir open), log a
`worktree_remove_failed` event with the path and continue — leftover
worktrees are recoverable manually via `git worktree prune` and
`rm -rf <path>`; failing to clean them is not worth aborting over.

Live (non-dry-run) runs skip this step — no worktrees were created.

## Resume after interruption

Acquire the lock first (pre-flight 0: the same supervisor and bead takes the
lock over, even from a new session), then read `<STATE_FILE>`. If it exists
with `status: in_progress` or `awaiting_user_confirmation` and the user invokes
`/r5-supervise` (with or without args), first put any question it was paused on to
the user and set the status back to `in_progress` once they have ruled (item 6 is
the exception). Then:
1. Read state. Confirm `target_bead` matches incoming arg (or assume
   incoming if arg omitted).
2. Resume from `current_pass` (if non-null, the previous run was
   interrupted mid-pass — restart that pass from Step 3).

   **If `current_pass == "provenance"`, check the tree first.** That pass leaves
   files mutated while it runs, so a crash mid-pass can leave a deliberate
   sabotage in the working tree with nobody left to restore it. Run
   `git -C <repo> status --short` in every affected repo before anything else. If
   dirty, show the user the diff and confirm before `git checkout -- .` — the
   mutation is indistinguishable from real uncommitted work by inspection alone,
   and only they know which it is.
3. If `current_pass == null` and no `pass_started` is in the trail, finish the
   advisory stage before any blocking pass:
   - run each read that has neither an `advisory_results` record nor two
     `reviewer_unavailable` events, unless a fold-in commit exists: both read the
     head round 0 passed, so a read missed by then is skipped;
   - a dirty tree is a fold-in cut short: finish it, or undo it with the user's
     agreement. A commit past the trail's head is one not logged: log it;
   - the fold-in is done only when a `tests_passed` for the suite and one for
     `r5_provenance_checks` follow its last `commit_made`. Otherwise go through
     the saved reports note by note against the commits made so far, finish what
     is missing, then run and log both. With no fold-in commit at all, settle the
     notes from the start: doing it twice costs little, skipping it loses them;
   - an ESCALATE (a NEEDS WORK or FAIL verdict in `advisory_results`, or a
     CRITICAL) that was neither fixed in the fold-in nor has a
     `design_question_answered` goes back to the user before pass 1.
4. If `current_pass == null`, a pass has started and `len(completed_passes) <
   len(passes)`, start the next pass. After the last one, check item 5 before the
   final step, whichever item you resumed from.
5. If `len(completed_passes) == len(passes)` and no event for an advisory pass
   comes before the first `pass_started`, the gate began in the order used until
   2026-12-30: run any advisory read still missing now, on the final tree. Fold in
   only what changes no behaviour, run and log its tests, then record the
   verdict. Drop or file the rest.
   In a gate that ran them first, a read with no result was UNAVAILABLE and is not
   run again: go to the final step.
6. If `len(completed_passes) == len(passes)` and `status == awaiting_user_confirmation`,
   re-prompt for close confirmation.

If a resumed state file has `version: 1` and `excellence` in `completed_passes`,
that run predates this roster. Do not retro-fit it: finish it on its original
four passes and note the version in the close reason. Likewise a state file
whose `passes` still lists `clarity` (started before 2026-11-12): run the pass
loop over that file's own `passes`, not the list above, finish it on that
roster, and note it in the close reason.

## Grouped gate (`--batch`) [opensrm-thm6.5]

One gate, one verdict and one PR for a batch of related beads in one repo
(grouped-gate.md items 1-10). The roster, round 0, the fix loop, the kill checks
and the record are exactly the single-bead gate's, run over the combined diff.
`<BATCH>` is the batch bead; it is the target everywhere the single-bead gate
names `<bead-id>`: the lock's `--target`, `target_bead`, `r5-reports/<BATCH>/`,
the archive name and the `· <BATCH>` suffix of r5 fix commits. These are the
only deltas:

- **Pre-flight 1 (members).** `bd children <BATCH> --json` from `opensrm/`. The
  members are the children whose status is `open` or `in_progress` (closed
  children are history, not members). Abort if there are none, or if the batch
  bead is not open or in_progress. Read each member's description: every
  reviewer brief lists the members with their descriptions (item 4). Under
  `--dry-run` (a replay of closed work) status is not checked: the members
  are the children, of any status, that a commit subject in the range names.
- **Pre-flight 2 (range).** Not the commit grep: the batch lives on one branch.
  `BASE = git -C <checkout> merge-base HEAD origin/main` (fetch first), `HEAD` =
  the branch tip. Every commit subject in `BASE..HEAD` must name a member or
  `<BATCH>` as a whole word (the pre-flight 2 regex, per id); a subject that
  names neither aborts the gate before round 0 with "stray commit: <sha>
  <subject>" (item 3). One repo only: the branch is in one checkout, and a member
  whose work spans repos is split into per-repo children first (item 2).
- **Pre-flight, size (item 6, soft cap).** `git -C <checkout> diff --numstat
  BASE..HEAD`. `changed_lines` = added + deleted over every path except
  lockfiles (`uv.lock`, `*.lock`) and golden files (any path with a `golden`
  or `goldens` directory component); those paths are `excluded_paths`. Print
  `members`, `changed_lines` and `excluded_paths`. Over 5 members or ~400 lines
  is a note in the output, never a refusal.
- **`batch_declared` (item 5).** In the state file written at pre-flight 3,
  append, BEFORE `round0_completed` and before any dispatch (r5_record refuses
  it later, or twice):
  `{ts, event: "batch_declared", members: [<member ids>], batch_size: {members:
  <int>, changed_lines: <int>, excluded_paths: [<paths>]}}`. `members` never
  holds `<BATCH>` and has no duplicates.
- **Briefs (Step 3).** Under "Bead description" put the batch bead's
  `bd show`, then one `### <member id>: <title>` block per member with its
  description. Scope is still the one diff.
- **Dropping a member (item 7).** Only when one member holds the batch back
  (say a CRITICAL its own scope cannot fix), only before the verdict, and only
  with the user's agreement (it is a design question: log
  `design_question_raised` first). Then: `git revert --no-edit` each of its
  commits on the branch (the revert subjects keep its id, so pre-flight 2's rule
  still holds), run Step 6's tests, append `{ts, event: "member_dropped", bead,
  reason, reverted_shas: [<the revert commits' full SHAs>]}`, and from
  `opensrm/`: `bd update <member> --parent "" --status open`, so it returns to
  ready for a later batch. A dropped member's findings leave the open set only
  by a reviewer closure, as any finding does. Never drop every member.
- **Close (Final step 1).** After 0a-0c pass on the batch's tree, ONE command
  closes every remaining member and the batch bead:
  `bd close <m1> ... <mN> <BATCH> --reason "<summary, naming the batch and any
  dropped member>"`. Dropped members stay open.
- **PR (item 9).** One PR from the branch: title summarising the batch, body
  listing the members (and any dropped member, with its reason). The merge hook
  allows it only when this one archive covers every bead in its commit subjects
  (`scripts/r5_merge_check.py`, opensrm-thm6.4).
- **Resume.** As the single-bead gate; the target is `<BATCH>`.

A batch of one is the single-bead gate: run it without `--batch` (item 10). When
that one bead is a P3 or P4, it waits for a batch unless pre-flight 1's exceptions
hold.

## Gate folder (`--folder`) [opensrm-d7ky.2, .3, .4]

Decision: `nthlayer/docs/superpowers/decisions/gate-folders.md`. `<BEAD>` is the
gate's target (the batch bead under `--batch`), `<REPO>` its repo, `<BRANCH>`
the branch under gate, `G=<ECOSYSTEM_ROOT>/.claude/bin/eco-gate.sh` (in this
section only) and `GT=<ECOSYSTEM_ROOT>/.claude/bin/r5-gate.sh`, which the
transitions table calls `$G`. The roster,
the fix loop, the record and the lock are unchanged. These are the deltas:

- **Pre-flight, after the lock (0) and the range (2).** Fetch the gated repo
  and each input's main checkout (`git -C <member> fetch`; the tool never
  fetches), then build the folder, its inputs pinned at each main's upstream:
  ```bash
  $G build <BEAD> --repo <REPO> --branch <BRANCH>
  ```
  Exit 0 is a verified folder; 1 a failed check, 3 a refusal: abort, release
  the lock. Then load its environment into every later command:
  ```bash
  eval "$($G env <BEAD>)"   # NTHLAYER_ECOSYSTEM_ROOT, OPENSRM_SPEC_DIR, NTHLAYER_FRONT_DOOR
  ```
  Load it in each Bash call that runs the gated code or a front-door tool
  (round 0's steps, the provenance checks, tests after a fix, `r5-findings.sh`,
  `r5-record.sh`): shell state does not persist. A lock call may run with it
  loaded: the installed `r5-lock.sh` stub names its root and the helper never
  reads `$NTHLAYER_ECOSYSTEM_ROOT` (opensrm-d7ky.13). Still run each lock call
  as its own Bash call, never beside a state write. `F=<ECOSYSTEM_ROOT>/.gates/<BEAD>` below.
  The gated checkout is now `$F/<REPO>`: every path this skill names for the
  gated checkout (tests, commits, `git status`, the reviewer briefs) means it.
  git checks a branch out in one worktree at a time, so before `build`, the
  worktree you developed in lets go of it: commit everything, then
  `git -C <dev worktree> checkout --detach` (it keeps the commits; the branch
  ref is shared). From then on the folder's worktree IS the branch.
- **State.** The initial state names `"gate_folder": "$F"` (a non-empty
  string; r5_record refuses anything else, `bad_gate_folder`).
- **Pre-flight 5 (eco-doctor)** runs over the folder:
  `eco-doctor.sh --fetch --workspace "$F" <REPO> nthlayer-common`. Its path
  sources resolve to the pinned siblings, so `SIBLING<FLOOR` and `STALE` judge
  the pinned common, not the main checkout.
- **Round 0** runs in `$F/<REPO>`, and the `round0_completed` event carries
  `"pinned_inputs": <inputs.json's "inputs">` (`jq .inputs $F/inputs.json`).
  r5_record refuses a `gate_folder` state whose round 0 lacks it.
- **A repin** (a mid-gate common release the gate must test against). Only
  between reviews: with a reviewer in flight, wait for its report. If the
  branch must follow (a floor bump and lock), commit that and log it with
  `$GT commit` first. Then:
  ```bash
  $G repin <BEAD> <member> <sha>                       # moves the folder's worktree
  $GT repinned --repo <REPO> --target <BEAD>           # logs input_repinned
  # round 0 again in $F/<REPO>: every step and the provenance checks, as in Round 0
  $GT round0-rerun --repo <REPO> --target <BEAD> --checkout "$F/<REPO>" --results <FILE>
  ```
  `<FILE>` holds exactly
  `{started, steps, checks, findings}`, measured as for `round0_completed`; the
  tool adds the head, the inputs and the verdict. Exit 2 with "round 0 is red"
  means it was logged red: fix, commit, log the commit and re-run, or stop the
  gate. `dispatched` and `verdict` refuse until a re-run is green. Completed
  passes stay complete (`gate-folders.md`, "Recording a repin").
- **Provenance pass.** Before dispatching the reviewer, make the scratch copy
  and point the brief at it, never at `$F/<REPO>`:
  ```bash
  SCR=$($G scratch <BEAD>)       # <F>/<REPO>.scratch, detached at the gated head
  ```
  In the brief's extra clauses, "Work only in" and the test invocation name
  `$SCR`, and the last line asks for `git -C $SCR status --short` (dirt there is
  expected and harmless). After the reviewer returns, instead of the post-pass
  tree check:
  ```bash
  $G scratch-remove <BEAD>
  GATED=$(jq -r --arg r <REPO> '([.audit_trail[] | select(.event == "commit_made")
      | .sha] | last) // .diff_range[$r].head' "<STATE_FILE>")
  $G --json postcheck <BEAD> --head "$GATED"
  ```
  `--head` is the head the GATE recorded (its last `commit_made`, else the
  range's head), read from the state, never `rev-parse HEAD` of the gate
  worktree: that is the thing being checked, and a reviewer's commit there
  would move both sides at once.
  Postcheck exit 0: go on to Step 4. Exit 1 (the gate worktree detached,
  moved, dirty, or the scratch copy still there): the reviewer touched the
  gate worktree. Append `{ts, event: "findings_received", pass: "provenance",
  reviewer_left_tree_dirty: true}`, repair the worktree with the user (never
  discard work you cannot vouch for), and re-dispatch. Fixes are committed in
  `$F/<REPO>`; each re-dispatch of the pass makes a fresh scratch copy of the
  new head. The fix-before-kill-check ordering no longer matters there: the
  scratch copy is made from a commit.
- **Verdict (Final step 0a).** `verdict_recorded` carries `"pinned_inputs"`,
  the inputs in force (`jq .inputs $F/inputs.json` at that moment).
- **Push.** The branch's commits are in the folder's worktree: push from
  `$F/<REPO>`, and fetch them into any other worktree of the branch.
- **Teardown, after the archive (Final step 3a)** and the lock release:
  `$G teardown <BEAD>`. It refuses while a state names the folder, so it
  cannot run before the archive. A refusal there is reported, not forced.

## What this skill does NOT do

- Run reviewers in parallel (the parallel-block hook enforces this; the
  skill writes `current_pass` before dispatch as the hook's signal).
- Loop on MINOR findings or advisory notes. Each is fixed once, dropped with a
  line in the PR body, or, when the rule allows it, filed.
- File polish. "A bug or note found on the way" in `nthlayer/docs/r5-gate.md`
  says what becomes a bead [opensrm-v72rq].
- Decide design questions (escalates; a run with one raised inside a blocking
  pass does NOT auto-close).
- Run on uncommitted working trees (pre-flight rejects).
- Commit a provenance mutation. The post-pass tree check exists precisely to
  stop that; a dirty tree after the provenance reviewer is a re-dispatch, not a
  commit.

## What this skill DOES do automatically

- Close the bead on all-passes-clean (no fix iterations needed, or
  fixes converged inside the 3-iteration limit, and no design question
  escalated inside a blocking pass). User overrides via `bd reopen <bead-id>` if needed.

## Output discipline

Per project Output Token Management rule: chat output between passes is
one line per significant moment ("Pass 1 (correctness): 2 critical, 1
important. Applying fixes."). The detail lives in `<STATE_FILE>`.
Final summary is one screen.
