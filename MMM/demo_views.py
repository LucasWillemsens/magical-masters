from django.shortcuts import redirect, render
from django.urls import reverse

from .demo_flow import TEAM_BOTS, latest_demo_deck, pick_team, play_destination, rename_player
from .demo_greetings import title_greeting
from .session_preferences import (
    CARD_ZOOM_SESSION_KEY,
    DEMO_PLAYER_SESSION_KEY,
    SHORTCUT_HOLD_SESSION_KEY,
    SOUNDS_ENABLED_SESSION_KEY,
    SPECIALS_AUTOCHOOSE_SESSION_KEY,
    TITLE_VISITED_SESSION_KEY,
    card_zoom_enabled,
    current_demo_player,
    shortcut_hold_ms,
    snapped_shortcut_hold_ms,
    specials_autochoose,
)


def home(request):
    return redirect(reverse("MMM:titlePage"))


def titlePage(request):
    demo_identity = current_demo_player(request.session)
    visited = request.session.get(TITLE_VISITED_SESSION_KEY, False)
    context = {
        "greeting": title_greeting(visited, demo_identity and demo_identity.name),
        "playUrl": reverse("MMM:play"),
    }
    request.session[TITLE_VISITED_SESSION_KEY] = True
    return render(request, "MMM/title.jinja2", context)


def play(request):
    if request.method != "POST":
        return redirect(reverse("MMM:titlePage"))
    player, game, opens_board = play_destination(current_demo_player(request.session))
    page = "MMM:viewBoard" if opens_board else "MMM:viewGameAsPlayer"
    return redirect(reverse(page, args=(game.id, player.id)))


def deckPage(request):
    demo_identity = current_demo_player(request.session)
    active_deck = latest_demo_deck(demo_identity) if demo_identity else None
    context = {
        "player": demo_identity,
        "activeDeck": active_deck,
        "deckCards": active_deck.cards.all() if active_deck else [],
        "teamBotPairs": list(TEAM_BOTS.items()),
        "teamPickUrl": reverse("MMM:pickDeckTeam"),
        "renamePlayerUrl": reverse("MMM:renameDeckPlayer"),
    }
    return render(request, "MMM/deck.jinja2", context)


def pickDeckTeam(request):
    if request.method != "POST":
        return redirect(reverse("MMM:deckPage"))
    demo_identity, game = pick_team(request.POST.get("team", ""))
    request.session[DEMO_PLAYER_SESSION_KEY] = demo_identity.id
    return redirect(reverse("MMM:viewGameAsPlayer", args=(game.id, demo_identity.id)))


def renameDeckPlayer(request):
    if request.method == "POST":
        rename_player(current_demo_player(request.session), request.POST.get("name", ""))
    return redirect(reverse("MMM:deckPage"))


def demoSettings(request):
    context = {
        "player": current_demo_player(request.session),
        "cardZoomEnabled": card_zoom_enabled(request.session),
        "toggleZoomUrl": reverse("MMM:toggleCardZoom"),
        "shortcutHoldMs": shortcut_hold_ms(request.session),
        "saveHoldUrl": reverse("MMM:setShortcutHold"),
        "specialsAutochoose": specials_autochoose(request.session),
        "toggleSpecialsUrl": reverse("MMM:toggleSpecialsAutochoose"),
        "toggleSoundsUrl": reverse("MMM:toggleSounds"),
        "toggleUserReportsUrl": reverse("MMM:toggleUserReports"),
    }
    return render(request, "MMM/settings.jinja2", context)


def _save_setting_toggle(request, session_key):
    if request.method == "POST":
        request.session[session_key] = request.POST.get("enable", "") == "true"
    return redirect(reverse("MMM:demoSettings"))


def toggleSounds(request):
    return _save_setting_toggle(request, SOUNDS_ENABLED_SESSION_KEY)


def toggleCardZoom(request):
    return _save_setting_toggle(request, CARD_ZOOM_SESSION_KEY)


def toggleSpecialsAutochoose(request):
    return _save_setting_toggle(request, SPECIALS_AUTOCHOOSE_SESSION_KEY)


def setShortcutHold(request):
    if request.method == "POST":
        request.session[SHORTCUT_HOLD_SESSION_KEY] = snapped_shortcut_hold_ms(
            request.POST.get("hold_ms", ""), shortcut_hold_ms(request.session)
        )
    return redirect(reverse("MMM:demoSettings"))
