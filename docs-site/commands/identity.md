# nthlayer identity

!!! warning "Demo data only, apart from `normalize`"
    In nthlayer-generate 5.0.14, `nthlayer identity` has no data source. Outside `--demo`, `resolve` and `list` start from an empty registry, so they find nothing, and `add-mapping` lasts only for the one command. The only subcommand that does real work on your input is `normalize`.

`nthlayer identity` (from nthlayer-generate) is meant to map the different names a service has across tools (`payment-svc`, `payment-api-prod`, a Kubernetes deployment, a Backstage component) to one canonical name. It does not read manifests.

## Usage

```
usage: nthlayer identity [-h] {resolve,list,normalize,add-mapping} ...

    resolve             Resolve a service name to canonical identity
    list                List all known service identities
    normalize           Show how a service name gets normalized
    add-mapping         Add explicit identity mapping
```

| Subcommand | Arguments and flags |
|---|---|
| `resolve` | `name`, `--provider PROVIDER`, `--format {table,json}`, `--demo` |
| `list` | `--filter FILTER_PATTERN` (glob, e.g. `'payment*'`), `--format {table,json}`, `--demo` |
| `normalize` | `name`, `--verbose`/`-v`, `--format {table,json}` |
| `add-mapping` | `raw_name canonical_name`, `--provider PROVIDER`, `--format {table,json}` |

## normalize

```bash
nthlayer identity normalize checkout-api-prod -v
```

```
Step 1: Remove environment suffixes
  checkout-api-prod -> checkout-api

Step 2: Remove common type suffixes
  checkout-api -> checkout

Result: checkout
```

The name is lowercased, then these rules apply in order: remove an environment suffix (`prod`, `production`, `staging`, `stage`, `dev`, `development`, `qa`, `uat`, `test`), a version suffix (`-v2`), a Java package prefix (`com.acme.`), a type suffix (`service`, `svc`, `api`, `srv`, `app`) and a type prefix. Dots and underscores become hyphens. So `payment-service-prod` normalizes to `payment`.

## resolve, list, add-mapping without `--demo`

```bash
nthlayer identity resolve checkout-api
```

```
No identity match found

Normalized form: checkout
```

Exit code `1`. `nthlayer identity list` prints `No identities registered`. `nthlayer identity add-mapping checkout checkout-api` prints `Added mapping: checkout -> checkout-api` and `Note: Mapping is in-memory only for this session`; the next command does not see it.

## With `--demo`

`--demo` loads four sample services (`payment-api`, `search-api`, `notification`, `user-service`):

```bash
nthlayer identity resolve payment-svc --demo
```

```
Match Type: normalized
Confidence: 85%

Canonical: payment-api
Source: declared

Aliases:
  - pay-svc
  ...
External IDs:
  backstage: component:default/payment-api
  ...
```

## Exit codes

| Subcommand | 0 | 1 | 2 |
|---|---|---|---|
| `resolve` | Match found | No match | |
| `list`, `normalize`, `add-mapping` | Always | | |
| no subcommand | | | Yes |

## Limits

- No data source: the resolver is empty outside `--demo`, and nothing reads a mappings file.
- `add-mapping` is not saved.

## Sources

- nthlayer-generate 5.0.14: `nthlayer identity --help` and `--help` for each subcommand; `resolve checkout-api`, `list`, `normalize checkout-api-prod -v`, `normalize payment-service-prod`, `add-mapping checkout checkout-api`, `resolve payment-svc --demo`, `list --demo`
- nthlayer-generate: `src/nthlayer_generate/cli/identity.py:150-189` (resolve: empty `IdentityResolver()` outside demo, exit codes), `:244-280` (list), `:325-365` (normalize), `:396-446` (add-mapping, in-memory only), `:452-551` (flags), `:554-586` (dispatch, no subcommand returns 2)
- nthlayer-common: `src/nthlayer_common/identity/normalizer.py:24-50` (rules), `:53-93` (lowercase, separators)
