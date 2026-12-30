---
name: lane
description: The procedure one lane session follows to work one NthLayer member repo's beads in batches, from kickoff through gate, merge and release, then on to the next batch. Activate when the user invokes /lane <repo>, asks to "run the <repo> lane", "take the next batch", or starts a session meant to work a member repo's ready beads.
---

# /lane <repo>: one member repo's beads, batch by batch

`<repo>` is a member directory (`nthlayer-common`, `nthlayer-core`, `nthlayer`, ...).
This skill is the lane procedure; the root CLAUDE.md holds the hard rules it
follows. It is versioned in the front door (`nthlayer/skills/lane/`) and linked
into the ecosystem root by `nthlayer/scripts/install-skills.sh`; eco-doctor
reports a copy that has drifted (`SKILL-DRIFT`), and a gate refuses on it. To
change the procedure, change it there, through a gated PR [opensrm-pcb2].

`<ROOT>` is the ecosystem root. Start the session there (`cd <ROOT> && claude`):
the hooks, supervisor skills and memory load only from it. Run `bd` from
`<ROOT>/opensrm`.

## 0. Is this lane free?

Several sessions may gate in one repo at once: the lock and state are per gate
(opensrm-d7ky.6), and each gate runs in its own gate folder. Before anything
else, see what is in flight:

```bash
cd <ROOT>/opensrm && bd list --status in_progress --label repo:<repo> --json
ls <ROOT>/.claude/r5-active-<repo>--*.json <ROOT>/.claude/r5-supervisor-<repo>--*.lock 2>/dev/null
```

An in-progress batch you did not claim in this session is another session's,
or an earlier session's: leave it, and take a different ready bead. Resume it only if the user says this session is that
lane; otherwise stop and say whose it looks like. Never edit or remove another
gate's state or lock: the hooks refuse it, and the owner removes it by hand.

## 1. Start checks, every session and before every batch

1. **Workspace drift.** `bash <ROOT>/.claude/bin/eco-doctor.sh --fetch <repo> nthlayer-common`.
   Classify each line by its prefix, never by the exit code (it is 1 for any
   finding):
   - **Range** (`STALE` `LOCK<FLOOR` `SIBLING<FLOOR` `SIBLING>CEILING`
     `NO-CEILING` `DUPLICATE-NAME` `DUPLICATE-SCRIPT` `SIBLING-MISSING`
     `PARSE-ERROR` `SKILL-MISSING` `SKILL-DRIFT`): stop: start no batch
     while one stands (the gate would refuse later anyway). Then clear it:
     `SKILL-*`: pull the front door's main checkout (section 7), then run `<ROOT>/nthlayer/scripts/install-skills.sh`. A finding in
     `<repo>`'s own floor or lock: that fix is this lane's next batch, so
     file or take its bead and start section 2 with it. Anything else: report
     it and wait.
   - **One exception, `STALE` on nthlayer-common in a consumer** (a repo
     whose `pyproject.toml` takes common as a path source), where the lock is
     at or above the declared floor and common's main checkout is AHEAD of
     the lock. Under
     nzs2 (`dependency-pinning-and-release-cadence.md`) that is expected: a
     consumer bumps its floor only when it needs newer common, never because
     common released. Note it and go on; the gate pins common at the floor
     (section 4), where the check is clean. `STALE` with the lock below the
     floor is `LOCK<FLOOR` as well, and a checkout behind the lock means
     common's main checkout needs a pull (section 7): both stop as above.
     [opensrm-c6t8]
   - **Currency** (`BEHIND` `FETCH-FAILED` `NO-UPSTREAM`): note it and go on.
2. **What changed since this procedure was written.** Read every decision
   merged after this skill's last commit. Select by ancestry, never by date:
   a branch merged late keeps its commits' earlier dates, and `--since` would
   miss its decision.
   ```bash
   skill="$(git -C <ROOT>/nthlayer log -1 --format=%H -- skills/lane)"
   [ -n "$skill" ] || { echo "no skills/lane history: cannot scan" >&2; false; }
   git -C <ROOT>/nthlayer log "$skill"..HEAD --format='%h %s' -- docs/superpowers/decisions docs/r5-gate.md
   ```
   An empty `$skill` (a shallow clone, or a checkout from before the skill
   reached main) means the scan never ran: stop and say so, never read it as
   "no new decisions".
   Where one contradicts this skill, follow the decision, and file a
   `repo:nthlayer` bead to bring the skill in line (if none is open for it).
3. **Release work owed** (section 6) comes before a new batch.

## 2. Kickoff: form the batch

A lane works in batches [opensrm-thm6]. From the ready beads labelled
`repo:<repo>` (never `repo:cross`: those run in the nthlayer-common lane, the
shared repo gated and released first), pick the highest-priority theme and every
ready bead sharing it, under the soft cap: 5 members, ~400 changed lines with
goldens and lockfiles excluded. Over it is a note, not a refusal. A single P0,
P1 or P2 bead is right only when nothing ready shares its theme, or it is urgent.

**Never gate a P3 or P4 bead alone** [opensrm-v72rq]: alone it costs about six
reviews, in a batch about two and a half. In this order:

1. its theme's batch, whatever that batch's priority, while under the cap;
2. a batch of the repo's ready P3 and P4 beads, any theme, those touching the
   same files first;
3. leave it ready, and take other work. When it is the only ready bead left,
   stop and report it as waiting for a batch.

A `repo:cross` P3 or P4 is split into one child per repo, each joining its own
repo's batch, the shared repo's gated and released first.

The exceptions are a bead that is urgent (a red `main`, a blocked release),
that blocks other work, or that the user asks for by name. Say which in the PR
body.

```bash
cd <ROOT>/opensrm && bd ready --label repo:<repo> --json
bd create "<theme> (<repo>)" -t epic -l repo:<repo> --json      # the batch bead
bd update <member> --parent <batch> --claim                     # each member
bd update <batch> --claim
cd <ROOT> && git -C <repo> fetch && .claude/bin/eco-worktree.sh <repo> <batch-slug>
U="$(git -C <ROOT>/<repo> rev-parse --abbrev-ref main@{upstream})"  # e.g. origin/main
git -C <ROOT>/<repo>-<batch-slug> merge --ff-only "$U"   # catch the cut up to main; no-op if current
.claude/bin/gate-overlap.sh --repo <repo> --branch <batch-slug>  # advisory
```

`<batch-slug>` is bare (no `/`): eco-worktree names the directory
`<repo>-<basename of the slug>` and the branch the slug itself, and the lines
above assume they match. The member's remote is whatever `main` tracks
(`nthlayer-remote` in the front door, `origin` elsewhere), hence
`main@{upstream}`.

The overlap check lists files the branch shares with other branches in flight:
re-form the batch to avoid one if you can; the merge queue (section 5) is the
guarantee. Never `claude --worktree` or agent `isolation: worktree` on a Python
member: siblings must be siblings. Every gate runs in a gate folder
(`/r5-supervise --folder`) now that locks are per gate (opensrm-d7ky.6;
opensrm-uyqr rewrites this section for the tool-owned bookkeeping).

## 3. Work

- Plan first (`rule-of-five-planning`), planning files in the scratchpad, not
  the repo. Test-first. Derive negative fixtures from what the parser or spec
  requires, never from what the code accepts.
- Every commit subject names a member or the batch as a whole word, under 72
  characters (GitHub cuts longer subjects, and the bead id with them).
  `feat:`/`fix:` where a release should follow; front-door `scripts/` and
  `test/` take `chore`/`test`/`ci`.
- **A bug or note found on the way** [opensrm-v72rq]: fix it in this branch when
  it is in a file the branch already changes, small, and no contract or design
  change; its own commit and test, a "Fixed in passing" line in the PR body.
  File a bead only for a defect or needed work that does not fit, after
  searching for an open one that covers it, with
  `-l repo:<repo>,follow-up --deps discovered-from:<bead>`. Polish is fixed now
  or dropped with a "Not done" line, never filed, and a follow-up never spawns
  a P3 or P4 follow-up. The whole rule: `nthlayer/docs/r5-gate.md`, "A bug or
  note found on the way".
- `git status` before each commit; no secrets, scratch paths or private gate
  notes in the repo.
- A decision you take ("Decide, don't block") goes in the member bead
  (`--append-notes`) and the PR body; a substantial one in a decision doc under
  `nthlayer/docs/superpowers/decisions/`.
- Before the gate: the repo's full CI suites on every Python its CI runs, in the
  layout CI checks out; `python3 <ROOT>/nthlayer/scripts/r5_provenance_checks.py
  check --repo <worktree> --base <merge-base> --head HEAD --pytest "<the repo's
  pytest>"` clean; push the branch.

## 4. Gate

`/r5-supervise --batch <batch>`. Never merge before it. Clarity and excellence
run first, and their notes are settled in the fold-in before the
blocking passes [opensrm-v72rq]. Every gate runs in a
gate folder (`--folder` is the default except under `--dry-run`), under its
own lock and state, `r5-supervisor-<repo>--<batch>.lock` and
`r5-active-<repo>--<batch>.json` (opensrm-d7ky.6). The supervisor writes the
state only through `.claude/bin/r5-gate.sh`, one subcommand per transition
(`pass-start`, `dispatched`, `findings`, `fixes`, `tests`, `commit`,
`pass-done`, `advisory`, `verdict`, `close`; opensrm-d7ky.5), and the
reviewer writes its report to the path `report-path` prints. Never edit the
state with jq or by hand: the counts come from the parser and the trail.

A consumer of nthlayer-common gates against the common its floor declares,
as its CI does (nzs2 rule 1), so pin common at the floor's tag when the
folder is built:
`--pin nthlayer-common=$(git -C <ROOT>/nthlayer-common rev-parse "v<floor>^{commit}")`,
with `<floor>` read from `<repo>`'s `pyproject.toml`. A missing tag is a stop,
never a fall back to main. A batch that bumps the floor pins the new floor.
[opensrm-c6t8] If this gate's lock or
state file is held by another session (the same bead claimed twice): wait, with
`bash <ROOT>/.claude/hooks/r5-lock.sh wait --repo <repo> --target <batch> --timeout 7200`
as one background command (exit 0 free, 4 stale lease, 5 timeout; then acquire,
opensrm-qk8w), never a sleep loop or a scheduled poll, and if it
looks abandoned, report it to the user with the evidence (last audit event,
lock age) instead of touching it. A gate that escalates (a design question it
cannot record as a decision, an unrunnable kill check, a non-converging pass)
stops the lane: report and wait.

## 5. PR and merge

- One PR from the branch. Title: plain words summarising the batch, not a
  conventional-commit prefix. Body: the members, the decisions taken, any
  dropped member with its reason, "Fixed in passing" and "Not done" where there
  is anything to list, ending with the attribution line.
- The lane merges its own PR without asking when all three hold: the gate is
  CLEAN, every required check is green, and the PR head is the verdict's head:
  `gh pr merge <n> -R rsionnach/<repo> --merge --match-head-commit <sha>`, never
  `--auto`. A hook refusal, a red or pending check, or a moved head means
  re-gate or ask; never override.
- `main` moved since the gate (the PR is behind): the merge queue, exactly as
  `nthlayer/docs/r5-gate.md` "Merging after main moved" says (merge lock,
  merge `main` in, round 0 in a `<batch>-merge` folder, `r5-merge-queue.sh
  verify`, merge bound to the updated head, teardown, release the lock).
  A stale merge ref on GitHub: close and reopen the PR.

## 6. Release, by repo [opensrm-nzs2, 2026-12-22]

release-please keeps one open release PR per repo, collecting merged changes.
Merge release PRs on green CI, bound to their head (`--match-head-commit`), on
this cadence:

| Repo | Release PR merges |
|---|---|
| `nthlayer-common` | **On demand**: when a consumer bead waits on the change; otherwise at most once a day. |
| every other member | On green, after the lane's merge. |

A consumer **bumps its nthlayer-common floor only when it needs newer
common**: a cross-repo bead using new API, or a canary break that a common fix
solved. Never merely because common released. Confirm the release is on PyPI
first (`<ROOT>/nthlayer/docs/release-runbook.md`), then bump floor, lock and `EXPECTED_MAJORS`
where a major moved, in a gated batch. Consumer CI tests common at the tag
`v<floor>`; the common-main canary is advisory and a red canary is a bead or a
floor-bump PR, not a red `main`.

## 7. Loop

1. Pull `<repo>`'s main checkout, and the front door's if the batch was there.
   Gates run in gate folders, so a pull never changes what a gate in flight
   tests (opensrm-d7ky.6); never remove another session's lock.
2. If the batch added or renamed a skill under the front door's `skills/`, run
   `<ROOT>/nthlayer/scripts/install-skills.sh` (an existing skill's link
   follows main by itself).
3. Record the batch in `<ROOT>/plans/thm6-pilot/checkpoints.md` while the
   grouped-gate pilot is open.
4. Remove the batch worktree once merged (check `git status --short` and any
   untracked `.claude/` inside it first).
5. Back to section 1 for the next batch. Stop and report when no ready
   `repo:<repo>` bead is left, or only one P3 or P4 bead waiting for a batch
   (section 2), or a gate escalates.

## Stop and ask, only for

Destructive or outward actions: force-pushing or rewriting `main`; deleting
tags, releases, or other people's branches or data (another gate's state
included); changing access, secrets or security settings; spending money
(paid eval runs are Rob's, on his key); anything prohibited outright. Every
other decision is taken, recorded, and the lane goes on.
