"""The docs site's stylesheets and the files they load exist (opensrm-wwfc.3).

`mkdocs build --strict` does not check either: an extra_css entry naming a
missing file, or a url() in it naming a missing font, still builds clean (seen
in the opensrm-9zcq gate). So: every extra_css entry in mkdocs.yml is a file
under docs_dir, and every url() in a local stylesheet resolves, relative to
the stylesheet as a browser resolves it, to a file under docs_dir. The diagram
pages Archify generates are also checked for its update notice.

    uv run --no-project --with pytest --with pyyaml pytest -q test/test_docs_site_assets.py
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]


class _Loader(yaml.SafeLoader):
    """mkdocs.yml uses !!python/name tags; their values do not matter here."""


_Loader.add_multi_constructor("tag:yaml.org,2002:python/", lambda loader, suffix, node: None)

CONFIG = yaml.load((REPO / "mkdocs.yml").read_text(), Loader=_Loader)
DOCS = REPO / CONFIG["docs_dir"]
LOCAL_CSS = [c for c in CONFIG.get("extra_css", []) if "://" not in c]
# Guard the parametrize below: an empty list would collect no case and pass.
assert LOCAL_CSS, "mkdocs.yml has no local extra_css"


def css_urls(text: str) -> list[str]:
    """The targets of url(...) in a stylesheet, quotes removed."""
    out = []
    for chunk in text.split("url(")[1:]:
        target = chunk.split(")", 1)[0].strip().strip("'\"")
        out.append(target)
    return out


@pytest.mark.parametrize("css", LOCAL_CSS)
def test_each_stylesheet_exists_and_its_urls_resolve(css):
    sheet = DOCS / css
    assert sheet.is_file(), f"extra_css {css} is not a file under {DOCS.name}/"
    urls = [u for u in css_urls(sheet.read_text()) if not u.startswith(("data:", "http:", "https:", "#"))]
    assert urls, f"{css} loads no local file (the fonts are expected)"
    for url in urls:
        target = (sheet.parent / url).resolve()
        assert target.is_relative_to(DOCS.resolve()), f"{css}: {url} leaves {DOCS.name}/"
        assert target.is_file(), f"{css}: {url} does not exist"


def test_no_published_diagram_advertises_a_new_archify():
    """Archify puts a notice in the page when it knows of a newer release. The
    command in docs/architecture-sources/README.md turns it off [opensrm-qbcjd]."""
    pages = sorted((DOCS / "architecture").glob("*.html"))
    assert len(pages) > 1, "no diagram pages found"
    assert [page.name for page in pages if "archify-update-notice" in page.read_text()] == []


def test_css_urls_reads_quoted_and_unquoted_targets():
    text = "a{src:url('x/a.woff2') format('woff2')} b{background:url(b.png)} c{src:url(\"c.svg\")}"
    assert css_urls(text) == ["x/a.woff2", "b.png", "c.svg"]
