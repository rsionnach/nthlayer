---
name: handoff
description: >-
  Produces a session-handoff document at ./handoffs/YYYY-MM-DD.md so the next
  session (or another operator) can pick up work without losing context.
  Captures session summary, completed beads with commit SHAs, open beads,
  blockers, pending decisions, and a self-contained kickoff prompt for the
  next session. Activate when the user invokes /handoff, asks "wrap this up
  for tomorrow," or signals end-of-session.
---

# /handoff — session handoff document

Generates `./handoffs/YYYY-MM-DD.md` (under the cwd, typically the ecosystem
root) summarising the current session so a fresh session can resume cleanly.
The handoff is a checked-out artefact, not auto-memory — it captures the
specific session, where memory captures durable cross-session preferences.

## When this activates

- User types `/handoff`.
- User says "wrap up for tomorrow," "write me a handoff," "session summary,"
  or similar end-of-session signals.
- Before a planned context-switch where the user wants a way to resume.

Don't run this proactively at the end of every session unless explicitly
asked.

## Produced shape

The output file follows this exact structure (use the section headings
verbatim so future sessions and any future tooling can grep / parse):

```markdown
# Session handoff — YYYY-MM-DD

## Summary

One paragraph. What did this session accomplish, and why does it matter?
Lead with the headline ("Closed jmy.1; landed Outcomes schema + financial
impact primitive across nthlayer-common and nthlayer-workers"). Mention
any meta-decisions ("Switched R5 review discipline from parallel to
sequential after parallel run missed two CRITICAL findings"). Skip the
play-by-play — readers can follow the bead trail for that.

## Completed beads

- **opensrm-X.Y.Z** — one-line summary. Commits: `repo@<sha>` (and any
  follow-ups filed as new beads, e.g. "follow-up beads X.A / X.B").
- ...

If a closed bead spans multiple repos list every commit SHA. The next
session needs these to navigate `git log --oneline` quickly.

## Open beads

Format the same way; mark each with current status — `[OPEN]`,
`[IN PROGRESS]`, `[BLOCKED on X]`, `[DEFERRED]`. Order by priority then
recency. Don't list every open bead in the database — just (a) anything
the user explicitly mentioned this session, (b) anything filed as a
follow-up to closed work this session, and (c) the user's stated next
priorities.

## Blockers and pending decisions

Bullet list. Each item one or two lines:
- Decision needed on X (options: A, B, C; recommendation: A; reason: ...).
- Blocker: dependency Y not landed; tracked under bead Z.
- Open question: should we ... ?

Empty list is a valid result. Write "None." rather than omitting the
section so the structure stays uniform across handoffs.

## Kickoff prompt for next session

A self-contained prompt the user can paste into a fresh session to
resume. Must include:
- The current branch / commit state per repo touched.
- Any pinned context (active bead, current priority).
- Specific next action ("Start `opensrm-jmy.5` — governance bridge").
- Pointers to this handoff and to relevant memory files.

Frame it as direct second-person instructions ("Read this handoff at
`handoffs/YYYY-MM-DD.md`. Resume by..."). Keep under 200 words —
the kickoff is a launchpad, not a re-summary of the day's work.
```

## How to assemble each section

1. **Date** — use today's date in the user's timezone (Europe/Dublin).
   `date +%Y-%m-%d` is fine; never invent a date.

2. **Summary paragraph** — synthesise from the conversation. State what
   landed, the load-bearing decisions, and any meta-changes (workflow
   rule updates, new skills installed, etc.). Don't just list beads —
   that's the next section.

3. **Completed beads** — gather from `bd close` calls in this session.
   For each, run `git log --oneline --all -n 20 --since="$(date -v-1d
   +%Y-%m-%d)"` per repo touched (or read the conversation for
   already-known SHAs). Don't fabricate SHAs — if you can't find one,
   write `commits: see <repo> log` and flag it.

4. **Open beads** — call `bd list --status open --json --limit 0` from
   `opensrm/` and filter to:
   - Beads filed this session as follow-ups to closed work
   - Beads the user named explicitly
   - The user's stated next priorities
   Don't dump the full open list (currently ~50 beads).

5. **Blockers / pending decisions** — read the conversation for any
   "we should decide" / "blocked on" / "TODO before X" moments. If
   nothing surfaced, write "None."

6. **Kickoff prompt** — last section. Three sub-sections in plain prose:
   *State*: per-repo branch + last commit SHA. *Context*: relevant
   memory entries / docs to read. *Next action*: one specific bead or
   task with the bead ID and a one-line scoping hint.

## Saving

```bash
mkdir -p ./handoffs
# Write file to ./handoffs/$(date +%Y-%m-%d).md
```

If today's handoff already exists, append a `## Addendum (HH:MM)`
section rather than overwriting — multiple handoffs per day can happen
when work resumes after a break. Don't silently overwrite a prior
handoff.

## What NOT to include

- Tool-call traces or verbose narration of how things were done — the
  bead trail and git log carry that.
- Auto-memory updates done this session (memory has its own
  durability; the handoff doesn't need to mirror it).
- Code snippets longer than ~10 lines (link to the commit instead).
- Speculation about beads or work that didn't happen.

## Output discipline

Per project Output Token Management rule: the handoff document itself
can be detailed (it's a file), but the chat response after invoking
this skill should be one-line confirmation: "Handoff written to
`handoffs/YYYY-MM-DD.md` — N completed beads, M follow-ups filed."
