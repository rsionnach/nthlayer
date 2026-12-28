# PromQL linting

nthlayer-generate does not lint PromQL itself. It runs [pint](https://cloudflare.github.io/pint/), Cloudflare's Prometheus rule linter, over the alert rules it generates, and turns pint's findings into an exit code. Which checks run, and how they are configured, is pint's business: see the pint documentation.

There are two ways in.

## `nthlayer lint`

```
usage: nthlayer lint [-h] [--config CONFIG] [-v] file_path

positional arguments:
  file_path        Path to alerts YAML file or directory

options:
  -h, --help       show this help message and exit
  --config CONFIG  Path to .pint.hcl configuration file
  -v, --verbose    Show detailed output
```

```bash
nthlayer lint generated/checkout-api/alerts.yaml
```

It runs `pint lint [--config <file>] <file>` on the file, or on every `.yaml` and `.yml` file under a directory. pint findings of severity Bug or Fatal count as errors; Warning and Information do not fail the run. Without pint on `PATH`:

```
✗ pint is not installed

Install pint:
  brew install cloudflare/cloudflare/pint
  # or download from https://github.com/cloudflare/pint/releases
```

| Exit code | When |
|---|---|
| 0 | No errors in any file |
| 1 | An error in at least one file; pint is not installed; the path or `--config` file does not exist; or the directory has no YAML files |

## `nthlayer apply --lint`

```bash
nthlayer apply examples/checkout-api.yaml --output-dir generated/checkout-api --lint
```

After generating, it lints `<output-dir>/alerts.yaml` with pint and returns `1` if pint reports an error. It does not lint `recording-rules.yaml`, and it passes no `--config`. Without pint it exits `1`; the files are still written:

```
Applied 21 resources in 0.0s → generated/checkout-api/


  ✗ --lint: pint is not installed, so the alerts were not linted
    Install: brew install cloudflare/cloudflare/pint
    Or download from: https://github.com/cloudflare/pint/releases
```

So in CI install pint on the runner. Linting is opt-in: there is no `--no-lint`.

## In CI and pre-commit

`nthlayer lint generated/` checks every YAML file below `generated/`, Sloth specs included, which are not Prometheus rules. To lint only the alerts, name the files. A pre-commit hook:

```yaml
# .pre-commit-config.yaml
repos:
  - repo: local
    hooks:
      - id: nthlayer-lint
        name: pint via nthlayer
        entry: bash -c 'for f in generated/*/alerts.yaml; do nthlayer lint "$f" || exit 1; done'
        language: system
        pass_filenames: false
        files: ^generated/.*alerts\.yaml$
```

Install pint from its [releases page](https://github.com/cloudflare/pint/releases) (release assets are versioned, for example `pint-0.91.0-linux-amd64.tar.gz`) or with `brew install cloudflare/cloudflare/pint`.

## Limits

- nthlayer passes no Prometheus URL to pint (it does not read `PROMETHEUS_URL` for linting).

## See also

- [Validation overview](index.md)
- [nthlayer apply](../commands/apply.md)
- [pint documentation](https://cloudflare.github.io/pint/)

## Sources

- nthlayer-generate 7.2.3, run 2026-12-28: `nthlayer lint --help`, `nthlayer apply --help`; `nthlayer lint` on the generated `alerts.yaml` and `nthlayer apply docs-site/examples/checkout-api.yaml --lint`, both without pint on `PATH`
- nthlayer-generate: `src/nthlayer_generate/cli/lint.py:28-36` (pint missing returns 1), `:38-53` (missing config, empty directory), `:83` (exit code)
- nthlayer-generate: `src/nthlayer_generate/cli/apply.py:227-231`, `:244-291` (`--lint`: `alerts.yaml` only, `PintLinter()` with no config, pint missing or errors return 1)
- nthlayer-generate: `src/nthlayer_generate/validation/promql.py:31-45` (severity mapping), `:185-190` (`pint lint` command), `:309-317` (files under a directory)
- nthlayer-generate: `src/nthlayer_generate/demo.py:508-512` (`--lint`), `:644-647` (`lint` parser)
- `gh release view -R cloudflare/pint` (v0.91.0 asset names)
