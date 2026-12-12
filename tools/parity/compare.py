"""Diff two driver.py output directories page by page, ignoring whitespace between tags."""
import argparse
import difflib
import re
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("dir_a")
parser.add_argument("dir_b")
args = parser.parse_args()
dir_a, dir_b = Path(args.dir_a), Path(args.dir_b)


def tokens(text):
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s*(<|>)\s*", r"\1", text)
    return [token for token in re.split(r"(?=<)", text) if token.strip()]


names = sorted({page.name for page in dir_a.iterdir()} | {page.name for page in dir_b.iterdir()})
same = 0
for name in names:
    page_a, page_b = dir_a / name, dir_b / name
    if not page_a.exists() or not page_b.exists():
        print(f"### {name}: only in {dir_a.name if page_a.exists() else dir_b.name}")
        continue
    tokens_a, tokens_b = tokens(page_a.read_text()), tokens(page_b.read_text())
    if tokens_a == tokens_b:
        same += 1
        continue
    print(f"### {name}")
    for line in difflib.unified_diff(tokens_a, tokens_b, lineterm="", n=0):
        if not line.startswith(("---", "+++", "@@")):
            print("   ", line[:220])
print("identical after whitespace normalization:", same, "of", len(names))
