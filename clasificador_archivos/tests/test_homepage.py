"""Smoke checks for the static website and its rebranding previews."""
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
PAGES = [REPOSITORY_ROOT / "index.html", *sorted((REPOSITORY_ROOT / "propuestas").glob("*.html"))]


class PageReferences(HTMLParser):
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


def test_static_pages_have_valid_anchors_and_local_files():
    assert len(PAGES) >= 3, "Expected the homepage and two rebranding proposals"
    errors = []
    for page in PAGES:
        parser = PageReferences()
        parser.feed(page.read_text(encoding="utf-8"))

        missing_fragments = sorted(set(parser.fragments) - parser.ids)
        missing_files = sorted(
            path for path in set(parser.local_files)
            if not (page.parent / unquote(path)).resolve().is_file()
        )
        if missing_fragments:
            errors.append(f"{page.relative_to(REPOSITORY_ROOT)} has missing sections: {missing_fragments}")
        if missing_files:
            errors.append(f"{page.relative_to(REPOSITORY_ROOT)} references missing files: {missing_files}")

    assert not errors, "\n".join(errors)
