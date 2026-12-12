from .battle_rules import SPECIAL_WAITING_MESSAGE
from .models import BattleParticipant, GameCard

DECK_BLOCK_SIZE = 32
HAND_FAN_SIZE = 9
LANE_NAMES = ("Intelligence", "Speed", "Visciousness", "Resolve")
END_TURN_MOVES_BLOCKED_TITLE = "End turn is unavailable while your moves animate"
HAND_CARD_DECK_BLOCKED_TITLE = "This card is in the deck and cannot be played"


def game_board_cards(game_id):
    return GameCard.objects.filter(game_id=game_id).select_related(
        "card", "state", "user__player"
    )


def ordered_lane_cards(cards):
    return sorted(cards, key=lambda card: (card.state.laneOrdinal, card.id))


def _deck_stack_key(card):
    return card.state.lane, -card.id


def _next_deck_card_from_cards(deck_cards):
    return min(deck_cards, key=lambda card: (-card.state.lane, card.id), default=None)


def _deck_presentation(deck_cards, next_deck_card=None):
    ordered_deck_cards = sorted(deck_cards, key=_deck_stack_key)
    active_card_count = (
        ((len(ordered_deck_cards) - 1) % DECK_BLOCK_SIZE) + 1
        if ordered_deck_cards
        else 0
    )
    active_stack = ordered_deck_cards[-active_card_count:] if active_card_count else []
    inert_block_count = (
        len(ordered_deck_cards) - active_card_count
    ) // DECK_BLOCK_SIZE

    deck_card_ids = {card.id for card in ordered_deck_cards}
    if next_deck_card is None or next_deck_card.id not in deck_card_ids:
        next_deck_card = _next_deck_card_from_cards(ordered_deck_cards)
    if next_deck_card is not None:
        active_card_ids = {card.id for card in active_stack}
        if next_deck_card.id not in active_card_ids:
            active_stack = active_stack[1:] + [next_deck_card]
        elif active_stack[-1].id != next_deck_card.id:
            active_stack = [
                card for card in active_stack if card.id != next_deck_card.id
            ] + [next_deck_card]

    deck_indicators = [
        {"cardCount": DECK_BLOCK_SIZE} for _ in range(inert_block_count)
    ]
    return active_stack, deck_indicators


def chunk_hand_cards(hand_cards):
    ordered_cards = list(hand_cards)
    return [
        ordered_cards[index:index + HAND_FAN_SIZE]
        for index in range(0, len(ordered_cards), HAND_FAN_SIZE)
    ] or [[]]


def _lane_row(name, lane_cards):
    return {
        "name": name,
        "value": len([card for card in lane_cards if not card.state.faceDown]),
        "cards": ordered_lane_cards([card for card in lane_cards if not card.state.trusted]),
        "trustedCards": ordered_lane_cards([card for card in lane_cards if card.state.trusted]),
    }


def context_board(game_cards, participant_id, pre_shuffle_cards=None):
    user_cards = [game_card for game_card in game_cards if game_card.user_id == participant_id]
    pre_shuffle_entries = {card["cardId"]: card for card in pre_shuffle_cards or []}
    for game_card in user_cards:
        game_card.rotation = ((game_card.id * 7 + 13) % 9) - 4
        pre_shuffle_entry = pre_shuffle_entries.get(game_card.id)
        if pre_shuffle_entry is not None:
            game_card.state.lane = pre_shuffle_entry["sourceLane"]
            game_card.state.laneOrdinal = pre_shuffle_entry["sourceOrdinal"]
            if pre_shuffle_entry["sourceLane"] > 0:
                game_card.state.faceDown = False
    hand_cards = [game_card for game_card in user_cards if game_card.state.lane == 0]
    deck_cards = [
        game_card
        for game_card in user_cards
        if game_card.state.inDeck and game_card.id not in pre_shuffle_entries
    ]
    participant = BattleParticipant.objects.filter(pk=participant_id).first()
    next_deck_card = participant.getNextDeckCard() if participant is not None else None
    deck_stack, deck_indicators = _deck_presentation(deck_cards, next_deck_card)

    return {
        "handCards": hand_cards,
        "handFans": chunk_hand_cards(hand_cards),
        "handCount": len(hand_cards),
        "laneRows": [
            _lane_row(lane_name, [card for card in user_cards if card.state.lane == lane])
            for lane, lane_name in enumerate(LANE_NAMES, start=1)
        ],
        "deckCount": len(deck_cards),
        "deckStack": deck_stack,
        "deckIndicators": deck_indicators,
    }


def battle_boards(game, viewer_participant, timeline_steps):
    """The viewer's board and one board per enemy, rendered on the timeline's pre-shuffle slots."""
    game_cards = list(game_board_cards(game.id))
    pre_shuffle_cards = _pre_shuffle_cards_by_participant(timeline_steps)
    own_board = context_board(
        game_cards, viewer_participant.id, pre_shuffle_cards.get(viewer_participant.id)
    )
    enemy_boards = [
        {
            "participant": enemy_participant,
            **context_board(game_cards, enemy_participant.id, pre_shuffle_cards.get(enemy_participant.id)),
        }
        for enemy_participant in game.history.participants.exclude(
            id=viewer_participant.id
        ).select_related("player")
    ]
    return own_board, enemy_boards


def board_controls(turn_phase, special_waiting, turn_allowances):
    """Labels and blocked titles of the board's controls; a blocked title is empty when the control works."""
    blocked_titles = turn_allowances["blocked_titles"]
    if turn_phase == "playerMoves":
        end_turn_blocked_title = END_TURN_MOVES_BLOCKED_TITLE
    elif special_waiting and turn_phase != "enemy":
        end_turn_blocked_title = SPECIAL_WAITING_MESSAGE
    else:
        end_turn_blocked_title = ""
    if special_waiting:
        draw_blocked_title = SPECIAL_WAITING_MESSAGE
    elif turn_allowances["draws_left"] <= 0:
        draw_blocked_title = blocked_titles["draw"]
    else:
        draw_blocked_title = ""
    return {
        "drawBlockedTitle": draw_blocked_title,
        "playBlockedTitle": blocked_titles["play"] if turn_allowances["plays_left"] <= 0 else "",
        "flipBlockedTitle": blocked_titles["flip"] if turn_allowances["flips_left"] <= 0 else "",
        "endTurnLabel": "Skip" if turn_phase == "enemy" else "End turn",
        "endTurnBlockedTitle": end_turn_blocked_title,
        "endTurnAutofocus": not end_turn_blocked_title and turn_phase != "enemy",
    }


def mark_blocked_hand_cards(hand_cards, play_blocked_title):
    for card in hand_cards:
        card.blockedTitle = play_blocked_title or (
            HAND_CARD_DECK_BLOCKED_TITLE if card.state.inDeck else ""
        )


def card_flight_plays(card_actions):
    """One play per card: its first source slot with its last lane and face."""
    plays_by_card = {}
    for card_action in card_actions:
        play = plays_by_card.setdefault(str(card_action["cardId"]), dict(card_action))
        play["laneValue"] = card_action["laneValue"]
        play["flipFaceUp"] = card_action["flipFaceUp"]
    return list(plays_by_card.values())


def stage_loading_animations(boards, plays, timeline_steps):
    """Put played and newly trusted cards back on their source slots, marked loading, so their flights animate."""
    trust_sources = _timeline_trust_sources(timeline_steps)
    for participant_id, board in boards:
        board["laneRows"] = _stage_trusted_cards_on_lanes(
            board["laneRows"], trust_sources.get(participant_id, {})
        )
        participant_plays = [play for play in plays if play["participantId"] == participant_id]
        board["laneRows"] = update_played_cards(board["laneRows"], participant_plays)
        board["handCards"] = update_moved_hand_cards(board["handCards"], participant_plays)
        board["handFans"] = chunk_hand_cards(board["handCards"])


def _mark_card_as_loading(card, play):
    if play["sourceLane"] is not None:
        card.state.lane = play["sourceLane"]
    if play["sourceOrdinal"] is not None:
        card.state.laneOrdinal = play["sourceOrdinal"]
    card.cssClass = "loading"


def update_moved_hand_cards(hand_cards, plays):
    for play in plays:
        card_id = int(play["cardId"])
        for card in hand_cards:
            if card.id == card_id:
                _mark_card_as_loading(card, play)
    return hand_cards


def update_played_cards(lane_rows, plays):
    for play in plays:
        card_id = int(play["cardId"])
        for row in lane_rows:
            for card in row["cards"]:
                if card.id == card_id:
                    _mark_card_as_loading(card, play)
    return lane_rows


def _pre_shuffle_cards_by_participant(timeline_steps):
    """Shuffle-back entries per participant; a card a card-effect played out of the hand keeps its hand slot."""
    pre_shuffle_cards = {}
    played_hand_ordinals = {}
    for step in timeline_steps or []:
        if step["kind"] == "card-effect":
            for card in step["affectedCards"]:
                if card["sourceLane"] == 0 and card["destinationLane"] > 0:
                    played_hand_ordinals.setdefault(step["participantId"], {})[card["cardId"]] = card["sourceOrdinal"]
            continue
        if step["kind"] != "shuffle-back":
            continue
        hand_ordinals = played_hand_ordinals.get(step["participantId"], {})
        entries = pre_shuffle_cards.setdefault(step["participantId"], [])
        for card in step["affectedCards"]:
            if card["cardId"] in hand_ordinals:
                card = {**card, "sourceLane": 0, "sourceOrdinal": hand_ordinals[card["cardId"]]}
            entries.append(card)
    return pre_shuffle_cards


def _timeline_trust_sources(timeline_steps):
    trust_sources = {}
    for step in timeline_steps or []:
        if step["kind"] != "card-effect":
            continue
        for card in step["affectedCards"]:
            if card["trust"]:
                trust_sources.setdefault(step["participantId"], {})[card["cardId"]] = card
    return trust_sources


def _stage_trusted_cards_on_lanes(lane_rows, trust_sources):
    if not trust_sources:
        return lane_rows
    for row in lane_rows:
        staged_cards = [card for card in row["trustedCards"] if card.id in trust_sources]
        if not staged_cards:
            continue
        row["trustedCards"] = [
            card for card in row["trustedCards"] if card.id not in trust_sources
        ]
        for card in staged_cards:
            source = trust_sources[card.id]
            card.state.trusted = False
            card.state.lane = source["sourceLane"]
            card.state.laneOrdinal = source["sourceOrdinal"]
        row["cards"] = ordered_lane_cards(row["cards"] + staged_cards)
    return lane_rows
