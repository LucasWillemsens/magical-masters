from django.db.models import Max
from django.urls import reverse

from .battle_rules import game_outcome
from .models import BattleHistory, Card, CardOwnerHistory, CardType, Player

OWNED_CARD_SORT_LABELS = {"default": "Default", "name": "Name", "type": "Type", "date": "Date achieved"}
CHALLENGE_RESULT_BADGES = {True: ("won", "Won"), "fled": ("fled", "Fled")}


def admin_overview():
    return {
        "latest_cards_list": Card.objects.order_by("title")[:5],
        "players": Player.objects.order_by("name"),
    }


def card_type_name(card):
    return [lane.name for lane in CardType][card.cardType]


def first_card_ownership(player_id):
    return CardOwnerHistory.objects.filter(cardOwner_id=player_id).first()


def owned_card_sort(requested_sort):
    return requested_sort if requested_sort in OWNED_CARD_SORT_LABELS else "default"


def owned_card_sort_controls(player, active_sort):
    player_url = reverse("MMM:viewPlayer", args=(player.id,))
    return [
        {
            "label": label,
            "href": player_url if sort_key == "default" else f"{player_url}?sort={sort_key}",
            "active": sort_key == active_sort,
        }
        for sort_key, label in OWNED_CARD_SORT_LABELS.items()
    ]


def owned_cards(player, sort_key="default"):
    """Current cards via getCollection, so a card now held by someone else never shows.

    Default order is ascending id; date sorts by latest acquisition, newest first; ties fall back to title then id.
    """
    current_card_ids = [card.id for card in player.getCollection()]
    cards = list(Card.objects.filter(id__in=current_card_ids).order_by("id"))

    if sort_key == "name":
        return sorted(cards, key=_card_name_sort_key)
    if sort_key == "type":
        return sorted(cards, key=lambda card: (card.cardType, *_card_name_sort_key(card)))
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
    return {row["card__id"]: row["latest_acquired_at"] for row in history_rows}


def player_challenges(player):
    histories = (
        BattleHistory.objects.filter(challenger=player)
        .prefetch_related("participants__player", "lootPile", "game")
        .order_by("-id")
    )
    return [_challenge_summary(history, player.id) for history in histories]


def _challenge_summary(history, player_id):
    participants = list(history.participants.all())
    game = history.game.first()
    is_participant = any(participant.player_id == player_id for participant in participants)
    finished = False
    survivors = []
    if game is not None:
        finished, _, survivors = game_outcome(game)
        survivors = survivors or []

    won = _challenge_result_for_player(participants, player_id, finished, survivors)
    result_class, result_label = CHALLENGE_RESULT_BADGES.get(won, ("lost", "Lost"))
    return {
        "history": history,
        "participants": participants,
        "opponentNames": [
            participant.player.name
            for participant in participants
            if participant.player_id != history.challenger_id
        ],
        "lootPileText": history.printLootPile(),
        "game": game,
        "isParticipant": is_participant,
        "started": min(
            (participant.joinedBattle for participant in participants), default=None
        ),
        "finished": finished,
        "survivors": survivors,
        "resultClass": result_class,
        "resultLabel": result_label,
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
        (participant for participant in participants if participant.player_id == player_id), None
    )
    if own_participant is None:
        return False
    if own_participant.fled:
        return "fled"
    survivor_ids = {survivor.id for survivor in survivors}
    return own_participant.id in survivor_ids
