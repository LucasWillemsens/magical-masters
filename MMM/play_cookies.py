import json
from urllib.parse import unquote

from .models import GameCard

TURN_PHASE_COOKIE = "turn_phase"
KEPT_COOKIES = ("sessionid", "csrftoken", TURN_PHASE_COOKIE)


def parse_play_cookie_payload(cookie_value):
    decoded_value = unquote(cookie_value or "")
    if decoded_value.startswith("{"):
        try:
            payload = json.loads(decoded_value)
        except json.JSONDecodeError:
            payload = {}
        return {
            "laneValue": int(payload.get("laneValue", 0)),
            "sourceLane": int(payload["sourceLane"]) if payload.get("sourceLane") is not None else None,
            "sourceOrdinal": int(payload["sourceOrdinal"]) if payload.get("sourceOrdinal") is not None else None,
            "flipFaceUp": bool(payload.get("flipFaceUp", False)),
        }

    flip_face_up = decoded_value.endswith("f")
    lane_value = decoded_value[:-1] if flip_face_up else decoded_value
    return {
        "laneValue": int(lane_value or 0),
        "sourceLane": None,
        "sourceOrdinal": None,
        "flipFaceUp": flip_face_up,
    }


def _game_card_owners(game_id):
    return dict(GameCard.objects.filter(game_id=game_id).values_list("id", "user_id"))


def cookie_staged_plays(cookies, game):
    """Staged play cookies, keyed by game card id, as play payloads."""
    card_owners = _game_card_owners(game.id)
    return {
        cookie_name: parse_play_cookie_payload(cookie_value)
        for cookie_name, cookie_value in cookies.items()
        if cookie_name.isdigit() and int(cookie_name) in card_owners
    }


def cookie_play_animations(cookies, game):
    """Non-empty staged play cookies as card flights of the cards' owners."""
    card_owners = _game_card_owners(game.id)
    return [
        {
            "cardId": cookie_name,
            "participantId": card_owners[int(cookie_name)],
            **parse_play_cookie_payload(cookie_value),
        }
        for cookie_name, cookie_value in cookies.items()
        if cookie_value and cookie_name.isdigit() and int(cookie_name) in card_owners
    ]


def clear_play_cookies(response, cookies, board_url):
    for cookie_name in cookies:
        if cookie_name not in KEPT_COOKIES:
            response.delete_cookie(cookie_name, path=board_url)


def write_turn_phase(response, board_url, turn_phase):
    if turn_phase:
        response.set_cookie(TURN_PHASE_COOKIE, turn_phase, path=board_url)
    else:
        response.delete_cookie(TURN_PHASE_COOKIE, path=board_url)


def turn_phase_after_board_view(turn_phase, finished):
    """The phase cookie's next value after the board rendered; None keeps the cookie as it is."""
    if turn_phase == "enemy":
        return "" if finished else "player"
    if turn_phase == "player":
        return ""
    return None
