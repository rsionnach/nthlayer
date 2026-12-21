# Environments

!!! warning "Environment overlays do not apply to srm/v2 manifests"
    In nthlayer-generate 5.0.14, `--env` overlays are applied only to the legacy flat format (top-level `service:` and `resources:`). For an srm/v2 manifest the environment name is recorded and nothing is merged, so `nthlayer apply --env prod` and `nthlayer apply` produce the same output. The three commands on this page still run against a v2 manifest, but they only list files and report the unchanged manifest.

nthlayer-generate has three commands for environment overlay files: `list-environments`, `diff-envs` and `validate-env`. They look for overlays at `environments/<service>-<env>.yaml`, `environments/<env>.yaml` and `.nthlayer/environments/<service>-<env>.yaml` next to the manifest.

## Usage

```
usage: nthlayer list-environments [-h] [--service SERVICE_FILE]
                                  [--directory DIRECTORY]

usage: nthlayer diff-envs [-h] [--show-all] service_file env1 env2

usage: nthlayer validate-env [-h] [--service SERVICE_FILE]
                             [--directory DIRECTORY] [--strict]
                             environment
```

`validate-env --strict` treats warnings as errors; `diff-envs --show-all` lists every field, not just the differences.

## What happens with an srm/v2 manifest

With `examples/checkout-api.yaml` and an `environments/prod.yaml` that sets `service: {tier: low}`:

```bash
nthlayer diff-envs checkout-api.yaml dev prod
```

```
Service: checkout-api.yaml
Comparing: dev vs prod

Service Configuration:

  ✓ All fields are identical

Resources:

  ✓ All resources are identical

Summary: Configurations are identical
```

The overlay was found and ignored. `validate-env prod --service checkout-api.yaml` reports `✓ Successfully merged with checkout-api.yaml` and `Result: tier=critical, 2 SLO(s), 2 dependency(ies)`: the tier is still the manifest's own.

To vary SLOs or thresholds between environments with srm/v2, keep a separate manifest per environment.

Running `nthlayer apply checkout-api.yaml --env prod` with that overlay in place wrote the same files as without `--env`, apart from the `generatedAt` timestamp in `backstage.json`.

## Exit codes

All three return `0` on success and `1` on an error (manifest or overlay that does not load, environment not found).

## Limits

- Overlays apply to the legacy format only, and the overlay merges only its `service:` and `resources:` keys.
- All three print the `NthLayer: List Environments` banner twice (the examples above leave it out).

## Sources

- nthlayer-generate 5.0.14: `--help` for `list-environments`, `diff-envs`, `validate-env`; each run on a copy of `docs-site/examples/checkout-api.yaml` with an `environments/prod.yaml` overlay; `apply` with and without `--env prod`, outputs compared with `diff -r`
- nthlayer-generate: `src/nthlayer_generate/demo.py:658-685` (parsers); `src/nthlayer_generate/cli/environments.py:30-155` (list), `:158-259` (diff); the banner is printed twice at `:40-42`, `:170-172`, `:279-281`, `:262-454` (validate-env)
- nthlayer-common: `src/nthlayer_common/manifest/parser/loader.py:139-145` (overlay for the legacy format only; overlay paths), `:239-262` (v2 branch applies no overlay; legacy branch does); `src/nthlayer_common/manifest/parser/legacy.py:104-120`, `:175-184` (overlay merges `service` and `resources` only)
