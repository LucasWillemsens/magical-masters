"""Differential parity driver: renders the parity checklist of one app into out_dir/NNN-label.html.

Drives the pages in-process through django.test.Client against db_copy (which it mutates),
seeding `random` identically before every request so two apps given equal DB copies are comparable.
"""
import argparse
import json
import os
import random
import re
import sys
import traceback
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("app_dir", help="checkout whose manage.py/mysite to drive")
parser.add_argument("db_copy", help="sqlite copy of the production DB; it is written to")
parser.add_argument("out_dir", help="directory receiving the rendered pages")
parser.add_argument("--scratch", default=os.environ.get("PARITY_SCRATCH", "/tmp/opencode/parity"),
                    help="holds the empty working repo and HOME the dashboard sees (default: %(default)s)")
parser.add_argument("--admin-email", default=os.environ.get("PARITY_ADMIN_EMAIL", "paintedpillars@gmail.com"),
                    help="account force-logged-in for the admin pages (default: %(default)s)")
args = parser.parse_args()
app_dir = str(Path(args.app_dir).resolve())
os.chdir(app_dir)
sys.path.insert(0, app_dir)
os.environ["DJANGO_SETTINGS_MODULE"] = "mysite.settings"
os.environ["MMM_DB_PATH"] = str(Path(args.db_copy).resolve())
os.environ["MMM_DASHBOARD"] = "1"
os.environ["MMM_WORKING_REPO"] = str(Path(args.scratch, "empty-working-repo"))
os.environ["HOME"] = str(Path(args.scratch, "empty-home"))
Path(os.environ["MMM_WORKING_REPO"]).mkdir(parents=True, exist_ok=True)
Path(os.environ["HOME"]).mkdir(parents=True, exist_ok=True)

import django  # noqa: E402

django.setup()
from django.test.utils import setup_test_environment  # noqa: E402

setup_test_environment()
from django.contrib.auth import get_user_model  # noqa: E402
from django.test import Client  # noqa: E402

out = Path(args.out_dir).resolve()
out.mkdir(parents=True, exist_ok=True)
counter = [0]
SEED = [0]


def normalize(text):
    text = re.sub(r'name="csrfmiddlewaretoken" value="[^"]+"', 'name="csrfmiddlewaretoken" value="X"', text)
    text = re.sub(r"\d{2} \w+ \d{4} \d{2}:\d{2}", "<timestamp>", text)
    return text


def record(label, response):
    counter[0] += 1
    body = response.content.decode(errors="replace") if hasattr(response, "content") else str(response)
    head = f"STATUS {getattr(response, 'status_code', '-')} LOCATION {response.get('Location', '') if hasattr(response, 'get') else ''}\n"
    cookies = sorted(
        f"{k}={'<deleted>' if m['max-age'] == 0 else ('<session>' if k in ('sessionid', 'csrftoken') else m.value)};path={m['path']}"
        for k, m in getattr(response, "cookies", {}).items()
    )
    head += "SET-COOKIES " + " ".join(cookies) + "\n"
    (out / f"{counter[0]:03d}-{label}.html").write_text(head + normalize(body))


def drop_expired(client, response):
    for name, morsel in response.cookies.items():
        if morsel["max-age"] == 0 or morsel.value == "":
            client.cookies.pop(name, None)


def req(client, method, url, label, data=None):
    SEED[0] += 1
    random.seed(SEED[0])
    try:
        response = getattr(client, method)(url, data or {})
    except Exception:
        counter[0] += 1
        (out / f"{counter[0]:03d}-{label}.html").write_text("EXCEPTION\n" + traceback.format_exc().splitlines()[-1])
        return None
    record(label, response)
    drop_expired(client, response)
    return response


def hand_ids(html):
    if 'class="hand-scroll"' not in html:
        return []
    hand = html.split('class="hand-scroll"', 1)[1].split('value="end_turn"', 1)[0]
    return re.findall(r'data-card-id="(\d+)"', hand)


def limits(html):
    m = re.search(r'data-draws-left="(\d+)"\s+data-plays-left="(\d+)" data-flips-left="(\d+)"', html)
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def face_down_lane_card(html):
    if 'id="playerBoard"' not in html:
        return None
    side = html.split('id="playerBoard"', 1)[1].split('class="deckHand', 1)[0]
    for index, lane in enumerate(re.split(r'<li class="lane ', side)[1:], start=1):
        row = lane.split('title="trustedCards"', 1)[0]
        for card in row.split('<li class="cardContainer')[1:]:
            classes = card.split('"', 1)[0]
            if "faceDown" in classes and "blocked" not in classes:
                m = re.search(r'name="card_id" value="(\d+)"', card)
                if m:
                    return m.group(1), index
    return None


def play_game(client, game_id, player_id, label, turns=14):
    board_url = f"/MMM/game/{game_id}/board/{player_id}/"
    action_url = board_url + "action/"
    for turn in range(turns):
        r = req(client, "get", board_url, f"{label}-t{turn}-board")
        if r is None:
            return
        if r.status_code == 302:
            loc = r["Location"]
            if "confirm" in loc or loc.rstrip("/").endswith(f"/{game_id}/{player_id}"):
                req(client, "get", loc, f"{label}-draft")
                req(client, "post", f"/MMM/game/{game_id}/{player_id}/confirm", f"{label}-confirm")
                continue
            req(client, "get", loc, f"{label}-result")
            return
        html = r.content.decode()
        for _ in range(3):
            if 'id="turnPhase"' not in html:
                break
            r = req(client, "get", board_url, f"{label}-t{turn}-phase")
            if r is None or r.status_code != 200:
                break
            html = r.content.decode()
        if r is None or r.status_code != 200:
            continue
        draws, plays, flips = limits(html)
        if draws:
            req(client, "post", action_url, f"{label}-t{turn}-draw", {"action": "draw"})
            r = req(client, "get", board_url, f"{label}-t{turn}-afterdraw")
            if r is None or r.status_code != 200:
                continue
            html = r.content.decode()
            if 'id="turnPhase"' in html:
                continue
            draws, plays, flips = limits(html)
        hand = hand_ids(html)
        if hand and plays:
            client.cookies[hand[0]] = json.dumps(
                {"laneValue": turn % 4 + 1, "sourceLane": 0, "sourceOrdinal": 1, "flipFaceUp": False}
            )
            req(client, "post", action_url, f"{label}-t{turn}-play", {"action": "play"})
            client.cookies.pop(hand[0], None)
            r = req(client, "get", board_url, f"{label}-t{turn}-afterplay")
            html = r.content.decode() if r is not None and r.status_code == 200 else ""
            draws, plays, flips = limits(html)
        target = face_down_lane_card(html)
        if target and flips:
            card_id, lane = target
            client.cookies[card_id] = json.dumps(
                {"laneValue": lane, "sourceLane": lane, "sourceOrdinal": 1, "flipFaceUp": True}
            )
            req(client, "post", action_url, f"{label}-t{turn}-flip", {"action": "play"})
            client.cookies.pop(card_id, None)
        req(client, "post", action_url, f"{label}-t{turn}-endturn", {"action": "end_turn"})


from MMM.models import Card, Game, Player  # noqa: E402

anon = Client()
for url in ["/", "/music/", "/songs/", "/about/", "/contact/", "/MMM/", "/MMM/title/", "/MMM/deck/",
            "/MMM/settings/", "/MMM/admin/", "/MMM/dashboard/", "/MMM/api/schema/", "/MMM/api/docs/"]:
    req(anon, "get", url, "page" + url.replace("/", "_"))
req(anon, "post", "/contact/", "contact-post", {"name": "Parity", "email": "p@example.com", "message": "hi"})
for player in Player.objects.order_by("id"):
    req(anon, "get", f"/MMM/player/{player.id}/", f"player{player.id}")
for card in Card.objects.order_by("id")[:60]:
    req(anon, "get", f"/MMM/card/{card.id}/", f"card{card.id}")
for game in Game.objects.order_by("id"):
    req(anon, "get", f"/MMM/game/{game.id}/", f"game{game.id}")
    for participant in game.history.participants.order_by("id"):
        pid = participant.player_id
        req(anon, "get", f"/MMM/game/{game.id}/{pid}/", f"game{game.id}-as{pid}")
        req(anon, "get", f"/MMM/game/{game.id}/board/{pid}/", f"game{game.id}-board{pid}")
        req(anon, "get", f"/MMM/game/{game.id}/result/{pid}/", f"game{game.id}-result{pid}")
        req(anon, "get", f"/MMM/api/games/{game.id}/board/{pid}/", f"game{game.id}-api{pid}")

demo = Client()
r = req(demo, "post", "/MMM/play/", "demo-play")
m = re.search(r"/game/(\d+)/(?:board/)?(\d+)/", r["Location"])
play_game(demo, int(m.group(1)), int(m.group(2)), "demo")
req(demo, "post", "/MMM/play/", "demo-play-again")
req(demo, "get", "/MMM/title/", "demo-title-after")

team = Client()
r = req(team, "post", "/MMM/deck/team/", "team-pick", {"team": "Owlbears"})
req(team, "get", "/MMM/deck/", "team-deck")
r = req(team, "post", "/MMM/play/", "team-play")
m = re.search(r"/game/(\d+)/(?:board/)?(\d+)/", r["Location"])
play_game(team, int(m.group(1)), int(m.group(2)), "team")

from MMM.models import CardOwnerHistory  # noqa: E402
annabel_owner = CardOwnerHistory.objects.create(cardOwner_id=2)
for card in Card.objects.order_by("id")[:10]:
    card.ownerHistory.add(annabel_owner)
challenger = Client()
r = req(challenger, "get", "/MMM/game/create/1/", "challenge-form")
form = r.content.decode()
field = lambda name: next(
    re.search(r'value="([^"]*)"', tag).group(1)
    for tag in re.findall(r"<input[^>]*>", form) if f'name="{name}"' in tag
)
game_id = int(field("newGameIdValue"))
req(challenger, "post", "/MMM/game/initialize/", "challenge-init", {
    "newGameIdValue": game_id, "challenger": 1, "challengePlayer": 2,
    "startingDeck": "New", "startingCard": field("startingCard"),
})
req(challenger, "get", f"/MMM/game/{game_id}/1/", "challenge-draft")
req(challenger, "post", f"/MMM/game/{game_id}/1/confirm", "challenge-confirm")
play_game(challenger, game_id, 1, "challenge", turns=20)

api = Client()
r = req(api, "get", "/MMM/game/create/1/", "api-form")
form = r.content.decode()
game_id = int(field("newGameIdValue"))
req(api, "post", "/MMM/game/initialize/", "api-init", {
    "newGameIdValue": game_id, "challenger": 1, "challengePlayer": 2,
    "startingDeck": "New", "startingCard": field("startingCard"),
})
req(api, "post", f"/MMM/game/{game_id}/1/confirm", "api-confirm")


def api_post(url, label, body):
    SEED[0] += 1
    random.seed(SEED[0])
    record(label, api.post(url, json.dumps(body), content_type="application/json"))


base = f"/MMM/api/games/{game_id}/board/1/"
for turn in range(10):
    api_post(base + "draw/", f"api-t{turn}-draw", {})
    r = req(api, "get", base, f"api-t{turn}-state")
    state = json.loads(r.content)
    hand = [c["gameCardId"] for c in state["viewer"]["handCards"]] if isinstance(state, dict) else []
    if hand:
        api_post(base + "play/", f"api-t{turn}-play", {"plays": [{"cardId": hand[0], "laneValue": turn % 4 + 1}]})
    api_post(base + "end-turn/", f"api-t{turn}-endturn", {})
    req(api, "get", base + "?phase=enemy", f"api-t{turn}-enemy")

admin = Client()
user = get_user_model().objects.filter(email=args.admin_email).first()
if user:
    admin.force_login(user)
    req(admin, "get", "/MMM/admin/", "admin-index")
    req(admin, "get", "/MMM/dashboard/", "admin-dashboard")
for path in ["/MMM/player/1/", "/MMM/player/2/"]:
    req(anon, "get", path, "final" + path.replace("/", "_"))
print("pages", counter[0])
