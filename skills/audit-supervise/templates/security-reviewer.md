# Security review brief

Focus dimension: **SECURITY ONLY.** Look for vulnerabilities and unsafe
patterns introduced by the diff. Do NOT comment on correctness logic
that's not security-shaped, naming, performance, documentation, or style
— those are other passes.

## Checklist

1. **Injection surfaces** — SQL, shell, command, LDAP, NoSQL, template,
   XML/XPath. Any string concatenation that crosses an interpreter
   boundary is suspect.
2. **Authentication / authorisation gaps** — new endpoints or operations
   that lack the auth check used by neighbouring code. Privilege checks
   that compare strings without canonicalisation. JWT / session tokens
   logged or returned in error responses.
3. **Input validation at trust boundaries** — webhook payloads, API
   bodies, env vars, file-system inputs. Length caps. Type coercion
   that can be abused (e.g. `bool("False") == True`).
4. **Sensitive-data handling** — secrets in logs, in error messages, in
   code paths that surface to users. Plaintext storage of
   credentials/tokens. Hashing without a salt for low-entropy inputs.
   GDPR / PII surfacing.
5. **Cryptography** — hardcoded keys, weak algorithms (MD5/SHA-1 for
   integrity), missing IV/nonce uniqueness, custom crypto where stdlib
   would do.
6. **Path / file handling** — path traversal (`../`), symlink races,
   tempfile predictability, working-directory assumptions.
7. **Unsafe deserialisation primitives** — Python's binary serialisation
   modules used on untrusted input, YAML loaders that aren't the safe
   variant, `eval` / `exec`, `subprocess(shell=True)` with interpolated
   args.
8. **Race conditions with security impact** — TOCTOU on auth checks,
   non-atomic reads of permissions or capability state.
9. **Error handling that leaks** — full stack traces returned to clients,
   structured-log fields that disclose internals, error responses that
   distinguish "user not found" from "wrong password."
10. **Supply-chain surfaces** — new dependencies; pinning policy; any
    `pip install` / `curl | bash` patterns; CVE-known versions.
11. **Permissions and capability creep** — new actions with elevated
    privileges that don't have a corresponding deny path; safe-action
    registries that gain dangerous entries silently.
12. **Cross-cutting** — denial-of-service shapes (unbounded recursion,
    unbounded memory growth driven by untrusted input), regex
    catastrophic-backtracking, SSRF (outbound HTTP based on user input).

## What to read

- The diff (BASE_SHA..HEAD_SHA per repo).
- Surrounding code where the diff lands — to spot patterns the diff
  diverges from (e.g. neighbouring endpoints use auth middleware,
  this one doesn't).
- Any docstrings claiming "trust boundary" or "validates input" — verify
  the claim against the implementation.

## What to skip

- Style nits, documentation gaps, naming, dead code, performance
  micro-optimisations. Other passes.
- Pre-existing security debt outside the diff (note in passing if
  egregious, but don't block on it).

## Output format

Bullet list with three tiers. Each finding: one or two sentences
describing the vulnerability + the location (`file_path:line`).

```
**CRITICAL** (block on fix)
- ...

**IMPORTANT** (block on fix)
- ...

**MINOR** (advisory)
- ...
```

"No security issues found" is a valid result. Keep under 350 words
total. If you need to flag something *almost* critical that isn't quite
exploitable today but trends bad, put it under IMPORTANT with the
"latent" framing.
