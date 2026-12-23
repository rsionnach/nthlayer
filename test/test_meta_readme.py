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


def _pin_bullet(section: list[str]) -> str:
    """The "Pin `nthlayer<N>`" bullet, joined to its end (the next bullet,
    blank line or end of section)."""
    at = next(i for i, line in enumerate(section) if "Pin `nthlayer<" in line)
    lines = [section[at]]
    for line in section[at + 1:]:
        if not line.strip() or line.startswith("- "):
            break
        lines.append(line)
    return " ".join(lines)


def test_newest_upgrade_pins_below_itself():
    major, section = _newest_upgrade()
    assert f"Pin `nthlayer<{major}`" in _pin_bullet(section), section


def _named_majors(words: list[str], prefix: str = "") -> dict[str, int]:
    """``<prefix><tier> N.x`` pairs in ``words``, tier to N."""
    found = {}
    for i, word in enumerate(words[:-1]):  # zip(strict=) is 3.10+, CI runs 3.9
        tier = word.removeprefix(prefix)
        nxt = words[i + 1].rstrip(",.)")
        if word.startswith(prefix) and tier in TIERS and nxt.endswith(".x"):
            found[tier] = int(nxt[:-2])
    return found


def _opening(section: list[str]) -> list[str]:
    """A section's first paragraph: the heading, a blank line, then this."""
    opening: list[str] = []
    for line in section[1:]:
        if line.strip():
            opening.append(line)
        elif opening:
            break
    return opening


def _installs(opening: list[str]) -> dict[str, int]:
    """The "nthlayer-<tier> N.x" majors an opening says it now installs."""
    return _named_majors(" ".join(opening).split(), prefix="nthlayer-")


def test_newest_upgrade_names_the_ranges_and_keeps_the_majors_before():
    """A range raised without a new section, or a section naming other
    majors, fails: the newest section's opening paragraph ("now installs
    nthlayer-<tier> N.x") names the ranges' majors, and its pin line keeps
    each of those tiers one major lower."""
    majors = _majors()
    _, section = _newest_upgrade()
    opening = _opening(section)
    installs = _installs(opening)
    assert installs, opening
    assert installs == {t: majors[t] for t in installs}, (installs, majors)
    kept = _named_majors(_pin_bullet(section).split("keeps", 1)[1].split())
    assert kept == {t: majors[t] - 1 for t in installs}, (kept, installs)


def test_newest_upgrade_bullets_name_the_ranges_majors():
    """Each "- **<tier> N:**" bullet in the newest section names its range's major."""
    majors = _majors()
    _, section = _newest_upgrade()
    labels = {}
    for line in section:
        if line.startswith("- **") and line.count("**") >= 2:
            label = line[4:line.index("**", 4)].rstrip(":").split()
            if len(label) == 2 and label[0] in TIERS:
                labels[label[0]] = int(label[1])
    assert labels, section
    assert labels == {t: majors[t] for t in labels}, (labels, majors)
    # Every tier the opening says it now installs has its own bullet.
    assert set(labels) == set(_installs(_opening(section)))
