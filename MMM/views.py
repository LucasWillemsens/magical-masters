from django.conf import settings
from django.db.models import Max
from django.http import HttpResponse, HttpResponseForbidden
from django.contrib.auth.views import redirect_to_login
from django.shortcuts import redirect
from django.template import loader
from django.urls import reverse

from .account_access import is_admin_account
from .battle_rules import ensure_game_initialized, game_outcome, reset_games
from .demo_flow import (
    TEAM_BOTS,
    anonymous_scenario,
    fresh_demo_deck,
    latest_demo_deck,
    resumable_begun_game,
    team_scenario,
    team_player,
)
from .demo_greetings import title_greeting
from .models import BattleHistory, Card, CardOwnerHistory, CardType, Deck, Game, Player
from .session_preferences import (
    CARD_ZOOM_SESSION_KEY,
    DEMO_PLAYER_SESSION_KEY,
    SHORTCUT_HOLD_MAX_MS,
    SHORTCUT_HOLD_MIN_MS,
    SHORTCUT_HOLD_SESSION_KEY,
    SHORTCUT_HOLD_STEP_MS,
    SOUNDS_ENABLED_SESSION_KEY,
    SPECIALS_AUTOCHOOSE_SESSION_KEY,
    TITLE_VISITED_SESSION_KEY,
    card_zoom_enabled as session_card_zoom_enabled,
    shortcut_hold_ms as session_shortcut_hold_ms,
    specials_autochoose as session_specials_autochoose,
)

OWNED_CARD_SORT_KEYS = {"name", "type", "date"}


def _render(request, template_name, context):
    return HttpResponse(loader.get_template(template_name).render(context, request))



def current_demo_player(request):
    demo_player_id = request.session.get(DEMO_PLAYER_SESSION_KEY)
    if demo_player_id is None:
        return None
    return Player.objects.filter(pk=demo_player_id).first()


def home(request):
    return redirect(reverse("MMM:titlePage"))


def titlePage(request):
    demo_identity = current_demo_player(request)
    visited = request.session.get(TITLE_VISITED_SESSION_KEY, False)
    context = {
        "greeting": title_greeting(visited, demo_identity and demo_identity.name),
        "playUrl": reverse("MMM:play"),
    }
    request.session[TITLE_VISITED_SESSION_KEY] = True
    return _render(request, "MMM/title.jinja2", context)


def play(request):
    if request.method != "POST":
        return redirect(reverse("MMM:titlePage"))
    demo_identity = current_demo_player(request)
    if demo_identity is None:
        annabel, game = anonymous_scenario()
        return redirect(reverse("MMM:viewBoard", args=(game.id, annabel.id)))
    resumed_game = resumable_begun_game(demo_identity)
    if resumed_game is not None:
        return redirect(reverse("MMM:viewBoard", args=(resumed_game.id, demo_identity.id)))
    game = team_scenario(demo_identity)
    return redirect(reverse("MMM:viewGameAsPlayer", args=(game.id, demo_identity.id)))


def deckPage(request):
    demo_identity = current_demo_player(request)
    activeDeck = latest_demo_deck(demo_identity) if demo_identity else None
    context = {
        "player": demo_identity,
        "activeDeck": activeDeck,
        "deckCards": activeDeck.cards.all() if activeDeck else [],
        "teamBotPairs": list(TEAM_BOTS.items()),
        "teamPickUrl": reverse("MMM:pickDeckTeam"),
        "renamePlayerUrl": reverse("MMM:renameDeckPlayer"),
    }
    return _render(request, "MMM/deck.jinja2", context)


def pickDeckTeam(request):
    if request.method != "POST":
        return redirect(reverse("MMM:deckPage"))
    demo_identity = team_player(request.POST.get("team", ""))
    fresh_demo_deck(demo_identity)
    request.session[DEMO_PLAYER_SESSION_KEY] = demo_identity.id
    game = team_scenario(demo_identity)
    return redirect(reverse("MMM:viewGameAsPlayer", args=(game.id, demo_identity.id)))


def renameDeckPlayer(request):
    if request.method != "POST":
        return redirect(reverse("MMM:deckPage"))
    demo_identity = current_demo_player(request)
    new_name = request.POST.get("name", "").strip()
    if demo_identity is not None and new_name:
        demo_identity.name = new_name
        demo_identity.save(update_fields=["name"])
    return redirect(reverse("MMM:deckPage"))


def card_zoom_enabled(request):
    return session_card_zoom_enabled(request.session)


def specials_autochoose(request):
    return session_specials_autochoose(request.session)


def shortcut_hold_ms(request):
    return session_shortcut_hold_ms(request.session)


def demoSettings(request):
    context = {
        "player": current_demo_player(request),
        "cardZoomEnabled": card_zoom_enabled(request),
        "toggleZoomUrl": reverse("MMM:toggleCardZoom"),
        "shortcutHoldMs": shortcut_hold_ms(request),
        "saveHoldUrl": reverse("MMM:setShortcutHold"),
        "specialsAutochoose": specials_autochoose(request),
        "toggleSpecialsUrl": reverse("MMM:toggleSpecialsAutochoose"),
        "toggleSoundsUrl": reverse("MMM:toggleSounds"),
        "toggleUserReportsUrl": reverse("MMM:toggleUserReports"),
    }
    return _render(request, "MMM/settings.jinja2", context)


def toggleSounds(request):
    if request.method != "POST":
        return redirect(reverse("MMM:demoSettings"))
    request.session[SOUNDS_ENABLED_SESSION_KEY] = (
        request.POST.get("enable", "") == "true"
    )
    return redirect(reverse("MMM:demoSettings"))


def toggleCardZoom(request):
    if request.method != "POST":
        return redirect(reverse("MMM:demoSettings"))
    request.session[CARD_ZOOM_SESSION_KEY] = request.POST.get("enable", "") == "true"
    return redirect(reverse("MMM:demoSettings"))


def toggleSpecialsAutochoose(request):
    if request.method != "POST":
        return redirect(reverse("MMM:demoSettings"))
    request.session[SPECIALS_AUTOCHOOSE_SESSION_KEY] = (
        request.POST.get("enable", "") == "true"
    )
    return redirect(reverse("MMM:demoSettings"))


def setShortcutHold(request):
    if request.method != "POST":
        return redirect(reverse("MMM:demoSettings"))
    try:
        requested_ms = int(request.POST.get("hold_ms", ""))
    except ValueError:
        requested_ms = shortcut_hold_ms(request)
    clamped_ms = max(SHORTCUT_HOLD_MIN_MS, min(SHORTCUT_HOLD_MAX_MS, requested_ms))
    request.session[SHORTCUT_HOLD_SESSION_KEY] = clamped_ms - clamped_ms % SHORTCUT_HOLD_STEP_MS
    return redirect(reverse("MMM:demoSettings"))


def index(request):
    if not request.user.is_authenticated:
        return redirect_to_login(reverse("MMM:index"))
    if not is_admin_account(request.user):
        return HttpResponseForbidden(
            "The admin area is accessible only to the designated admin account."
        )
    context = {
        "latest_cards_list": Card.objects.order_by("title")[:5],
        "players": Player.objects.order_by("name"),
        "assestsDir": "MMM/",
        "dashboardEnabled": settings.DASHBOARD_ENABLED,
    }
    return _render(request, "MMM/index.jinja2", context)

def viewPlayer(request, player_id):
    player = Player.objects.get(pk=player_id)
    card_owner = CardOwnerHistory.objects.filter(cardOwner_id=player.id).first()
    requested_sort = request.GET.get("sort")
    active_sort = (
        requested_sort if requested_sort in OWNED_CARD_SORT_KEYS else "default"
    )
    owned_cards = _get_owned_cards(player, active_sort)

    histories = (
        BattleHistory.objects.filter(challenger=player)
        .prefetch_related(
            "participants__player",
            "lootPile",
            "game",
        )
        .order_by("-id")
    )
    challenges = [_enrich_challenge(history, player.id) for history in histories]

    context = {
        "player": player,
        "cardOwner": card_owner,
        "ownedCards": owned_cards,
        "activeSort": active_sort,
        "challenges": challenges,
        "assestsDir": "MMM/",
        "returnURL": reverse("MMM:home"),
        "error_message": "",
    }
    return _render(request, "MMM/viewPlayer.jinja2", context)


def _enrich_challenge(history, player_id):
    participants = list(history.participants.all())
    game = history.game.first()
    is_participant = any(p.player_id == player_id for p in participants)
    finished = False
    survivors = []
    if game is not None:
        finished, _, survivors = game_outcome(game)
        survivors = survivors or []

    return {
        "history": history,
        "participants": participants,
        "lootPileText": history.printLootPile(),
        "game": game,
        "isParticipant": is_participant,
        "started": min(
            (participant.joinedBattle for participant in participants), default=None
        ),
        "finished": finished,
        "survivors": survivors,
        "won": _challenge_result_for_player(
            participants, player_id, finished, survivors
        ),
        # Own games always link straight to the board (viewBoard redirects to the
        # result page when finished); non-participant/pending rows fall back to
        # the game page because viewBoard requires a matching participant row.
        "boardUrl": (
            reverse("MMM:viewBoard", args=(game.id, player_id))
            if game is not None and is_participant
            else None
        ),
        "gameUrl": (
            reverse("MMM:viewGameAsPlayer", args=(game.id, player_id))
            if game is not None
            else None
        ),
    }


def _challenge_result_for_player(participants, player_id, finished, survivors):
    if not finished:
        return None
    own_participant = next(
        (p for p in participants if p.player_id == player_id), None
    )
    if own_participant is None:
        return False
    if own_participant.fled:
        return "fled"
    survivor_ids = {survivor.id for survivor in survivors or []}
    return own_participant.id in survivor_ids


def _get_owned_cards(player, sort_key="default"):
    """Return the player's current cards with optional server-side sorting.

    The collection deliberately uses Player.getCollection() rather than the
    first CardOwnerHistory relation, so a card whose latest history belongs
    to another player cannot appear as currently owned. The default order is
    ascending card id, preserving the existing relation's insertion order for
    the current data. Date sorting uses the latest relevant aquiredAt for the
    player; equal timestamps use case-insensitive title and then id.
    """
    current_card_ids = [card.id for card in player.getCollection()]
    cards = list(Card.objects.filter(id__in=current_card_ids).order_by("id"))

    if sort_key == "name":
        return sorted(cards, key=_card_name_sort_key)
    if sort_key == "type":
        return sorted(
            cards,
            key=lambda card: (card.cardType, *(_card_name_sort_key(card))),
        )
    if sort_key == "date":
        acquisition_dates = _latest_acquisition_dates(player, cards)
        return sorted(
            cards,
            key=lambda card: (
                -acquisition_dates[card.id].timestamp(),
                *_card_name_sort_key(card),
            ),
        )
    return cards


def _card_name_sort_key(card):
    return card.title.casefold(), card.id


def _latest_acquisition_dates(player, cards):
    if not cards:
        return {}

    history_rows = (
        CardOwnerHistory.objects.filter(cardOwner_id=player.id, card__in=cards)
        .values("card__id")
        .annotate(latest_acquired_at=Max("aquiredAt"))
    )
    return {
        row["card__id"]: row["latest_acquired_at"]
        for row in history_rows
    }


def viewCard(request, card_id):
    card = Card.objects.get(pk=card_id)
    context = {
        "card": card,
        "cardType": [lane.name for lane in CardType][card.cardType],
        "symbols": [],
        "assestsDir": "MMM/",
        "returnURL": reverse("MMM:home"),
        "error_message": "",
    }
    return _render(request, "MMM/viewCard.jinja2", context)


def viewGame(request, game_id):
    game = Game.objects.get(pk=game_id)
    context = {
        "player_id": -1,
        "player": object(),
        "game": game,
        "challenger": game.history.challenger,
        "battlers": game.history.participants.all(),
        "assestsDir": "MMM/",
        "returnURL": reverse("MMM:home"),
        "error_message": "",
    }
    return _render(request, "MMM/viewGame.jinja2", context)


def viewGameAsPlayer(request, game_id, player_id):
    game = Game.objects.get(pk=game_id)
    current_battler = Player.objects.get(pk=player_id)
    request.session['player_id'] = player_id
    request.session.get('player_id')

    context = {
        "player_id": player_id,
        "player": current_battler,
        "game": game,
        "challenger": game.history.challenger,
        "battlers": game.history.participants.all(),
        "assestsDir": "MMM/",
        "submitUrl": reverse("MMM:confirmChallenge", args=(game.id, player_id)),
        "returnURL": reverse("MMM:home"),
        "error_message": "",
    }
    return _render(request, "MMM/viewGame.jinja2", context)

def createGame(request, player_id):
    if not CardOwnerHistory.objects.filter(cardOwner_id=player_id).exists():
        return redirect(reverse("MMM:viewPlayer", args=(player_id,)))

    new_game = Game.createHumanChallenge(player_id=player_id)
    new_game.save()
    context = {
        "cardOwner": CardOwnerHistory.objects.filter(cardOwner_id=player_id).first(),
        "newGameId": new_game.id,
        "decks": Deck.objects.filter(player_id=player_id),
        "players": Player.objects.exclude(id=player_id),
        "assestsDir": "MMM/",
        "submitUrl": reverse("MMM:initializeGame"),
        "returnURL": reverse("MMM:viewPlayer", args=(player_id,)),
        "error_message": "",
    }
    return _render(request, "MMM/createGame.jinja2", context)

def initializeGame(request):
    if request.method != "POST":
        return redirect(reverse("MMM:home"))

    new_game_id = int(request.POST["newGameIdValue"])
    challenger_id = int(request.POST["challenger"])
    challenge_id = int(request.POST["challengePlayer"])
    new_game_starting_deck = request.POST["startingDeck"]
    new_game_starting_card = int(request.POST["startingCard"])

    if new_game_starting_deck == "New":
        deck = Deck.create(player_id=challenger_id)
    else:
        deck = Deck.objects.get(pk=int(new_game_starting_deck))

    starting_card = Card.objects.get(pk=new_game_starting_card)
    if not deck.cards.filter(pk=new_game_starting_card).exists():
        deck.cards.add(starting_card)

    game = Game.objects.get(pk=new_game_id)
    human_participant = game.history.addHumanChallenger(challenger_id, new_game_starting_card, deck.id)

    if challenge_id == challenger_id:
        fallback_opponent = Player.objects.exclude(id=challenger_id).first()
        if fallback_opponent is None:
            raise Exception("no opponent available")
        challenge_id = fallback_opponent.id

    robot_participant = game.history.addRobotChallenger(challenge_id)
    if game.title == "new challenge":
        game.title = f"{human_participant.player.name} vs {robot_participant.player.name}"
        game.save(update_fields=["title"])

    return redirect(reverse("MMM:viewGameAsPlayer", args=(new_game_id, challenger_id)))


def confirmChallenge(request, game_id, player_id):
    if request.method != "POST":
        return redirect(reverse("MMM:viewGameAsPlayer", args=(game_id, player_id)))

    game = Game.objects.get(pk=game_id)
    ensure_game_initialized(game)
    return redirect(reverse("MMM:viewBoard", args=(game_id, player_id)))


def resetGames(request):
    reset_games()
    return redirect(reverse("MMM:home"))
