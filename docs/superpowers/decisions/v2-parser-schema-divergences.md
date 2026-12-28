# v2 parser vs schema: six divergences (opensrm-xktw)

Date: 2026-12-23. Taken under "Decide, don't block" (Rob, 2026-12-21); Rob
reverses by editing this page.

## Decision

While writing the manifest field reference (opensrm-wwfc.2), six places turned
up where nthlayer-common's v2 parser (`manifest/parser/v2.py`, 6.5.x) and
`opensrm/spec/v2/schema.json` disagree. A manifest can load and still fail
schema validation, or pass validation and still fail to load. Each divergence
needs a ruling on which side moves.

**The rule used for every ruling:** the published schema is the contract.
Where AUTHORING.md already says what the field means, the side that disagrees
with AUTHORING moves. Where AUTHORING says nothing, the parser follows the
schema. Before ruling, I scanned all 162 v2 manifests in the workspace; none of
them hits any of the six divergences.

| # | Divergence | Ruling | Side that moves |
|---|---|---|---|
| 1 | Parser reads `spec.outcomes` (`decision_value` required once the block is present); the schema does not declare it | **Declare `spec.outcomes` in the schema**, optional, with the shape the parser enforces | opensrm |
| 2 | Parser reads `spec.observability`; AUTHORING 7.1 maps v1's block to `spec.instrumentation` (metrics) or to nothing | **The v2 parser refuses `spec.observability`**, with a message that points to `spec.instrumentation` and `metadata.annotations` | nthlayer-common |
| 3 | Parser requires `owner.escalation` (and `owner.group`) to be a `group:` ref; the schema allows any entity kind | **The schema restricts `owner.group` and `owner.escalation` to `group:` refs**. `technical_contact` stays any kind | opensrm |
| 4 | Parser requires `dependencies[].service` to be a `component:` or `resource:` ref; the schema allows any kind | **The schema restricts `dependencies[].service` to `component:` or `resource:` refs** | opensrm |
| 5 | Parser lets `spec.service.name` fall back to `metadata.name`; the schema requires it | **The parser refuses a missing `spec.service.name`** (templates keep their own identity rules) | nthlayer-common |
| 6 | Parser defaults `required_metrics[].type` to `counter` (and `name` to `""`, and skips a non-mapping item); the schema requires `name` and `type` | **The parser refuses an item that is missing `name` or `type`, or is not a mapping** | nthlayer-common |

### Why

1. **`outcomes` is a working feature with no other home.** Workers' retrospective
   uses it to attribute financial impact (`learn/retrospective.py`). Refusing it
   would remove that feature from v2. Declaring it is additive, and every
   manifest that loads today still validates.
2. **`observability` is a v1 block that v2 replaced.** AUTHORING 7.1 lists its
   v2 equivalents, or says there are none. This is the same kind of change as
   ely6 (`criticality`) and fyo4.3 (dependency `type`): a key v2 does not have
   is refused, not silently read. Generate's docs generator reads
   `manifest.observability`. That field stays None for v2, as it already is for
   every v2 manifest in the workspace, and srm/v1 manifests are unaffected.
3. **The parser and AUTHORING already agree.** AUTHORING §4 (owner) calls
   `escalation` "the rota to wake", a group, and every example uses `group:`.
   Tightening the schema breaks nothing that loads, and loosening it later is
   not a breaking change. Loosening the parser, the other option, would need a
   new meaning for a `user:` escalation that nothing pages.
4. **Same reasoning as 3.** AUTHORING 7.5 gives the kinds: `resource:` for a
   database, cache or queue, `component:` for a service. This also settles the
   spec side of opensrm-1kpy, deferred since 2026-12-07; fyo4 settled its
   parser side.
5. **A schema validator already rejects these manifests.** A manifest that
   loads only because of the fallback is invalid wherever it is checked against
   the schema, for example in CI. The parser should not accept what the
   contract refuses.
6. **Same reasoning as 5.** Defaulting a required field also hides a typo:
   `typ: gauge` loads as a counter.

## Canonical alternative

- **Loosen the schema to match the parser everywhere (2, 5, 6).** This would
  make the schema describe one implementation's leniency, and the leniency in
  2 contradicts AUTHORING 7.1.
- **Loosen the parser for 3 and 4.** This would add meanings (a `user:`
  escalation, a `system:` dependency) that no consumer implements.
- **Refuse `spec.outcomes` (1).** This would remove a feature that is in use.
- **Warn first, refuse at the next release (2, 5, 6).** fyo4 warned first
  because generate's converter was still writing the key. Here nothing writes
  these shapes: the v1 converter does not emit `spec.observability`, a service
  name or a metric without a type. With no producer to migrate, a warning
  release buys nothing.

## What's routed to no-ops

- generate's docs generator reads `manifest.observability` (`generators/docs.py`)
  and so does its orchestrator. For v2 manifests that field is always None, as
  it already is for every v2 manifest in the workspace. Only srm/v1, which is
  deprecated, still fills it.

## When the decision unwinds

- If a real consumer needs a `user:` escalation or a dependency of another
  entity kind, loosen the schema and the parser together. That is not a
  breaking change.
- If v2 gets an observability block of its own, which would be a spec change,
  the refusal in ruling 2 goes.

## Cross-references


- **opensrm-xktw.1** (repo:nthlayer-common): rulings 2, 5 and 6 in
  `parser/v2.py`. This is a `fix:`, because v2 is a draft (the precedent is
  ely6 and fyo4.3).
- **opensrm-xktw.2** (repo:opensrm): rulings 1, 3 and 4 in `schema.json` and
  AUTHORING.md, with negative examples where the spec suite has them.

The two children do not depend on each other. The parser already enforces 3
and 4 and already reads 1, so neither change can turn the other repo's CI red.
