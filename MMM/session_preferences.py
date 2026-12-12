from .models import Player

CARD_ZOOM_SESSION_KEY = "card_zoom"
SPECIALS_AUTOCHOOSE_SESSION_KEY = "specials_autochoose"
SOUNDS_ENABLED_SESSION_KEY = "sounds_enabled"
SHORTCUT_HOLD_SESSION_KEY = "shortcut_hold_ms"
DEMO_PLAYER_SESSION_KEY = "demo_player_id"
TITLE_VISITED_SESSION_KEY = "title_visited"
SHORTCUT_HOLD_MIN_MS = 0
SHORTCUT_HOLD_MAX_MS = 2000
SHORTCUT_HOLD_STEP_MS = 100
SHORTCUT_HOLD_DEFAULT_MS = 1000


def current_demo_player(session):
    demo_player_id = session.get(DEMO_PLAYER_SESSION_KEY)
    if demo_player_id is None:
        return None
    return Player.objects.filter(pk=demo_player_id).first()


def card_zoom_enabled(session):
    return bool(session.get(CARD_ZOOM_SESSION_KEY, True))


def specials_autochoose(session):
    return bool(session.get(SPECIALS_AUTOCHOOSE_SESSION_KEY, True))


def sounds_enabled(session):
    return bool(session.get(SOUNDS_ENABLED_SESSION_KEY, True))


def shortcut_hold_ms(session):
    return session.get(SHORTCUT_HOLD_SESSION_KEY, SHORTCUT_HOLD_DEFAULT_MS)


def snapped_shortcut_hold_ms(requested_hold, current_ms):
    """The requested hold clamped to its range and snapped down to the slider step; unparsable input keeps the current hold."""
    try:
        requested_ms = int(requested_hold)
    except ValueError:
        requested_ms = current_ms
    clamped_ms = max(SHORTCUT_HOLD_MIN_MS, min(SHORTCUT_HOLD_MAX_MS, requested_ms))
    return clamped_ms - clamped_ms % SHORTCUT_HOLD_STEP_MS
