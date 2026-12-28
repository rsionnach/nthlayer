---
name: audit-supervise
description: >-
  Supervises a sequential 4-pass audit review (Security / Performance /
  Documentation / Style) on a target bead. Distinct from /r5-supervise
  which covers Correctness / Clarity / Edge Cases / Fixture Provenance. Same
  orchestration shape (sequential reviewer subagents, fix-loop, structured
  commits, all-clean confirmation) but different lenses. Activate when the
  user invokes /audit-supervise <bead-id> or asks to "supervise the audit
  review" / "run security + perf + docs + style review."
---

# /audit-supervise — sequential audit review supervisor

Same orchestration as `/r5-supervise` with four different review lenses.
Both supervisors share the procedure, state-file schema, pre-flight
checks, fix-loop, and confirm-close discipline.

## Inputs

```
/audit-supervise <bead-id> [--dry-run] [--base <sha>] [--head <sha>]
```

Same shape as `/r5-supervise`. See that skill for the exhaustive flag
documentation.

## Delta from /r5-supervise

This skill **inherits the full procedure** documented in
`.claude/skills/r5-supervise/SKILL.md` — read that skill alongside this
one when running. The differences are:

1. **`supervisor` field in state file** = `"audit-supervise"`.
2. **Pass list** = `["security", "performance", "documentation", "style"]`.
3. **Reviewer templates** live in `.claude/skills/audit-supervise/templates/`
   (not under `~/.claude/skills/rule-of-five-review/`). Read each from:
   - `.claude/skills/audit-supervise/templates/security-reviewer.md`
   - `.claude/skills/audit-supervise/templates/performance-reviewer.md`
   - `.claude/skills/audit-supervise/templates/documentation-reviewer.md`
   - `.claude/skills/audit-supervise/templates/style-reviewer.md`
4. **Commit message** convention: `audit(<pass_name>): <N> findings · <bead-id>`
   (note `audit(...)` prefix vs `r5(...)`).

Everything else — pre-flight checks, state schema, dispatch shape,
fix-loop, test runs, escalation rules, auto-close — is identical.

## Why two skills, not one

The user explicitly requested two distinct supervisors so the lenses
stay scoped: R5 is correctness-and-quality-of-thought; audit is
operational/maintenance. A reviewer subagent dispatched with the
documentation brief should not also be reasoning about edge cases. The
split keeps each reviewer focused.

The two supervisors run **sequentially across a bead**, not in parallel
— Claude Code subagents can't spawn other subagents, so each supervisor
must run in main thread. Total review time on a bead with both
supervisors invoked is ~2× a single supervisor.

## Output discipline

Same as `/r5-supervise`: chat output between passes is one line per
significant moment. Detail in `.claude/r5-active-<repo>--<bead>.json`, written only
through `.claude/bin/r5-state.sh` (`init`/`write --repo <repo> --target
<bead-id>`), as r5-supervise's "State file schema" says [opensrm-flni]. Final summary
is one screen.
