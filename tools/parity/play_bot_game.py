"""Play an anonymous demo game over HTTP (draw + end turn each turn) until the result page, asserting every response."""
import argparse
import re
import sys

import requests

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("base", nargs="?", default="http://127.0.0.1:8765", help="running server (default: %(default)s)")
parser.add_argument("--max-turns", type=int, default=300)
args = parser.parse_args()
base = args.base.rstrip("/")
session = requests.Session()
session.get(base + "/MMM/title/")


def post(url, data):
    data = {**data, "csrfmiddlewaretoken": session.cookies.get("csrftoken")}
    return session.post(base + url, data=data, headers={"Referer": base + url}, allow_redirects=False)


response = post("/MMM/play/", {})
board = response.headers["Location"]
print("play ->", response.status_code, board)
action = board + "action/"
first = session.get(base + board, allow_redirects=False)
if first.status_code == 302:
    print("challenge page", first.headers["Location"])
    assert session.get(base + first.headers["Location"]).status_code == 200
    response = post(first.headers["Location"] + "confirm", {})
    print("confirm ->", response.status_code, response.headers["Location"])
for turn in range(args.max_turns):
    page = session.get(base + board, allow_redirects=False)
    if page.status_code == 302:
        print("turn", turn, "redirect", page.headers["Location"])
        break
    assert page.status_code == 200, page.status_code
    for name in ("draw", "end_turn"):
        response = post(action, {"action": name})
        assert response.status_code == 200, (name, response.status_code)
    enemy = session.get(base + board, allow_redirects=False)
    assert enemy.status_code == 200, enemy.status_code
    assert 'data-phase="enemy"' in enemy.text
else:
    sys.exit(f"no result after {args.max_turns} turns")
result = session.get(base + page.headers["Location"])
print("result", result.status_code, re.search(r"<title>(.*?)</title>", result.text).group(1), "winners" in result.text or "losers" in result.text)
