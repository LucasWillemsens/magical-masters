"""Diff two snapshot_pages.py directories after canonicalizing HTML (sorted attributes and classes, collapsed whitespace)."""
import argparse
import difflib
from html.parser import HTMLParser
from pathlib import Path


class Canonical(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lines = []

    def handle_starttag(self, tag, attrs):
        if args.known:
            attrs = [
                (name, value.replace("/static/1flubeltje.jpg", "/static/MMM/1flubeltje.jpg") if value else value)
                for name, value in attrs
                if not (tag == "img" and name == "draggable") and not (tag == "p" and value == "cardTitle")
            ]
        parts = []
        for name, value in sorted(attrs, key=lambda attr: attr[0]):
            if value is None:
                parts.append(name)
            elif name == "class":
                parts.append(f'class="{" ".join(sorted(value.split()))}"')
            else:
                parts.append(f'{name}="{" ".join(value.split())}"')
        self.lines.append(f"<{tag} {' '.join(parts)}>".replace(" >", ">"))

    def handle_endtag(self, tag):
        self.lines.append(f"</{tag}>")

    def handle_data(self, data):
        text = " ".join(data.split())
        if text:
            self.lines.append(text)


def canonical(path):
    parser = Canonical()
    parser.feed(Path(path).read_text())
    return parser.lines


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("before")
parser.add_argument("after")
parser.add_argument("--known", action="store_true",
                    help="drop the 2026-12-12 refactor's accepted differences: img draggable, p.cardTitle, /static/1flubeltje.jpg path")
args = parser.parse_args()
before, after = Path(args.before), Path(args.after)
for page in sorted(before.glob("*.html")):
    if not (after / page.name).exists():
        print(f"===== {page.name} MISSING")
        continue
    diff = list(difflib.unified_diff(canonical(page), canonical(after / page.name), lineterm="", n=1))
    if diff:
        print(f"===== {page.name}")
        print("\n".join(diff[2:]))
