# Architecture diagram sources

Archify sources for the diagrams published at
https://rsionnach.github.io/nthlayer/architecture/ (`docs-site/architecture/`).
Edit these, not the generated HTML.

| Source | Published page |
|---|---|
| `system-map.architecture.json` | `system-map.html` (and `system-map-dark.svg`) |
| `manifest-to-outputs.dataflow.json` | `manifest-to-outputs.html` |
| `inside-workers.architecture.json` | `inside-workers.html` |
| `verdict-lifecycle.lifecycle.json` | `verdict-lifecycle.html` |
| `breach-to-incident.sequence.json` | `breach-to-incident.html` |

To regenerate one (Archify installed at `~/.claude/skills/archify`), from this
directory:

```bash
A=~/.claude/skills/archify/bin
export ARCHIFY_UPDATE_NOTICE_DISABLED=1   # or a newer Archify is advertised on the page
node $A/archify.mjs finalize <type> <name>.<type>.json /tmp/arch/<name>.html --quality showcase --json
cp /tmp/arch/<name>.html ../../docs-site/architecture/
# system map only: refresh the static image the hub embeds
rm ../../docs-site/architecture/system-map-dark.svg
node $A/export-svg.mjs ../../docs-site/architecture/system-map.html ../../docs-site/architecture/system-map-dark.svg dark
```

Every claim in a node's `explanation` names its source file. Check those
against the code when you change a diagram: the pages describe how NthLayer
actually works, not how it is pitched. Diagrams link to each other by
same-directory `.html` names (`drilldowns`, `meta.parentHref`), so keep the
published filenames stable.
