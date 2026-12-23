"""The meta-package README states the versions the pyproject installs
(opensrm-1yk3).

The README tells users which major of each tier `pip install nthlayer`
installs, and its newest "Upgrading to" section names the meta release that
changed it and the pin that keeps the old majors. Nothing else reads those
lines, so a range raised without them (or the reverse) went unnoticed. The
truth is meta-package/pyproject.toml's ranges (a range's major is its
ceiling minus one, opensrm-z1kq) and .release-please-manifest.json's version.
Standard library only, so it runs on 3.9 as ci.yml does.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = ROOT / "meta-package" / "pyproject.toml"
README = ROOT / "meta-package" / "README.md"
MANIFEST = ROOT / ".release-please-manifest.json"
TIERS = ("core", "workers", "bench", "generate")
HEADING = "## ⚠️ Upgrading to "


def _dependencies() -> list[str]:
    """The strings in pyproject's ``dependencies = [...]`` list."""
    lines = PYPROJECT.read_text().splitlines()
    start = lines.index("dependencies = [")
    deps = []
    for line in lines[start + 1:]:
        if line.strip() == "]":
            return deps
        deps.append(line.strip().rstrip(",").strip('"'))
    raise AssertionError("dependencies list never closes")


def _majors() -> dict[str, int]:
    """Tier to the major its range installs: the ceiling's major minus one."""
    majors = {}
    for dep in _dependencies():
        name, _, spec = dep.partition(">=")
        ceiling = spec.split(",<", 1)[1]
        majors[name.removeprefix("nthlayer-")] = int(ceiling.split(".")[0]) - 1
    return majors


def test_ranges_are_read():
    majors = _majors()
    assert sorted(majors) == sorted(TIERS), majors
    assert all(m >= 1 for m in majors.values()), majors


def test_readme_names_the_major_each_range_installs():
    majors = _majors()
    stated = ", ".join(f"{t} {majors[t]}.x" for t in TIERS)
    assert f"({stated})" in README.read_text(), stated


def _newest_upgrade() -> tuple[int, list[str]]:
    """The newest "Upgrading to N.0.0" section: N and its lines."""
    lines = README.read_text().splitlines()
    heads = [i for i, line in enumerate(lines) if line.startswith(HEADING)]
    assert heads, "no Upgrading section"
    first = heads[0]
    version = lines[first][len(HEADING):].split(":", 1)[0]
    end = heads[1] if len(heads) > 1 else len(lines)
    return int(version.split(".")[0]), lines[first:end]


def test_newest_upgrade_is_the_current_or_next_meta_major():
    # Released, it is the manifest's major; awaiting release-please's PR
    # after a breaking change, the next one.
    released = int(json.loads(MANIFEST.read_text())["meta-package"].split(".")[0])
    major, _ = _newest_upgrade()
    assert major in (released, released + 1), (major, released)


def test_newest_upgrade_pins_below_itself():
    major, section = _newest_upgrade()
    assert any(f"Pin `nthlayer<{major}`" in line for line in section), section
