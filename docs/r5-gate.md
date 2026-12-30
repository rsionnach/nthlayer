# The R5 review gate

Every task bead in the NthLayer ecosystem passes the R5 gate before its PR
merges and before `bd close`. R5 is a sequential, multi-lens code review based
on Jeffrey Emanuel's Rule of Five. This file is the versioned description of
it [opensrm-xf73]. The workspace-root `CLAUDE.md` and the skills that run the
gate hold the operational detail; when they disagree with this file, one of
them is wrong and should be fixed, not silently preferred.

> **Pending change: R5 Gate v2.** The change request for this file is
> [`superpowers/specs/2026-11-03-r5-gate-v2-nthlayer-spec.md`](superpowers/specs/2026-11-03-r5-gate-v2-nthlayer-spec.md).
> Each of its phases amends this description. Until an amendment lands,
> where the two disagree the spec wins (its section 2). The gate mechanism
> moves to cúramóir; Phase A (baseline, replay corpus, finding schema, round
> record, round 0, tree-keyed verdict) is the NthLayer work now. Phase A's
> part 1 amendment is in (opensrm-6kqs.7): the baseline below, Records, round
> 0 in the pre-flight, and the tree key. "Sequential, not parallel" waits for
> Phase B or D.

> **Pending change: grouped gates.** Decided 2026-12-17
> ([`superpowers/decisions/grouped-gate.md`](superpowers/decisions/grouped-gate.md),
> opensrm-thm6): several beads in one repo may be gated as one unit under a
> batch bead. The merge check and the record take it (opensrm-thm6.2 to
> .4); it is not live until `r5-supervise --batch` exists (opensrm-thm6.5),
> and until then every bead is gated on its own, as described below. See
> "Grouped gates" at the end.

## The roster (revised 2026-11-12; order revised 2026-12-30)

| # | Pass | Kind | Asks |
|---|---|---|---|
| — | clarity | advisory, first | Naming, structure, stale or misleading comments, duplication. |
| — | excellence | advisory, first | Docs, API design, conventions, dependencies, compatibility. |
| 1 | correctness | blocking | Is anything wrong, broken, or a contract mismatch with a caller? |
| 2 | edge-cases | blocking | Empty input, boundaries, concurrency, partial failure, rollback, config edges. |
| 3 | fixture provenance | blocking | Do the tests exercise reality? Mutation kill check, silent skips, fixture shapes traced to the spec. |

The blocking passes run **in that order, one at a time, never in parallel**.
Each is a fix-loop: review, fix, run the suite, commit, re-review the same
lens, until the parser's open set for that lens holds no CRITICAL or
IMPORTANT finding (see Records); the verdict word a reviewer writes is kept
and decides nothing. Three fix iterations without converging escalate to a
human. MINOR findings are never looped on: each is fixed in passing, dropped or
filed by the rule in "A bug or note found on the way".

Clarity and excellence each run **once**, after a clean round 0 and before the
first blocking pass, both on the same tree. Their notes are then settled in one
go, by the same rule: fixed in the fold-in, dropped with a line in the PR, or,
rarely, filed. Neither is looped on
or re-reviewed, and a note left alone holds nothing open. A CRITICAL, a FAIL
from clarity or a NEEDS WORK from excellence must be settled before the first
blocking pass: fixed, or, when it is disputed or cannot be fixed there,
escalated as a question.

They ran last, on the final tree, until 2026-12-30 [opensrm-v72rq]. By then
every blocking pass had ended, so no blocking lens would read a fix for one of
their notes, and a note whose fix changed behaviour became a bead with a gate
of its own. Run first, their fold-in is read by all three blocking lenses. The
cost is that they do not see the blocking passes' own fixes. A gate that had
started a blocking pass before this change finishes in the old order.

Clarity became advisory on 2026-11-12 [opensrm-6kqs.11, R5 Gate v2 spec v1.9
Phase A bead 9, R5-R12]. Over corpus-v1's 91 source records it took 256 of the
1,107 sequential model steps, with a fix round in 69 of them, and the table
below shows no recorded CRITICAL in its 478 first-review findings (60 of them
have no recorded severity). From 2026-08-28
to 2026-11-12 it was the second blocking pass; the archived records of that
period, and the baseline below, show it so.

### Why this order, and why excellence is advisory

Until 2026-08-28 the fourth blocking slot was excellence. The baseline below is
`scripts/r5_baseline.py` run over every archived gate record
(`.claude/r5-state-*-completed.json`, 2026-11-07) [opensrm-6kqs.1]:

86 archived gate records, 63 beads (20 schema v1, 66 v2); excluded: 1 dry run(s), 1 with no lens reviewed.

| pass | records | findings (first review) | CRITICAL | IMPORTANT | MINOR | other | unattributed | re-review findings | reviews | model steps |
|---|---|---|---|---|---|---|---|---|---|---|
| correctness | 86 | 196 | 10 | 49 | 113 | 0 | 24 | 71 | 137 | 194 |
| clarity | 83 | 478 | 0 | 119 | 299 | 0 | 60 | 131 | 156 | 240 |
| edge-cases | 83 | 319 | 14 | 59 | 183 | 0 | 63 | 108 | 164 | 255 |
| provenance | 65 | 228 | 56 | 53 | 90 | 0 | 29 | 76 | 124 | 183 |
| excellence | 82 | 318 | 1 | 31 | 256 | 0 | 30 | 0 | 93 | 110 |
| other passes | 7 | 30 | 0 | 7 | 23 | 0 | 0 | 0 | 7 | 9 |

Sequential model steps per gate: total 991, median 10.5, max 28.

Each row adds up: *findings (first review)* = the four severity columns +
*unattributed*. The severities are the first review's; findings a re-review
raised are counted apart, so a finding re-raised is not counted twice.
*Unattributed* is first-review findings recorded only as a pass total, with no
logged severity: many passes, most v1, recorded nothing else. Model steps are
reviews plus fix rounds, summed over a gate's passes. The script refuses a
record it cannot count without guessing, and then prints no table at all.

**Why the 2026-08-28 table showed 274 findings but 152 severities:** it summed
the passes' first-review totals (274) but the severities logged at every review
(152), so the 150 first-review findings with no logged severity were missing and
the 28 that re-reviews found were added.[^gap]

[^gap]: Over the 21 records that table covered (20 live beads plus the m7su dry
    run), the first reviews logged 124 CRITICAL, IMPORTANT and MINOR:
    274 − 124 = 150, and 150 − 28 = 122, the gap it showed.

On 2026-08-28, over the 20 beads then recorded, all nine CRITICALs came from
correctness and edge-cases, and excellence spent a blocking serial slot to
produce one IMPORTANT in 18 runs. The full record bears it out: first reviews
found 1 CRITICAL in 82 excellence runs and 56 in 65 provenance runs. Meanwhile
the two known escapes cleared every lens, because none asked whether the tests
touched reality:

- **opensrm-oh27** tested `spec.slos` as a list. v1 writes a mapping and v2
  has no such key, so the branch never fired for a real manifest. It survived
  five gate iterations, a 44-fixture suite and two R5 passes, because every
  fixture used the same unreal shape.
- **`test_manifest_v2_archetypes.py`** skipped its whole module when a
  layout-relative path missed, so under one worktree layout the suite stayed
  green while it tested nothing.

The provenance pass took the slot to catch exactly that.

### Repeatability (first figures, 2026-11-12)

The same review does not find the same things twice. Measured on one corpus
entry, `opensrm-wo62-4-2` (tree `cfa4f8e`, the frozen pre-gate head),
reviewed five times with one review per lens and no fixes: twice with the
lens templates as they were (*before*), three times with the R5-FINDINGS
contract of opensrm-6kqs.3 (*after*). Every run used the gate's original
per-lens prompts. Agreement is the Jaccard overlap of two runs' findings,
matched by claim, per lens and pooled over the four lenses that were blocking
at the time; an empty pair counts as full agreement.

| lens | before vs before (1 pair) | after vs after (3 pairs) | before vs after (6 pairs) |
|---|---|---|---|
| correctness | 0.50 | 0.17 | 0.10 |
| clarity | 0.29 | 0.33 | 0.32 |
| edge-cases | 0.29 | 0.56 | 0.31 |
| provenance | 0.20 | 0.17 | 0.19 |
| pooled, any severity | 0.28 | 0.27 | 0.23 |
| pooled, CRITICAL and IMPORTANT only | 0.27 | 0.18 | 0.24 |
| excellence (advisory), any severity | 0.80 | 0.42 | 0.42 |

The per-lens rows count findings of any severity; the catalogue behind them
has 49 distinct issues. Treating one recurring provenance issue (dependency
branches no corpus case reaches) as three issues instead of one moves the
pooled numbers by at most 0.02.

Recall of the archived gate's nine first-review blocking findings, same
lens: 4 and 3 for the two before runs, and 1, 3 and 2 for the after runs.
Three of the nine were raised by no run.

The runs raised 16 blocking findings that the archived gate never did. A
fresh reviewer adjudicated them against the frozen tree, checking six by
mutation: 5 real, 11 noise. The real five are a colour variable that leaks
into console goldens because the console is built before the harness scrubs
it; dependency-inference branches that no corpus case reaches; an
alert-rule sort the harness applies though the order is deterministic;
failure cells that pin only the exit code; and recording-rule order hidden
in the CLI cells. The archived gate raised the last as a clarity finding.

What this says about the gate: a single review is a sample. Two reviews
with the same template agree about as often as two with different
templates. Provenance agrees least, because its kill check picks its own
mutations. A finding count from one gate is therefore not a measure of the
code alone, and a clean pass is a clean sample. Of the extra blocking
findings a second review raises, about a third hold up.

### Sequential, not parallel

A fix made for one lens changes what the next lens reads. Parallel passes
review a diff that is about to change and produce fixes that collide. The
parallel-block hook (below) refuses a second reviewer while one is in flight.

## A bug or note found on the way (opensrm-v72rq)

What a session does with something it finds while working a bead: a bug it
trips over, a MINOR finding, an advisory note. A blocking finding is not
covered: the fix loop fixes it. Decision:
[`fewer-follow-up-beads.md`](superpowers/decisions/fewer-follow-up-beads.md).

1. **Fix it in the branch** when all of these hold:
   - it is in the gated repo, in a file the branch already changes;
   - the fix and its test are small, about 50 lines, and do not take the
     batch over the soft cap (a few lines are fine in a batch already over);
   - it changes no contract and needs no design decision: no wire shape,
     schema, CLI flag, exit code or config key;
   - a blocking review will still read it. After provenance's last review it
     is too late, and after the verdict it is a re-gate.

   It gets its own commit with its test, its subject naming the bead or batch
   (`fix:` where a release should carry it), and a line under "Fixed in
   passing" in the PR body. Advisory notes that change no behaviour share one
   fold-in commit, `r5(advisory): ...`, which no release lists.
2. **File a bead** when it is a defect, or work something needs, and rule 1
   does not hold. Search the open beads first, and append to one that covers
   it. Otherwise label the new bead `follow-up` and link it to the bead that
   found it: `-l repo:<repo>,follow-up --deps discovered-from:<bead>`.
3. **Drop the rest**: wording, naming, comments, log text, tidying, a
   refactor nobody needs yet. Fix it now under rule 1, or give it a line under
   "Not done" in the PR body. No bead.

**No follow-up to a follow-up below P2.** When the bead being worked is itself
a follow-up (the label, or a description that says another bead's gate or
review raised it), a P3 or P4 find is fixed or dropped, never filed. Do not
raise its priority to get round this: P2 means someone can hit it and get a
wrong result, a lost record or a failure. In a batch, the member whose change
the find is in decides; when that cannot be told and any member is a follow-up,
the batch counts as one.

Two things are always filed: part of a bead's own accepted scope that is split
off, which is work owed and not a find, and a security defect that rule 1
does not cover. srm/v1-only finds never are.

## Fixture provenance, concretely

The provenance pass is largely mechanical, and it is the only pass that
writes to the working tree:

- **Kill check.** Each changed behaviour is broken deliberately (invert a
  condition, drop an argument, return a constant) and the narrowest test
  selection must go red. A mutation that stays green is CRITICAL: that
  behaviour has no test, whatever the coverage says. Briefs give the reviewer
  an explicit, bounded mutation list.
- **Execution check.** New tests must actually run: no SKIPPED among them, no
  module collecting zero, no parametrise list computed at collection time
  without a non-zero minimum.
- **Guard check.** Constructs that can make a test go quiet: module-level
  skips, layout-relative paths, early returns, swallowed exceptions.
- **Provenance.** Every fixture shape is traced to a spec citation or real
  artefact, not to the implementation under test. A negative fixture derived
  from an error message tests the error message.

"I could not run the kill check" is not a pass; it escalates.

**Where it mutates.** In a gate run through a gate folder, the reviewer
mutates a scratch copy, never the gate worktree (opensrm-d7ky.4):
`eco-gate.sh scratch <batch>` makes a throwaway detached worktree of the gated
head at `<folder>/<repo>.scratch`, beside the pinned inputs so its relative
reads resolve as the gate worktree's do, and the brief points the reviewer
there. After the pass, `eco-gate.sh scratch-remove <batch>` throws it away,
mutations and all, and `eco-gate.sh postcheck <batch> --head <gated head>`
must pass: the gate worktree is on its branch (not detached), at the gated
head, clean, and the scratch copy is gone. On 2026-12-18 a reviewer that had
restored every file still left HEAD detached; the tree was clean, so `git
status` passed, the next commit missed the branch, and the PR showed the wrong
head (opensrm-boar). A failed postcheck stops the gate.

A gate run outside a folder still mutates its own checkout: the supervisor
checks `git status` itself after the pass, because a mutation left in place
would otherwise be committed as if it were a fix, and a fix is committed
**before** its kill check, since restoring with `git checkout` returns to
HEAD.

## Gate before merge — always

Never merge a bead's PR before its gate has run. Measured, same reviewers and
passes, only the order varying:

| bead | order | cost after merge |
|---|---|---|
| opensrm-oh27 | gated, then merged | 0 follow-up PRs |
| opensrm-z3ab | merged, then gated | 2 PRs, 2 Criticals on `main` |
| opensrm-3470 | merged, then gated | 6 PRs, 4 releases, 2 Criticals on `main` |

For a bead spanning `nthlayer-common` and a consumer, gate and release the
common side first, then build the consumer against the released version.

### The verdict is keyed to a tree (opensrm-6kqs.6, R5-R49)

A gate's record ends in a `verdict`: its state (`CLEAN`, `ESCALATED`,
`PREFLIGHT_FAILED`, `BUDGET`), `tree_sha` (`git rev-parse HEAD^{tree}` at the
commit the gate ended on) and `head_sha`. Closing the bead and merging its PR
both pass only when the state is `CLEAN` and the tree being closed or merged
is that tree; anything else refuses, naming the state or the mismatch
(`scripts/r5_record.py check`). A squash, a reorder or a reworded message
leaves the tree, and so the verdict, intact. Any change to the content after
the verdict, one line included, refuses until the bead is gated again. That
covers advisory fixes too: fold them in before the first blocking pass, or re-gate. The
one exception is a merge of `main` into the branch that the merge queue
verified (below, opensrm-d7ky.8): the batch's own change came through it
unchanged and round 0 is green on the merged tree.

The merge side runs before `gh pr merge` as a Claude Code PreToolUse hook
(`scripts/r5_merge_check.py`), since the records are private and CI cannot
read them. It checks the PR head's tree against the archive of every bead
named in the PR's commit subjects, each gated in the same repo, or against the
`verdict.json` epic-executor writes in each task's run directory. The merge
must carry `--match-head-commit <the head judged>` and no `--auto`, so a push
between the check and the merge cannot merge an unjudged tree. One gated
bead never vouches for another: a PR whose subjects name two beads needs a
CLEAN verdict for the head tree from each (opensrm-thm6.2), or one grouped
gate's archive that covers both (see "Grouped gates"; opensrm-thm6.4). Doc-only PRs
(`.md`, `.rst`, `.txt`, and the static assets `.html`, `.svg`, `.png`, `.jpg`,
`.gif`, `.webp`, `.woff2` under `docs-site/`, the MkDocs source GitHub Pages publishes;
opensrm-73q8), which skip R5, and release-please and dependabot PRs are exempt.
So is a consumer's weekly lock refresh (opensrm-hecqw): a PR whose one changed
file is the root `uv.lock`, modified. It is judged by its files, not its branch,
because a fix pushed to that branch needs a gate, and its merge must be bound to
the head like a gated one. It can carry major versions: read its text first.
Exempt from the gate is not exempt from the cadence: a release-please PR merges
on green CI, bound to its head, when `docs/release-runbook.md` "When to merge a
release PR" says (nthlayer-common's on demand or at most daily; opensrm-nzs2).
An asset outside `docs-site/`, or `mkdocs.yml`, is not a doc. A gate over several repos records no verdict: gate each repo on
its own.

#### Merging after `main` moved: the merge queue (opensrm-d7ky.8)

Two branches gated against the same `main` can each pass and break once
combined. Decision: `docs/superpowers/decisions/gate-folders.md`, "Parallel
gates, serial merges". Before merging a gated PR, with `Q=.claude/bin/r5-merge-queue.sh`:

1. `$Q lock acquire --repo <member>`: one batch verifies against a given `main`
   at a time. Release it on every way out (`$Q lock release --repo <member>`);
   a crashed holder's lease lapses after 15 minutes, and `rm
   .claude/r5-merge-<member>.lock` is the manual escape. Held by another
   session: wait for it in the background with `r5-lock.sh wait --lock
   r5-merge-<member>.lock`, then acquire. Acquire again (same
   session) to refresh it: before the push, and between round 0's steps in
   step 4, which can outlast one lease.
2. Fetch. If `origin/main` is an ancestor of the gated head, merge as before:
   the verdict holds for the PR head's tree.
3. Otherwise merge `origin/main` into the branch (`git merge --no-edit`, a merge
   commit, never a rebase, so the gated commits stay as they were) and push it.
   Its head is the PR head now.
4. Build `<batch>-merge`, a gate folder with the updated head detached
   (`eco-gate.sh build <batch>-merge --repo <member> --at <updated head>`, inputs
   pinned to current `main`), and run round 0 there, each step through
   `r5-record.sh step`, collected as a JSON list.
5. `$Q verify --repo <checkout> --bead <batch> --head <updated head> --main
   <origin/main sha> --steps <steps.json>`. It compares the gated diff (the
   gate's base..verdict head) with the updated diff (`main`..updated head), each
   `git diff -U0` with `index` lines dropped and hunk headers reduced to `@@`;
   a hunk `main` already made, and lockfiles compared by the packages they
   resolve, are the only exceptions. Exit 0 writes
   `.claude/r5-merge-verified/<batch>/<head>.json`; exit 1 names why: a
   differing change is re-gated (outside the lock, then queue again), a red
   round 0 is fixed and re-gated.
6. Merge with `--match-head-commit <updated head>`, as always. The merge hook
   accepts the gate's CLEAN verdict on the gated tree with that
   `merge_verified` record for the PR head, only when the `main` it was
   verified against is on the PR's base (`verify` also refuses a `--main` that
   is not on `main@{upstream}`), and only while GitHub's compare of
   the PR's base with the head is `ahead` or `identical`: if `main` moved
   again (a release-please or dependabot merge, or an owner's), go back to 2.
7. `eco-gate.sh teardown <batch>-merge`, then release the merge lock.

The collisions it re-gates are cheaper avoided: at lane kickoff and at gate
start, `.claude/bin/gate-overlap.sh --repo <member> --branch <branch>`
(`scripts/gate_overlap.py`, opensrm-d7ky.9) lists the files the branch shares
with each branch in flight in the repo. It is advisory and exits 0 whatever it
finds.

What it cannot catch: a semantic clash the full suite does not detect, and the
seconds between the hook's check and GitHub's merge, which only a "require
branches to be up to date" rule on `main` with no bypass closes (a settings
change for the owner).

#### A PR that changes the record format (opensrm-pu5l)

The hook reads records with main's `scripts/r5_record.py` (and the
`scripts/r5_findings.py` it imports). A PR that changes the archive format,
as nthlayer#246 did, ends its own gate with a record in the new format, and
main's builder refuses it (`record_refused`), however clean the gate was. The
hook still refuses that merge: running the PR's own reader would let a PR
choose its judge. It names the case instead, when main refused the record
and the PR changes one of those two files (or its file list is truncated, so
it may). The owner then checks the verdict with the PR's own reader, from
the bead's worktree at the PR head, against the archive the refusal names
(`<id>` is the bead without its `opensrm-` prefix):

```bash
python3 scripts/r5_record.py check <root>/.claude/r5-state-<id>-completed.json --repo .
```

and, on exit 0, merges by hand. Reading only the `verdict_recorded` event,
so a format change stops tripping the check at all, is opensrm-kz22 (parked).

## Records

The shapes are the R5 Gate v2 spec's section 6, which cúramóir owns and this
file does not restate; NthLayer's scripts implement them.

- **Findings** (`scripts/r5_findings.py`, opensrm-6kqs.3). Every reviewer
  template keeps its prose report and ends with one line,
  `R5-FINDINGS: [...]`, an array of section 6 Finding objects (lens,
  severity, path and range, claim, evidence, `verification_level`). The
  parser, never the prose, decides: its open set (prior findings minus valid
  closures, plus new and re-raised ones; silence never closes) is what a
  blocking pass is clean against. A blocking finding below the verification
  floor (default `script`) is UNPROVEN and still blocks. A report whose last
  line is not the contract makes the reviewer UNAVAILABLE: re-dispatched
  once, then, for a blocking lens, escalated; an advisory lens UNAVAILABLE
  twice is recorded, named in the close reason, and does not block (spec
  v1.15, R5-R9). Spec v1.14 reads a shortened `resolves` as a unique prefix
  of four or more hex characters, or rejects it as a closure, never
  UNAVAILABLE; `scripts/r5_findings.py` still exits 2 on one until
  opensrm-6kqs.19 copies the rule from cúramóir's parser.
- **Round record** (`scripts/r5_record.py`, opensrm-6kqs.4). `rounds[]` is
  derived from the state file's audit trail at archive time, never written
  by hand: round 0 (`preflight`), then one `review` or `verify` round per
  reviewer and one `fix` round per fix, each with its head, timestamps and
  per-lens measurements (null when unmeasured, never 0). It ends in the
  `verdict`, below. The supervisor archives with one command,
  `r5-record.sh archive <state file> --root <ecosystem root>`, which builds,
  validates, names and moves the record and removes the state file, or
  changes nothing (opensrm-edix: three archives were written by hand with no
  `rounds[]`, and two had pass summaries keyed `pass`, which the build used
  to skip).
- **Verdict** (opensrm-6kqs.6): state, `tree_sha`, `head_sha`; see "The
  verdict is keyed to a tree".

## Running it

- `/r5-supervise <bead-id>` runs the roster above for one bead, from the main
  Claude Code thread (subagents cannot spawn subagents). `--dry-run` replays
  a closed bead against frozen history.
- `/epic-executor <epic-id>` runs it per task inside an epic, after a
  spec-compliance review.
- `/audit-supervise <bead-id>` is a separate, orthogonal audit (security,
  performance, documentation, style), not part of R5.

The pass templates live in `~/.claude/skills/rule-of-five-review/`
(`<pass>-reviewer.md`). `r5-supervise` and `audit-supervise` live in the
workspace root's `.claude/skills/`, `epic-executor` in `~/.claude/skills/`.

### Pre-flight

The supervisor refuses to start against a drifted workspace. It runs
`scripts/eco_doctor.py --fetch` (via the root's `.claude/bin/eco-doctor.sh`)
and aborts on a **range** finding (`STALE`, `LOCK<FLOOR`, `SIBLING<FLOOR`, `SIBLING>CEILING`,
`NO-CEILING`, `DUPLICATE-NAME`, `DUPLICATE-SCRIPT`, `SIBLING-MISSING`,
`PARSE-ERROR`, and `SKILL-MISSING` / `SKILL-DRIFT` for an installed skill
that is not the front door's, opensrm-pcb2); **currency** findings (`BEHIND`, `FETCH-FAILED`,
`NO-UPSTREAM`) are logged and do not abort. It classifies by prefix, never by
exit code. A gate run against a sibling older than the declared floor tests
the wrong version and still produces a clean record (opensrm-p3bm).

### Round 0 (opensrm-6kqs.5, R5-R1, R5-R33)

Before any reviewer is dispatched, and with no model involved, the supervisor
runs each affected repo's lint, its type check where one is configured, its
full suite, and `scripts/r5_provenance_checks.py` over `BASE..HEAD`. Each
tool runs through `r5-record.sh step <name> [--cwd <dir>] -- <argv...>`,
which measures it (argv, exit, duration, output tail and bytes) and prints one
step object, the shape round 0's `round0_completed` event records, so no step
is measured by hand (opensrm-6kqs.21). The checks read the changed test files for a module-level skip, a
layout-relative path, an early return in a test body, a swallowing except
and a collection-time parametrise list with no minimum, and run them for a
module that collects nothing and a new test that is skipped or deselected.
A red tool, a check hit, or a check that could not run ends the gate
`PREFLIGHT_FAILED` before any model is dispatched: the author fixes and
re-runs it, and a hit is never waived in flight. Round 0 is the record's
first round; a second one after a mid-gate repin is an audit event, not a
round. The checks run again after every fix commit, beside the suite;
a hit there fails that step as a red suite does. They catch the silent skip
that hid `test_manifest_v2_archetypes.py` (opensrm-ih0v). They do not catch
oh27's kind, a predicate that never fires on fixtures as unreal as it is:
that is the provenance pass's kill check.

### Lock and state

- **Lock.** `.claude/hooks/r5-lock.sh` keeps one lock per gate,
  `.claude/r5-supervisor-<repo>--<target>.lock`, keyed by the gated repo and
  the bead (a batch's batch bead, an epic for epic-executor), so two gates in
  one repo run at once (opensrm-d7ky.6; decision
  `docs/superpowers/decisions/per-gate-locks.md`). Until then it was one lock
  per member repo. The repo is still named on every call, `--repo <member>`
  (a worktree maps to its parent repo, by `git rev-parse --git-common-dir`),
  and a call from outside every member with no `--repo` is refused rather
  than guessed (opensrm-otq5). 15-minute lease, refreshed on every dispatch.
  A session runs one gate at a time: `acquire` refuses a session that holds
  another gate's live lock, which also keeps r5-supervise and epic-executor
  from nesting. A gate shares no checkout with another gate because it runs
  in its own gate folder (`--folder`), which is how every gate but a
  `--dry-run` replay runs once per-gate locks are on.
- **Waiting.** A session that finds a lock held waits with one background
  command, `r5-lock.sh wait --repo <member> --target <bead> [--timeout <s>]`
  (or `--lock r5-merge-<member>.lock` for the merge lock), never a hand-made
  sleep loop or a scheduled poll (opensrm-qk8w; design
  `docs/superpowers/specs/2026-12-19-lock-wait-design.md`). It blocks in the
  shell and exits once: 0 when the lock file is gone, 4 when its lease is
  stale (the cases `acquire` reclaims), 5 at the timeout. It never takes the
  lock: acquire after it, and if acquire refuses (another waiter won), wait
  again.
- **Ownership.** `--target <bead>` keeps the lock with its run: if the
  session id changes during a long gate, the same supervisor gating the same
  bead takes its own lock over instead of being refused by it
  (opensrm-gamw).
- **Parallel-block hook.** `.claude/hooks/r5-parallel-block.sh` runs on every
  subagent dispatch and keeps one reviewer in flight per gate: it refuses a
  dispatch from a session whose own gate has a reviewer in flight (its
  window opens when the supervisor logs `reviewer_dispatched`). Another
  session's gate, in this repo or another, never blocks it; a session that
  holds no lock is not checked.
- **State.** The audit trail is one file per gate,
  `<ecosystem root>/.claude/r5-active-<repo>--<bead>.json`
  (`r5-lock.sh state-path --repo <member> --target <bead>` prints it), never
  a worktree's own `.claude/` (reaping the worktree would delete it,
  untracked and unwarned) (opensrm-r6vd). `--` occurs in no repo name and
  no bead id, and both tools refuse one that holds it, so a name splits back
  into its repo and bead. A completed run is archived, as its built record,
  to `.claude/r5-state-<bead>-completed.json`, or
  `r5-state-<bead>-<repo>-completed.json` for a bead's second gate in another
  repo, then that name numbered from 2 (`r5-state-<bead>-<repo>-2-completed.json`)
  for a gate run again in one repo, a re-gate after merging main say
  (opensrm-m57x); an archive is never overwritten.
- **State writes.** Every write goes through `scripts/r5_state.py` (shim
  `.claude/bin/r5-state.sh`): `init` creates the file, `write` replaces it
  with a new version, both reading the new state on stdin; `path` prints the
  file, as `r5-lock.sh state-path` does. Each write refuses unless the
  gate's lock is held for the bead being written (or for its epic, with
  `--lock-target`, under epic-executor) and the state names that bead (and,
  under an epic's lock, names the epic as `lock_target`, which is how the
  dispatch hook finds a task's state: a task's id need not derive from the
  epic's);
  `init` never overwrites, and `write` refuses a file that names another
  bead or an `audit_trail` that does not begin with the one on disk.
  Supervisors used to write it with jq, and on 2026-12-17 an intruding
  session, gating another bead, created the file over the in-flight gate
  whose lock it did not hold; the in-flight gate's appends then landed in
  the intruder's file (opensrm-flni). The workspace's PreToolUse hook
  `.claude/hooks/r5-state-guard.sh` (`r5_state.py hook`) refuses any other
  write it can see: Write, Edit, MultiEdit or NotebookEdit on an
  `r5-active-*.json` path, or a Bash command in which a literal such path is
  a redirection target, a `tee`, `mv`, `rm`, `unlink`, `truncate` or `shred` argument, the
  destination of `cp`, `install` or `ln`, a file `sed -i` or `perl -i` edits,
  or `dd of=`; a glob naming `r5-active-` counts as such a path. Reads and
  comments pass. A path the shell computes (`> $SF`) is not seen:
  the hook stops the literal mistake, not a determined writer. A stale or
  foreign state is the owner's to remove by hand (opensrm-uhq8). The hook is registered
  for `Bash` and `Write|Edit|MultiEdit|NotebookEdit` once this code is on
  `main`: the shim runs main's `r5_state.py`, and one without `hook` would
  refuse every call naming a state file.
- **Transitions.** `scripts/r5_gate.py` (shim `.claude/bin/r5-gate.sh`)
  owns each step of a gate's bookkeeping, one subcommand per transition:
  `pass-start`, `dispatched`, `report-path`, `findings`, `unavailable`,
  `fixes`, `tests`, `commit`, `repinned`, `round0-rerun`, `pass-done`,
  `advisory`, `verdict` and `close` (opensrm-d7ky.5, -d7ky.12). Each reads the state, appends its event and writes it
  through `r5_state.write`, so the lock and append-only checks hold. Counts
  come from the finding parser and the trail, never from the caller: the
  reviewer writes its own report to the path `report-path` prints (the brief
  names it), and `findings` parses it against the open set the trail last
  recorded for that pass. `fixes` refuses while an open CRITICAL or IMPORTANT
  has no status in the round (opensrm-1du41), and `pass-done` while the open
  set holds one. After `eco-gate.sh repin` moves an input,
  `repinned` logs the move and `round0-rerun` logs round 0 on it; until that is
  green, `dispatched` and `verdict` refuse (`gate-folders.md`, "Recording a
  repin"). `verdict` refuses a dirty checkout, and writes
  `verdict_recorded` only after the record it would complete builds,
  validates and checks against that tree. After it only `close` runs (it
  trial-builds the record too): any other transition is refused, because the
  record refuses a round after the verdict. A gate run used to hand-write the
  state with jq about fifteen times, and every lesson about a clobbered
  state, a wrong target or a missing field came from that. Pre-flight and
  round 0 (`init`, `round0_completed`) are still written as before.
- **Which front door runs.** Every `.claude/bin` shim that runs a front-door
  script runs the copy under `$NTHLAYER_FRONT_DOOR` when it is set, else the
  front door's main checkout: `eco-doctor.sh`, `eco-gate.sh`,
  `r5-baseline.sh`, `r5-corpus.sh`, `r5-findings.sh`, `r5-gate.sh`, `r5-record.sh`
  and `r5-state.sh` (opensrm-d7ky.3). A gate run in a gate folder sets it to the
  folder's pinned `nthlayer/`, so its tooling is the version its inputs
  name, not whatever main became mid-gate. `r5-corpus.sh` passes the
  ecosystem root as `--workspace` and `--archive-dir`, because
  `r5_corpus.py`'s defaults are its own `parents[2]`, the folder when run
  from one. Two places do not follow it, on purpose. The merge hook
  (`r5-merge-gate.sh`) judges with main's `r5_merge_check.py` and
  `r5_record.py`, never a branch's, so a PR cannot loosen the check that
  admits it (opensrm-pu5l); and PreToolUse hooks get the session's
  environment, not a variable a Bash call exported.
  `eco-worktree.sh` runs no front-door script.
- **No pull guard.** `r5-pull-gate.sh` and `scripts/r5_pull_check.py`
  (opensrm-pt22) refused a pull of a main checkout while another session's
  gate read it. A gate in a gate folder reads no main checkout, so the guard
  retired with per-gate locks (opensrm-d7ky.6) and the script was deleted
  (opensrm-z92k): pull a main checkout whenever you like.
- **Where the hooks live.** The four hooks and the root resolver are the front
  door's `hooks/`. `scripts/install-hooks.sh` writes a stub for each at
  `<root>/.claude/hooks/<name>.sh` that runs the main checkout's copy with
  `R5_ECOSYSTEM_ROOT` set to that root, and refuses with exit 2 when the copy
  is missing, so a guard fails closed (opensrm-uwvw; decision
  `docs/superpowers/decisions/r5-hooks-in-front-door.md`). The resolver takes
  `$R5_ECOSYSTEM_ROOT`, else the walk up from the working directory; never
  `$NTHLAYER_ECOSYSTEM_ROOT`, which a gate folder sets to the folder
  (opensrm-d7ky.13).
- **Tests.** The lock and the hook are tested by
  `test/test_r5_hooks.sh`, which installs the hooks into a throwaway ecosystem
  and calls them through the stubs, touching nothing live, and the installer by
  `test/test_install_hooks.sh`; the state writer by `test/test_r5_state.py`, the transitions by
  `test/test_r5_gate.py`, in the front door's CI. The sandbox covers two
  gates in one repo: both acquire, each writes only its own state, and a
  reviewer in flight in one does not block the other's dispatch.

### What a clean gate means

Round 0 was clean; each of the three blocking passes ended with no CRITICAL
or IMPORTANT finding in its parsed open set; the suite, lint and round 0's
provenance checks passed after every fix commit; and the provenance kill
checks ran and went red. The advisory reads ran before the blocking passes,
and those passes read whatever was folded in from them. The
supervisor then records a `CLEAN` verdict keyed to that tree (`tree_sha`,
the tree of the commit the gate ended on), checks the tree being closed
against it, and closes the bead. The same verdict is what the merge check
reads, so a clean gate means clean for exactly that tree and no other; a
commit after it needs the bead gated again. A bead with further checkpoints
stays open instead, and the gate record names the checkpoint.

## Grouped gates (decided 2026-12-17, not yet live)

From [`superpowers/decisions/grouped-gate.md`](superpowers/decisions/grouped-gate.md)
(opensrm-thm6). A batch of related beads in **one repo** can share one
branch, one gate, one verdict, one PR and one release. Gate before merge does
not change, and neither does anything above about what a gate runs.

- **The batch is a bead**: an epic whose children are the members. Its id is
  the gate's target everywhere a bead id is today: the lock's `--target`, the
  state file's `target_bead`, the report directory, the r5 fix commits and
  the archive name.
- **Range**: `merge-base(branch, main)..tip`. Every commit subject in it
  names a member or the batch, or the gate stops before round 0.
- **Record**: optional `members`, `batch_size` and `dropped` (spec section 6,
  v1.20). A record without them is a single-bead gate.
- **Size**: at most five members and about 400 changed lines, not counting
  goldens and lockfiles. Logged, not refused.
- **P3 and P4 beads are gated in batches** (opensrm-v72rq): with no theme-mate,
  one joins other ready P3 and P4 beads of its repo, whatever their theme, or
  waits for one. Alone only when it is urgent, blocks other work, or Rob asks.
- **A member that holds the batch back** is reverted out before the verdict
  (`member_dropped`) and returns to ready.
- **Close and merge**: every member and the batch bead close together on the
  batch's verdict. The merge check allows the PR only when one CLEAN archive
  for its head tree covers every bead id in its commit subjects: each is the
  batch bead, a member or a dropped member (opensrm-thm6.4). It finds batch
  archives by their `batch_declared` event, not by name, and never combines a
  batch verdict with per-bead ones.
- **A shared library and its consumer** are never in one batch: the shared
  side's batch is gated and released first.
- **Measured**: `scripts/r5_baseline.py` counts a grouped gate as one row, the
  batch's, with its `members` and `changed_lines`, and reports steps per
  member beside steps per gate; a single-bead gate is one member
  (opensrm-thm6.6). `scripts/r5_corpus.py` looks up an escape under each
  member's id, then the batch's, and refuses a grouped gate in corpus-v1,
  which is frozen (opensrm-thm6.7).
