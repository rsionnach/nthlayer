"""The meta-package's release tag, as release-please will build it (opensrm-j6ou).

release-please-config.json set tag-separator "-v" together with
include-v-in-tag true, so release-please tagged meta-vv1.0.1 .. meta-vv1.0.3.
release-please's own tag parser cannot read those tags back, so it found the
previous release only by rebuilding the expected tag from the config. The
config now uses tag-separator "-", which gives meta-v<version>.

The reference behaviour below is copied from release-please 17.11.2 (the
version googleapis/release-please-action@v4 resolves, ^17.3.0), not from this
repo's config:

- build/src/util/tag-name.js, TAG_PATTERN and TagName.toString;
- build/src/manifest.js, per-package options override the top-level ones
  (``pathConfig.X ?? defaultConfig.X``), and ``last-release-sha`` is read from
  the top level only (``lastReleaseSha: config['last-release-sha']``).

Fixture tag names are the repo's real release tags (git ls-remote, 2026-11-30).
"""

import fnmatch
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# The commit the meta-vv1.0.3 tag targets (git ls-remote nthlayer-remote
# refs/tags/meta-vv1.0.3, 2026-11-30): the merge of PR #181, "release meta
# 1.0.3". Pinned rather than read from git, because CI checkouts fetch no tags.
META_VV_1_0_3_COMMIT = "7d5250050aee0cde936d27b2bd7d79f2bbe9e1cb"

# release-please 17.11.2, build/src/util/tag-name.js, verbatim.
TAG_PATTERN = re.compile(
    r"^((?P<component>.*)(?P<separator>[^a-zA-Z0-9]))?(?P<v>v)?"
    r"(?P<version>\d+\.\d+\.\d+.*)$"
)


def parse_tag(tag):
    """TagName.parse: (component, version), or None when it cannot parse."""
    match = TAG_PATTERN.match(tag)
    if match is None:
        return None
    return match.group("component"), match.group("version")


def build_tag(component, version, separator, include_v):
    """TagName.toString for a tag that carries a component."""
    return component + separator + ("v" if include_v else "") + version


def load_json(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def next_tag():
    """(tag, manifest version): the tag release-please builds for that version."""
    config = load_json("release-please-config.json")
    manifest = load_json(".release-please-manifest.json")
    package = config["packages"]["meta-package"]

    def option(key, default):
        return package.get(key, config.get(key, default))

    # release-please's defaults: separator '-', include-v-in-tag true.
    return build_tag(
        package["component"],
        manifest["meta-package"],
        option("tag-separator", "-"),
        option("include-v-in-tag", True),
    ), manifest["meta-package"]


def release_workflow_tag_filters():
    """The tag patterns under on.push.tags in release.yml."""
    filters = []
    in_tags = False
    for line in (ROOT / ".github/workflows/release.yml").read_text(
        encoding="utf-8"
    ).splitlines():
        stripped = line.strip()
        if stripped == "tags:":
            in_tags = True
            continue
        if in_tags:
            if not stripped.startswith("- "):
                break
            filters.append(stripped[2:].strip().strip("'\""))
    return filters


@pytest.mark.parametrize(
    "tag, expected",
    [
        ("meta-v1.0.0", ("meta", "1.0.0")),
        ("meta-vv1.0.3", None),
    ],
    ids=["meta-v-parses", "meta-vv-does-not-parse"],
)
def test_reference_parser_on_real_tags(tag, expected):
    # Pins the copied parser to the behaviour the bead depends on: release-please
    # reads meta-v<version> and cannot read meta-vv<version>.
    assert parse_tag(tag) == expected


def test_next_tag_reads_back_as_the_meta_release():
    tag, version = next_tag()
    assert parse_tag(tag) == ("meta", version), tag


def test_next_tag_triggers_the_release_workflow():
    tag, _ = next_tag()
    filters = release_workflow_tag_filters()
    assert filters, "release.yml declares no push tag filter"
    assert any(fnmatch.fnmatchcase(tag, pattern) for pattern in filters), (
        tag,
        filters,
    )


def test_last_release_sha_bridges_from_the_last_meta_vv_release():
    # No meta-v1.0.3 tag exists (and must not be pushed: release.yml publishes
    # on any meta-v* tag), so release-please finds no previous release and walks
    # commits until it meets last-release-sha (manifest.js). A short or mistyped
    # SHA never matches, and the next changelog would span the whole history.
    # Another real release commit would also match, and the 1.0.4 changelog
    # would silently repeat or drop a release's commits, so the SHA is pinned to
    # the one the meta-vv1.0.3 tag targets. opensrm-j7uw removes this key, this
    # test and test_commit_search_reaches_the_bridge after the next meta release.
    sha = load_json("release-please-config.json").get("last-release-sha")
    assert sha is not None, "last-release-sha missing: the meta-vv bridge is gone"
    assert sha == META_VV_1_0_3_COMMIT, sha


def test_commit_search_reaches_the_bridge():
    # release-please walks main's history (every ancestor, not first-parent) for
    # at most commit-search-depth commits (default 500, manifest.js) and stops at
    # last-release-sha only if it gets there. 342 commits separated the bridge
    # from main on 2026-11-30, so the default would expire before 1.0.4 ships
    # and silently drop the oldest commits from its changelog. Removed with
    # last-release-sha (opensrm-j7uw).
    config = load_json("release-please-config.json")
    assert "last-release-sha" in config
    assert config.get("commit-search-depth", 500) >= 1500, config.get(
        "commit-search-depth"
    )
