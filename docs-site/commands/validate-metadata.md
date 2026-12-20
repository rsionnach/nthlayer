# nthlayer validate-metadata

`nthlayer validate-metadata` (from nthlayer-generate) checks Prometheus alert rules for the labels, annotations and runbook URLs that routing and on-call depend on. Point it at the `alerts.yaml` that `nthlayer apply` writes, or at a directory (every `*.yaml` and `*.yml` under it). It reads rule files, not manifests, so it works the same for any manifest format.

## Usage

```
usage: nthlayer validate-metadata [-h] [--strict] [--check-urls]
                                  [--use-promruval] [--verbose]
                                  file_path

positional arguments:
  file_path        Path to alerts YAML file or directory

options:
  -h, --help       show this help message and exit
  --strict         Use strict validation (requires runbook_url, team, service)
  --check-urls     Check if runbook URLs are accessible (makes HTTP requests)
  --use-promruval  Also run promruval if available
  --verbose, -v    Show detailed output with suggestions
```

## What it checks

| Check (class) | Default | `--strict` |
|---|---|---|
| Required labels (`HasRequiredLabels`) | `severity` | `severity`, `team`, `service` |
| Required annotations (`HasRequiredAnnotations`) | `summary`, `description` | `summary`, `description`, `runbook_url` |
| `severity` is one of `critical`, `warning`, `info`, `page`, `ticket` (`ValidSeverityLevel`) | yes | yes |
| No empty labels or annotations (`NoEmptyLabels`, `NoEmptyAnnotations`) | yes | yes |
| `runbook_url` is a valid URL (`ValidRunbookUrl`); with `--check-urls`, also reachable | no | yes |
| Range selectors no longer than `15d` (`RangeQueryMaxDuration`) | no | yes |
| `for` between `0s` and `1h` (`AlertForDuration`) | no | yes |

`--use-promruval` adds promruval's findings when the `promruval` binary is installed, and is ignored otherwise.

## Examples

Default mode on the alerts generated for `examples/refund-approver.yaml`:

```bash
nthlayer validate-metadata generated/refund-approver/alerts.yaml
```

```
Files to validate: 1
Mode: default

✓ alerts.yaml

Rules checked: 4
✓ All rules passed validation
```

Strict mode on the same file, with `-v`:

```bash
nthlayer validate-metadata --strict -v generated/refund-approver/alerts.yaml
```

```
Files to validate: 1
Mode: strict

✗ alerts.yaml
  ✗  (SLONotEvaluable) Missing required annotation: runbook_url
      → Add 'runbook_url' annotation to the rule
  ...

Rules checked: 4
✗ 4 errors, 0 warnings
```

Exit code `2`: the `SLONotEvaluable` alerts that generate writes carry no `runbook_url`, so `--strict` fails on generate's own output (opensrm-riz4). The `checkout-api` output fails the same way on its 2 rules.

## Exit codes

| Code | When |
|---|---|
| 0 | No errors or warnings |
| 1 | Warnings only |
| 2 | At least one error, the path does not exist, or a directory holds no YAML |

## Programmatic use

The validators are in `nthlayer_generate.validation.metadata`; `MetadataValidator.default()` and `MetadataValidator.strict(check_urls=...)` build the two sets above.

## Limits

- `--strict` fails on generated `SLONotEvaluable` alerts until they carry a `runbook_url` (opensrm-riz4).

## See also

- [Validation overview](../validate/index.md)
- [PromQL linting](../validate/linting.md)

## Sources

- nthlayer-generate 5.0.14: `nthlayer validate-metadata --help`; default and `--strict` runs on the generated `alerts.yaml` for `docs-site/examples/checkout-api.yaml` and `refund-approver.yaml`
- nthlayer-generate: `src/nthlayer_generate/cli/validate_metadata.py:47-60` (missing path, directory glob, no YAML), `:86-90` (promruval only if available), `:107-115` (exit codes), `:143-173` (flags)
- nthlayer-generate: `src/nthlayer_generate/validation/metadata.py:103-480` (validator classes), `:193` (valid severities), `:527-550` (default and strict sets)
- opensrm beads: opensrm-riz4
