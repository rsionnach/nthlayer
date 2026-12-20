# Decision: authentication and identity for core, the adapter and Bench

**Status:** DECIDED 2026-12-20 (Rob accepted D3 of the architecture review).
This revises the Phase 0 deferral of auth to v2
(`docs/superpowers/plans/2026-04-21-phase-0-decisions.md`; recorded in
`docs/superpowers/specs/2026-05-06-core-api-security-audit.md`). The choice
to **bridge** to the v2 design rather than bring it forward, and the token
details below, were made while writing this doc; Rob may revise them before
the beads start.

**Context:** core, the override adapter and the respond approval path accept
any caller, and both servers bind `0.0.0.0` by default (review core #9,
adapter #2, workers #3). One forged POST to the adapter rejects a pending
remediation; any client of core can approve an actuation. Bench's operator is
a self-asserted flag defaulting to `operator` (review bench #2), so the
record of who approved or rejected is unverified. D2 (actuation authority)
cannot be enforced until callers are identified.

## Decision

Bridge now with **static bearer tokens mapped to principals and roles**, and
keep that principal and role model when v2 replaces token checking with
Biscuit capabilities in core's authorise module.

1. **core authenticates.** A tokens file (path from
   `NTHLAYER_CORE_TOKENS_FILE`) lists SHA-256 token hashes, each with a
   principal name and roles: `reader`, `writer` (workers, adapter),
   `operator` (a human at Bench). Every request carries
   `Authorization: Bearer <token>`; a missing or unknown token is 401, a
   role that does not allow the route is 403. `/health` stays open. Core
   stamps the authenticated principal on every record it writes
   (`recorded_by`), alongside, never replaced by, any producer field in the
   body. `GET /whoami` returns the caller's principal and roles.
2. **Loopback by default, and no silent open mode.** core and the adapter
   default to `--host 127.0.0.1`. A server bound to a non-loopback address
   with no tokens configured refuses to start unless `--insecure-no-auth` is
   passed, which it logs at startup and reports in `/whoami` (D1's rule:
   the permissive mode is explicit). On loopback with no tokens file, core
   runs open as today, so the demo and local development are unchanged.
3. **Clients send tokens.** nthlayer-common's `CoreAPIClient` reads
   `NTHLAYER_CORE_TOKEN` and maps 401 and 403 to typed results. Workers and
   the adapter use writer tokens.
4. **The adapter verifies inbound callers.** Webhook adapters verify an HMAC
   signature over the raw body with a per-adapter secret
   (`adapters[].secret_env`), constant-time compare, 401 on mismatch; the
   canonical routes take a bearer token from the adapter's own tokens file.
5. **Bench's operator identity comes from its token.** Bench sends an
   operator token and shows the principal from `/whoami`; it stops sending a
   self-asserted reviewer. Until core has auth, Bench refuses `a` and `x`
   while the operator is the default label (notes are still allowed).

## Canonical alternatives

- **Bring v2 forward:** Biscuit capability tokens and Regorus policy in core
  now. The design end state, but it is the largest piece of v2 and would hold
  D2 and every exposed deployment until it lands. The bridge uses the same
  principals and roles, so v2 swaps how a token is checked, not who may do
  what.
- **mTLS between components.** Strong service identity, but heavy for local
  and demo use and it does not identify a human operator at Bench.
- **OIDC / SSO for operators.** Right for a hosted Bench (the v2 textual-serve
  plan); premature for a local terminal. A token issued by an IdP can map to
  the same principal later.
- **Keep deferring auth** and rely on network isolation. Rejected: the
  defaults bind every interface, and D2 needs an identity to check.

## What's routed to no-ops

- No token issuance, rotation or expiry tooling beyond editing the tokens
  file; tokens are long-lived secrets the operator provisions.
- Reads are authenticated (any role) but not filtered: every principal sees
  every record. Per-team visibility is a v2 policy concern.
- The keyed reviewer pseudonym (review adapter #8) is not decided here.

## When the decision unwinds

When v2's authorise module lands, core verifies Biscuit tokens instead of the
tokens file; principals, roles and `recorded_by` carry over. A hosted Bench
adds an IdP in front of the same principals.

## Cross-references

- Epic opensrm-1knc, in order: core opensrm-xgm4, common opensrm-rbwy,
  then adapter opensrm-m5ei, workers opensrm-u9wc, bench opensrm-hz6y,
  then front door opensrm-j29c.
- D2: `docs/superpowers/decisions/actuation-authority.md` depends on this.
- Review: core #9, adapter #2, workers #3 and #10, bench #2.
- Front door: `demo/demo.sh` and the integration harnesses must provision
  tokens or stay on loopback; pages `docs-site/runtime/*.md`,
  `docs-site/reference/env-vars.md`.
