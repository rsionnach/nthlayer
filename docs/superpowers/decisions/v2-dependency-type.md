# Decision: v2 dependencies have no `type`; the entity ref kind carries it

**Status:** DECIDED 2026-12-22 under "Decide, don't block", for Rob to
reverse by reading. Epic opensrm-fyo4; steps fyo4.2 (generate), fyo4.1
(common), fyo4.3 (common).

## Decision

The v2 schema's `Dependency` has no `type` key, and AUTHORING 7.5 says
"`type: database` is carried by the entity ref kind (`resource:` rather than
`component:`)". nthlayer-common's v2 parser read the key anyway, and it was
what told nthlayer-generate a dependency was a database. The schema and the
parser disagreed, the same divergence as opensrm-ih0v. The spec already
rules, so the parser moves to match it, in three steps:

1. **generate (fyo4.2, generate 7.0.4).** It reads the kind from
   `service_ref`: a `resource:` dependency typed as the parser's default
   (`api`) gets no API alerts or panels. Its migrate command stops writing
   `type`. It goes first because, until it ships, a converted database
   without `type` would get API alerts.
2. **common warns (fyo4.1).** The v2 parser still reads `type`, but emits
   `DependencyTypeDeprecationWarning` (public, with `dependency` and
   `declared_type` fields). `convert_opensrm_v1_to_v2` stops writing `type`.
3. **common refuses (fyo4.3).** The v2 parser refuses the key with a
   migration message, as opensrm-ely6 refused `criticality`. This step is a
   later release than step 2, so the warning has time to be seen.

`Dependency.type` stays on the model. It is `api` for every v2 dependency
that declares no `type`, and consumers read the kind from `service_ref`.

## Canonical alternative

- **Add `type` to the v2 schema.** Rejected: it contradicts AUTHORING 7.5,
  and v2 would name a dependency's kind twice.
- **Have the parser derive `Dependency.type` from the ref kind** (`resource:`
  to `resource`). Rejected for now: `resource` is a new value that every
  consumer branching on `type` would have to learn, and it still cannot say
  database, cache or queue. Generate's check on `service_ref` does the same
  job in one place.
- **Refuse `type` straight away, in one common release.** Rejected: generate's
  migrate output and common's own converter both wrote it, so the next common
  release would have refused manifests our own tools had just produced.

## What's routed to no-ops

- A v2 `resource:` dependency gets no technology panels or alerts in
  generate, because v2 has no key that names its technology yet. Generate
  logs `dashboard_dependency_skipped` with reason `resource_not_an_api`.
- nthlayer-core's catalogue serves `Dependency.type`, so a converted database
  dependency reads as `api` there. Filed as a core follow-up to read the kind
  from `service_ref`.

## When the decision unwinds

- If v2 gains a key that names a resource's technology, generate's technology
  panels read it in place of the deprecated `type`.
- To back out step 2 before step 3 ships: restore the converter's `type`
  write and drop the warning. Generate 7.0.4 still honours a leftover
  `type: database`.

## Cross-references

- opensrm `spec/v2/AUTHORING.md` 7.5, "Dependencies lose `critical` and
  `type`"; `spec/v2/schema.json` `definitions.Dependency`.
- nthlayer-common `manifest/parser/v2.py` (`_parse_dependencies`,
  `DependencyTypeDeprecationWarning`), `manifest/opensrm_v1.py`
  (`_convert_dependencies`).
- nthlayer-generate `dashboards/manifest_builder.py` (`_is_untyped_resource`),
  `cli/migrate.py`.
- opensrm-ely6 (the `criticality` refusal this follows), opensrm-ih0v (schema
  vs parser divergence), opensrm-xktw (the remaining v2 divergences).
