import random

from .models import (
    BattleHistory,
    BattleParticipant,
    CardState,
    Deck,
    Game,
    GameCard,
)

SPECIAL_WAITING_MESSAGE = "A special is waiting for input; continue it first."
FOCUSED_HAND_CARD_RANGE = range(1, 6562)


def reset_games():
    games_removed = Game.objects.count()
    Game.objects.all().delete()
    BattleHistory.objects.all().delete()
    BattleParticipant.objects.all().delete()
    GameCard.objects.all().delete()
    CardState.objects.all().delete()
    Deck.objects.all().delete()
    return games_removed


def ensure_game_initialized(game):
    for participant in game.history.participants.all():
        participant.startWithDeckInRandomOrder(initializeStartingCard=True)
    if game.roundNumber < 1:
        game.roundNumber = 1
        game.save(update_fields=["roundNumber"])


def game_outcome(game, force_end=False):
    participants = list(game.history.participants.all())
    if not participants:
        return False, False, None

    active_participants = [p for p in participants if not p.defeated and not p.fled]
    if len(active_participants) == 1:
        others = [other for other in participants if other.fled]
        return True, len(others) < len(participants) - 1, active_participants
    elif len(active_participants) > 1:
        return force_end, True, active_participants
    else:
        return True, True, None


def consume_staged_plays(game, staged_plays, participant):
    for card_key, payload in staged_plays.items():
        try:
            card_id = int(card_key)
        except (TypeError, ValueError):
            continue
        if not GameCard.objects.filter(pk=card_id, game_id=game.id, user_id=participant.id).exists():
            continue
        participant.playCard(
            card_id,
            int(payload["laneValue"]),
            payload["flipFaceUp"],
            sourceLane=payload["sourceLane"],
            sourceOrdinal=payload["sourceOrdinal"],
        )


def game_seat(game_id, player_id):
    game = Game.objects.get(pk=game_id)
    return game, game.history.participants.select_related("player").get(player_id=player_id)


def game_started(game):
    return GameCard.objects.filter(game_id=game.id).exists()


def hand_game_cards(game_id, participant_id):
    return GameCard.objects.filter(
        game_id=game_id, user_id=participant_id, state__lane=0
    ).select_related("state", "card")


def take_board_action(game, participant, action_name, staged_plays, focused_hand_card=None, specials_autochoose=True):
    ensure_game_initialized(game)
    if focused_hand_card in FOCUSED_HAND_CARD_RANGE:
        participant.focusedHandCard = focused_hand_card
        participant.save(update_fields=["focusedHandCard"])
    return perform_board_action(game, participant, action_name, staged_plays, specials_autochoose)


def starts_enemy_phase(action_name, error_message, timeline_steps):
    return (action_name == "end_turn" and not error_message) or (
        action_name == "draw" and bool(timeline_steps)
    )


def perform_board_action(game, participant, action_name, staged_plays, specials_autochoose=True):
    error_message = ""
    action_plays = []
    timeline_steps = []
    pending_special = game.pendingSpecial
    try:
        if action_name == "continue_special":
            if pending_special is None:
                error_message = "No special is waiting for input."
            else:
                timeline_steps = resume_pending_special(game, pending_special)
        elif pending_special is not None:
            error_message = SPECIAL_WAITING_MESSAGE
        else:
            consume_staged_plays(game, staged_plays, participant)
            if action_name == "draw":
                action_plays, timeline_steps, error_message = resolve_draw(
                    participant, specials_autochoose
                )
            elif action_name == "end_turn":
                participant.resetTurn()
            elif action_name == "play":
                pass
            else:
                error_message = "Unknown action."
    except Exception as action_error:
        error_message = str(action_error)
    return action_plays, timeline_steps, error_message


def resolve_draw(participant, specials_autochoose=True):
    next_deck_card = participant.getNextDeckCard()
    source_lane = next_deck_card.state.lane if next_deck_card else None
    source_ordinal = next_deck_card.state.laneOrdinal if next_deck_card else None
    drawn_card = participant.drawCard()
    action_plays = []
    timeline_steps = []
    if drawn_card is None:
        return action_plays, timeline_steps, f"No cards left in {participant}'s deck."

    action_plays.append({
        "cardId": str(drawn_card.id),
        "participantId": participant.id,
        "laneValue": 0,
        "sourceLane": source_lane,
        "sourceOrdinal": source_ordinal,
        "flipFaceUp": False,
    })
    if participant.getNextDeckCard() is None:
        if specials_autochoose:
            timeline_steps = resolve_special_sequence(participant)
        else:
            pause_special_sequence(participant)
    return action_plays, timeline_steps, ""


def resolve_special_sequence(participant):
    timeline = []
    run_specials(participant, timeline)
    from MMM.special_timeline import build_shuffle_step
    timeline.extend(build_shuffle_step(participant))
    participant.shuffleBoard()
    participant.resetTurn()
    return timeline


def pause_special_sequence(participant):
    game = participant.getGame()
    game.pendingSpecial = participant
    game.save(update_fields=["pendingSpecial"])


def resume_pending_special(game, participant):
    timeline = resolve_special_sequence(participant)
    game.pendingSpecial = None
    game.save(update_fields=["pendingSpecial"])
    return timeline


def run_specials(participant, timeline=None):
    int_count, spd_count, vis_count, res_count, tactics, power, influence = participant.getStats()
    response = ""
    game = participant.getGame()
    if int_count >= spd_count and int_count >= vis_count and int_count >= res_count:
        run_int_special(participant, int_count, timeline)
        if game_outcome(game)[0]:
            return

    int_count, spd_count, vis_count, res_count, tactics, power, influence = participant.getStats()

    if spd_count >= int_count and spd_count >= vis_count and spd_count >= res_count:
        response = run_spd_special(participant, spd_count, power, timeline=timeline)
        if game_outcome(game)[0]:
            return

    if response == "" and vis_count >= int_count and vis_count >= spd_count and vis_count >= res_count:
        response = run_vis_special(participant, vis_count, timeline=timeline)
        if game_outcome(game)[0]:
            return

    if response == "" and res_count >= int_count and res_count >= spd_count and res_count >= vis_count:
        run_res_special(participant, res_count, timeline)


def run_int_special(participant, count, timeline=None):
    from MMM.special_timeline import build_int_timeline
    hand_cards = list(hand_game_cards(participant.getGame().id, participant.id))
    random.shuffle(hand_cards)
    chosen = hand_cards[:min(count, len(hand_cards))]
    played_cards = [{"cardId": card.id, "sourceOrdinal": card.state.laneOrdinal} for card in chosen]
    for card in chosen:
        participant.playCard(card.id, flipFaceUp=True, specialClause=True)
    if timeline is not None:
        build_int_timeline(participant, count, timeline, played_cards=played_cards)


def run_spd_special(participant, speed, power, opponent_id=None, timeline=None):
    from MMM.special_timeline import build_shuffle_step, build_spd_timeline
    opponent = participant.getGame().history.participants.exclude(id=participant.id).filter(defeated=False, fled=False).first()
    if opponent_id is not None:
        opponent = participant.getGame().history.participants.get(id=opponent_id)
    if opponent is None:
        return ""
    opponent_int, opponent_spd, opponent_vis, opponent_res, opponent_tactics, opponent_power, opponent_influence = opponent.getStats()

    steps = timeline if timeline is not None else []
    if opponent_power < power:
        response = build_spd_timeline(participant, speed, power, opponent, steps)
        run_specials(opponent, timeline)
        steps.extend(build_shuffle_step(opponent))
        opponent.shuffleBoard()
        return response
    if opponent_spd < speed:
        participant.flee()
    return build_spd_timeline(participant, speed, power, opponent, steps)


def run_vis_special(participant, viciousness, opponent_id=None, timeline=None):
    from MMM.special_timeline import build_vis_timeline
    opponent = participant.getGame().history.participants.exclude(id=participant.id).filter(defeated=False, fled=False).first()
    if opponent_id is not None:
        opponent = participant.getGame().history.participants.get(id=opponent_id)
    if opponent is None:
        return ""
    opponent_int, opponent_spd, opponent_vis, opponent_res, opponent_tactics, opponent_power, opponent_influence = opponent.getStats()

    new_trusted_res_card = None
    new_trusted_res_cards = get_trustable_cards(participant, [4])
    if len(new_trusted_res_cards) > 0:
        new_trusted_res_card = new_trusted_res_cards[0]
    if new_trusted_res_card is None:
        outcome = "drain"
        participant.defeated = True
        participant.save()
    elif opponent_res < viciousness:
        outcome = "win"
        opponent.defeated = True
        opponent.save()
    else:
        outcome = "fail"
    if new_trusted_res_card is not None:
        new_trusted_res_card.state.trust()
        new_trusted_res_card.state.save()
    steps = timeline if timeline is not None else []
    return build_vis_timeline(participant, viciousness, opponent, steps, outcome, new_trusted_res_card)


def run_res_special(participant, count, timeline=None):
    from MMM.special_timeline import build_res_timeline
    new_cards = get_trustable_cards(participant)
    chosen_ids = []
    if new_cards:
        random.shuffle(new_cards)
        chosen = new_cards[:min(count, len(new_cards))]
        chosen_ids = [card.id for card in chosen]
        for new_card in chosen:
            new_card.state.trust()
            new_card.state.save()
    if timeline is not None:
        build_res_timeline(participant, count, timeline, card_ids=chosen_ids)


def get_trustable_cards(participant, lane_numbers=(1, 2, 3, 4)):
    trustable_cards = []
    for lane_number in lane_numbers:
        lane_cards = GameCard.objects.filter(game_id=participant.getGame().id, user_id=participant.id, state__lane=lane_number, state__trusted=False, state__faceDown=False).order_by("state__laneOrdinal")
        trustable_cards += lane_cards
    return trustable_cards


def run_bot_turn(game, human_player_id, specials_autochoose=True):
    bot_participants = game.history.participants.exclude(player_id=human_player_id).filter(computerControlled=True)
    bot_actions = []
    bot_timelines = []
    for bot_participant in bot_participants:
        hand_card = hand_game_cards(game.id, bot_participant.id).first()
        if hand_card is None:
            next_deck_card = bot_participant.getNextDeckCard()
            if bot_participant.drawCard() is not None:
                bot_actions.append(
                    {
                        "participantId": bot_participant.id,
                        "playerId": bot_participant.player_id,
                        "cardId": next_deck_card.id,
                        "laneValue": 0,
                        "sourceLane": next_deck_card.state.lane,
                        "sourceOrdinal": next_deck_card.state.laneOrdinal,
                        "flipFaceUp": False,
                    }
                )
                if bot_participant.getNextDeckCard() is None:
                    if specials_autochoose:
                        bot_timelines.extend(resolve_special_sequence(bot_participant))
                    else:
                        pause_special_sequence(bot_participant)
                        return bot_actions, bot_timelines
                hand_card = hand_game_cards(game.id, bot_participant.id).first()
        if hand_card is not None:
            source_lane = hand_card.state.lane
            source_ordinal = hand_card.state.laneOrdinal
            played_card = bot_participant.playCard(hand_card.id, flipFaceUp=True)
            bot_actions.append(
                {
                    "participantId": bot_participant.id,
                    "playerId": bot_participant.player_id,
                    "cardId": played_card.id,
                    "laneValue": played_card.state.lane,
                    "sourceLane": source_lane,
                    "sourceOrdinal": source_ordinal,
                    "flipFaceUp": not played_card.state.faceDown,
                }
            )
        bot_participant.resetTurn()
    return bot_actions, bot_timelines


def run_enemy_phase(game, human_player_id, specials_autochoose=True):
    """None when the game is over or a special waits; the round advances even when the bot turn raises."""
    if game_outcome(game)[0] or game.pendingSpecial is not None:
        return None
    try:
        return run_bot_turn(game, human_player_id, specials_autochoose)
    finally:
        game.roundNumber = max(game.roundNumber, 1) + 1
        game.save(update_fields=["roundNumber"])
        game.refresh_from_db(fields=["pendingSpecial"])
