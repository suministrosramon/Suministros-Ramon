"""Smoke checks for the static GitHub Pages homepage."""
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


class HomepageReferences(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.fragments = []
        self.local_files = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get("id"):
            self.ids.add(attrs["id"])
        if tag == "a" and attrs.get("href"):
            href = attrs["href"]
            parsed = urlsplit(href)
            if href.startswith("#") and parsed.fragment:
                self.fragments.append(parsed.fragment)
            elif not parsed.scheme and not parsed.netloc and parsed.path:
                self.local_files.append(parsed.path)
        if attrs.get("src"):
            parsed = urlsplit(attrs["src"])
            if not parsed.scheme and not parsed.netloc and parsed.path:
                self.local_files.append(parsed.path)


def test_homepage_links_and_local_assets_exist():
    homepage = REPOSITORY_ROOT / "index.html"
    parser = HomepageReferences()
    parser.feed(homepage.read_text(encoding="utf-8"))

    missing_fragments = sorted(set(parser.fragments) - parser.ids)
    missing_files = sorted(
        path for path in set(parser.local_files)
        if not (REPOSITORY_ROOT / unquote(path.lstrip("/"))).is_file()
    )

    assert not missing_fragments, f"Homepage links point to missing sections: {missing_fragments}"
    assert not missing_files, f"Homepage references missing local files: {missing_files}"
