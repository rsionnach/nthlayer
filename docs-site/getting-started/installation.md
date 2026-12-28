# Installation

NthLayer is several Python packages, one per part of the system. Every one needs Python 3.11 or later. Install only the part you need.

## Start with the compiler

The compiler, nthlayer-generate, turns a manifest into recording rules, alerts and dashboards. It needs nothing deployed, so it is the place to start.

```bash
pip install nthlayer-generate
# or, in its own environment:
pipx install nthlayer-generate
```

It installs two console scripts, `nthlayer` and `nthlayer-generate`. They are the same CLI. Check it:

```bash
nthlayer --version
```

```
nthlayer version 7.2.3
```

Every `nthlayer` command on this site is this package's CLI.

## Install the whole runtime

`pip install nthlayer` installs the meta-package. It has no code of its own: it depends on the four tiers, each within one major version.

| Package | Version range | Console scripts |
|---|---|---|
| nthlayer-generate | `>=5.0.0,<6` | `nthlayer`, `nthlayer-generate` |
| nthlayer-core | `>=4.0.10,<5` | `nthlayer-core` |
| nthlayer-workers | `>=5.0.0,<6` | `nthlayer-workers`, `nthlayer-learn` |
| nthlayer-bench | `>=1.7.17,<2` | `nthlayer-bench` |

```bash
pip install nthlayer
```

You can also install a single tier on its own, for example `pip install nthlayer-core` on the host that runs the API. What each tier does is on the [Runtime](../runtime/index.md) pages and the [architecture hub](../architecture/index.html).

## The override adapter installs separately

The meta-package does not include the override adapter, the sidecar that binds human overrides to their verdicts. Install it where it runs:

```bash
pip install nthlayer-override-adapter
```

Its console script is `nthlayer-override-adapter`. See [Override adapter](../runtime/override-adapter.md).

## Contributing

There is no single repository to install in editable mode. Each package is its own repository with its own `uv`-managed environment and lockfile: clone the one you want to change and follow its `AGENTS.md`. The packages that use nthlayer-common expect it checked out beside them (`../nthlayer-common`).

## Next steps

- [Quick start](quick-start.md): validate, plan and apply an example manifest.
- [Your first service](first-service.md): write a manifest of your own.

## Sources

- nthlayer: `meta-package/pyproject.toml:6-7` (name, version), `:11` (Python), `:44-49` (dependency ranges), `:57-60` (no scripts; scripts come from the tiers)
- nthlayer: `README.md:82-91` (start with the compiler)
- nthlayer-generate: `pyproject.toml:11` (Python), `:125-127` (`nthlayer` and `nthlayer-generate` both run `nthlayer_generate.demo:main`); `src/nthlayer_generate/demo.py:436` (`-V/--version`); version output from `nthlayer --version`, nthlayer-generate 7.2.3, run 2026-12-28
- nthlayer-core: `pyproject.toml:48-49`
- nthlayer-workers: `pyproject.toml:88-90`
- nthlayer-bench: `pyproject.toml:36-37`
- nthlayer-override-adapter: `pyproject.toml:11`, `:37-38`
