# Documentation review brief

Focus dimension: **DOCUMENTATION ONLY.** Are public surfaces, non-obvious
behaviour, and contract decisions captured where future readers will find
them? Do NOT comment on correctness, security, performance, or style.

## Checklist

1. **Public-API docstrings** — every new public function, class, method
   has a docstring describing what it does and its non-obvious
   constraints. Private helpers (`_foo`) need docstrings only when the
   why is non-obvious.
2. **Contract docs** — input/output types declared (preferably via type
   hints + a one-line description). Exception conditions named. Side
   effects (file writes, network calls, mutations of shared state)
   called out explicitly.
3. **WHY, not WHAT** — comments and docstrings should explain
   constraints, invariants, surprises. Not restatement of code.
   Implementations that read like prose don't need running commentary.
4. **CLAUDE.md / README parity** — any new public function, module,
   table, CLI flag, env var, or config key referenced in code is also
   referenced in the relevant CLAUDE.md catalogue / README. Drift
   between code and docs is a finding.
5. **Spec / decision-doc references** — when a finding traces back to a
   spec or decision doc (e.g. "spec § 1 test scenario 3"), the
   reference is in the code as a comment or docstring fragment, not just
   in a commit message.
6. **CLI help text** — new flags carry useful `--help` strings; defaults
   are documented; required-vs-optional is explicit.
7. **Type hints** — new code uses type hints where the project does.
   Missing annotations on a public surface is a doc gap, not a style
   issue.
8. **Migration / deprecation notes** — when a function is renamed or a
   field is added, the change carries a comment or CHANGELOG entry
   explaining the rollover for callers.
9. **Worked examples / doctests** — for functions with non-obvious
   shape (parsers, complex regex, stateful machines), a docstring
   example or a doctest pins behaviour better than prose.
10. **Stale references** — diff that renames symbols, removes flags, or
    changes return shapes — search docs for the old name. Stale
    references in CLAUDE.md, README, comments, error messages.
11. **Comment rot** — comments that contradict the code, reference
    deleted code, or reference removed external APIs.
12. **Test docs** — test classes / functions have a one-line summary if
    the *what* is non-obvious. "test_X_does_Y" naming is sufficient
    documentation when the assertions are clear.

## What to read

- The diff.
- The relevant repo's CLAUDE.md catalogue.
- README, docstrings of neighbouring functions (to gauge expected
  documentation depth in this project).
- Spec or decision docs referenced in the change.

## What to skip

- Prose style preferences when the documentation is correct.
- Missing comments on self-evident code (the project leans toward fewer
  comments — restating the code in prose is not a finding).

## Output format

Bullet list, three tiers. Each finding: location + the documentation
gap or drift in one sentence.

```
**CRITICAL** (public contract is undocumented or wrong)
- ...

**IMPORTANT** (non-obvious behaviour lacks why; CLAUDE.md drift)
- ...

**MINOR** (advisory: clearer phrasing, missing reference)
- ...
```

"No documentation issues found" is a valid result. Under 300 words.
