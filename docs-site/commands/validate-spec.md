# nthlayer validate-spec

!!! warning "Legacy format only: it does not check srm/v2 manifests"
    In nthlayer-generate 5.0.14, `validate-spec` understands only the legacy flat format (top-level `service:` and `resources:`). Given an srm/v2 manifest it fails with `service section is required`; given a directory of srm/v2 manifests it finds no files, checks nothing and exits `0`. Filed as opensrm-0rnn. For srm/v2, use `nthlayer validate` instead (see [Validation overview](../validate/index.md)).

`nthlayer validate-spec` (from nthlayer-generate) evaluates a service file, or every matching file in a directory, against policies. If the `conftest` binary is on `PATH` and the policy directory exists, it runs `conftest test <file> --policy <dir> --output json --all-namespaces` with your Rego. Otherwise it falls back to checks written in Python, which read the legacy shape.

## Usage

```
usage: nthlayer validate-spec [-h] [--policy-dir POLICY_DIR] [--verbose]
                              file_path

positional arguments:
  file_path             Path to service.yaml file or directory

options:
  -h, --help            show this help message and exit
  --policy-dir POLICY_DIR
                        Custom policy directory (default: policies/)
  --verbose, -v         Show detailed output
```

Without `--policy-dir` it looks for a `policies/` directory relative to the current directory. The installed package ships no policies (opensrm-ekx5): the three Rego files (`service.rego`, `slo.rego`, `dependencies.rego`) are in the nthlayer-generate source repository only, and they too read `input.service` and `input.resources`.

## Examples

A single srm/v2 manifest, with no conftest installed:

```bash
nthlayer validate-spec examples/refund-approver.yaml
```

```
Validator: native (install conftest for full OPA support)

Files to validate: 1

✗ refund-approver.yaml
  ✗  (service.required) service section is required
  ✗  (resources.required) resources section is required

✗ 2 errors, 0 warnings
```

Exit code `2`. A directory holding `checkout-api.yaml` and `refund-approver.yaml`:

```bash
nthlayer validate-spec examples/
```

```
Validator: native (install conftest for full OPA support)

⚠ No service spec files found
```

Exit code `0`. In directory mode it keeps only files whose text contains both `service:` and `resources:`, so srm/v2 files are skipped without a message.

## Exit codes

| Code | When |
|---|---|
| 0 | No errors or warnings, or no files matched |
| 1 | Warnings only |
| 2 | At least one error, or the path does not exist |

## Limits

- Legacy format only, and a v2 directory passes vacuously (opensrm-0rnn).
- No policies in the installed package; pass `--policy-dir` or keep a `policies/` directory in the working directory.
- With conftest and your own v2-aware Rego, a single file is evaluated as given, but directory mode still filters out v2 files.

## Sources

- nthlayer-generate 5.0.14: `nthlayer validate-spec --help`; run on `docs-site/examples/refund-approver.yaml`, `checkout-api.yaml` (`-v`) and a directory of both, with no conftest on `PATH`
- nthlayer-generate: `src/nthlayer_generate/cli/validate_spec.py:52-66` (directory filter, `No service spec files found` returns 0), `:88-96` (exit codes), `:128-145` (flags)
- nthlayer-generate: `src/nthlayer_generate/validation/conftest.py:63-74` (policy directory search), `:100-103` (conftest or native), `:110-119` (conftest command), `:208-300` (native checks: `service.required`, `resources.required`)
- nthlayer-generate: `policies/service.rego:13-16` (`input.service` required); the installed 5.0.14 wheel has no `.rego` files
- opensrm beads: opensrm-0rnn
