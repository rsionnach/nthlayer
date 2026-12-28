# nthlayer validate-spec

!!! warning "Legacy format only: it does not check srm/v2 manifests"
    `validate-spec` reads only the legacy flat format (top-level `service:` and `resources:`). Given an srm/v2 manifest, or a directory with no legacy file in it, it says so and exits `2`. For srm/v2, use `nthlayer validate` instead (see [Validation overview](../validate/index.md)).

`nthlayer validate-spec` (from nthlayer-generate) evaluates a service file, or every legacy file under a directory, against policies. If the `conftest` binary is on `PATH`, it runs `conftest test <file> --policy <dir> --output json --all-namespaces` with Rego. Otherwise it falls back to checks written in Python, which read the same shape.

## Usage

```
usage: nthlayer validate-spec [-h] [--policy-dir POLICY_DIR] [--verbose]
                              file_path

positional arguments:
  file_path             Path to service.yaml file or directory

options:
  -h, --help            show this help message and exit
  --policy-dir POLICY_DIR
                        Custom policy directory (default: the policies shipped
                        with nthlayer)
  --verbose, -v         Show detailed output
```

Without `--policy-dir` it uses the three Rego files the package ships (`service.rego`, `slo.rego`, `dependencies.rego`), which read `input.service` and `input.resources`. A `--policy-dir` that does not exist is an error.

## Example

An srm/v2 manifest, with no conftest installed:

```bash
nthlayer validate-spec examples/refund-approver.yaml
```

```
Validator: native (install conftest for full OPA support)

✗ No legacy service spec (top-level service: and resources:) in examples/refund-approver.yaml
  validate-spec checks the legacy shape only; for an OpenSRM manifest run: nthlayer validate <file>
```

Exit code `2`. A directory of srm/v2 manifests gives the same message and code.

## Exit codes

| Code | When |
|---|---|
| 0 | No errors or warnings |
| 1 | Warnings only |
| 2 | At least one error, no legacy file to check, or the path or `--policy-dir` does not exist |

## Limits

- Legacy format only. Your own v2-aware Rego cannot be used through it either: srm/v2 files never reach conftest. Run `conftest test` on them directly.
- In a directory that mixes formats, the srm/v2 files are left out without a message.

## Sources

- nthlayer-generate 7.2.3, run 2026-12-28: `nthlayer validate-spec --help`; run on `docs-site/examples/refund-approver.yaml`, `checkout-api.yaml` (`-v`), a directory of both, a legacy file and a missing path, with no conftest on `PATH`
- nthlayer-generate 7.2.3: `src/nthlayer_generate/cli/validate_spec.py:47-52` (`--policy-dir` must exist), `:56-77` (legacy files only; none is exit 2), `:96-104` (exit codes), `:107-119` (what counts as legacy), `:149-166` (flags)
- nthlayer-generate 7.2.3: `src/nthlayer_generate/validation/conftest.py:64-71` (shipped policies), `:97-100` (conftest or native), `:107-116` (conftest command), `:219-311` (native checks); `src/nthlayer_generate/validation/policies/` (the three Rego files, in the installed wheel)
