# Style review brief

Focus dimension: **STYLE ONLY.** Project conventions, naming consistency,
formatting, idiom alignment with neighbouring code. Do NOT comment on
correctness, security, performance, or documentation — those are other
passes.

This is the last and lowest-blocking pass. Findings here are usually
MINOR; CRITICAL is reserved for project-convention violations that will
cause real friction (broken naming schemes that break grep, mixed
formatting that breaks diffs).

## Checklist

1. **Naming conventions** — match the project's chosen casing
   (snake_case for Python identifiers, PascalCase for classes).
   Acronyms follow the local convention (`HTTPClient` vs `HttpClient` —
   pick the one neighbouring code uses). New names align with patterns
   already in the repo.
2. **Idiom alignment** — if neighbouring code uses dataclasses,
   don't introduce Pydantic for a similar shape (memory feedback:
   `feedback_avoid_heavy_deps.md`). If the codebase uses lookup dicts
   over regex, follow suit (`feedback_no_regex.md`).
3. **Imports** — sorted by ruff's import sorter, grouped (stdlib /
   third-party / first-party). No unused imports. No star-imports
   except where the project explicitly uses them (e.g. `__init__.py`
   re-exports).
4. **`from __future__ import annotations`** — present on every code
   module (per `nthlayer-common/CLAUDE.md` convention).
5. **Type-hint style** — match the project's pep604 union style
   (`int | None` vs `Optional[int]`); consistent use of `list[X]` over
   `List[X]` (Python 3.9+).
6. **Public vs private surface** — leading underscore for module-private
   helpers. Re-exports via `__init__.py` `__all__` for new public
   symbols, where convention dictates.
7. **Test style** — `TestX` class naming, test files mirror source
   layout, fixtures live in `conftest.py` when shared.
8. **Comment style** — comments in the project's chosen voice (terse,
   WHY-not-WHAT). New comments don't reference task IDs / bead IDs /
   "added for X" context that rots.
9. **Error-message style** — error strings in the project's voice
   (concrete details vs. vague "something went wrong"). Consistent use
   of `f"…"` vs `.format()` vs `%` per the project.
10. **Logger usage** — `structlog.get_logger(__name__)` at module top
    if that's the project pattern; not `logging.getLogger`. Log keys
    use the project's snake_case convention.
11. **Code formatting** — ruff/black-clean for files touched. Trailing
    commas present where ruff expects them.
12. **String / quote style** — match neighbouring quote choice (single
    vs double); f-strings for interpolation; no unnecessary
    f-string-without-placeholders.

## What to read

- The diff.
- 2-3 nearby files in the same directory to gauge "what does this
  project usually look like." Style is contextual; the project's
  internal consistency matters more than any external standard.
- The repo's `pyproject.toml` for ruff/mypy/black config — to know
  what's already enforced automatically (don't flag what ruff already
  catches).

## What to skip

- Anything ruff already flags — that's a tooling problem, not a review
  finding.
- Personal style preferences. The project has a voice; align with it,
  don't impose yours.
- Nits on code outside the diff.

## Output format

Bullet list, three tiers. Each finding: location + the convention
break in one sentence.

```
**CRITICAL** (breaks a project-wide convention with measurable cost)
- ...

**IMPORTANT** (clear inconsistency with neighbouring code)
- ...

**MINOR** (advisory)
- ...
```

"No style issues found" is a valid result. Under 250 words.
