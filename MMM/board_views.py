from django.shortcuts import redirect, render
from django.urls import reverse

from .battle_rules import (
    game_outcome,
    game_seat,
    game_started,
    run_enemy_phase,
    starts_enemy_phase,
    take_board_action,
)
from .board_presentation import (
    battle_boards,
    board_controls,
    card_flight_plays,
    mark_blocked_hand_cards,
    stage_loading_animations,
)
from .play_cookies import (
    TURN_PHASE_COOKIE,
    clear_play_cookies,
    cookie_play_animations,
    cookie_staged_plays,
    turn_phase_after_board_view,
    write_turn_phase,
)
from .session_preferences import card_zoom_enabled, shortcut_hold_ms, specials_autochoose


def _render_board(request, game, participant, finished, turn_phase, action_plays, timeline_steps, error_message, stage_cookie_plays):
    board_url = reverse("MMM:viewBoard", args=(game.id, participant.player_id))
    result_url = reverse("MMM:viewResult", args=(game.id, participant.player_id))
    own_board, enemy_boards = battle_boards(game, participant, timeline_steps)
    if stage_cookie_plays:
        stage_loading_animations(
            [(participant.id, own_board)]
            + [(enemy_board["participant"].id, enemy_board) for enemy_board in enemy_boards],
            action_plays + cookie_play_animations(request.COOKIES, game),
            timeline_steps,
        )
    turn_allowances = participant.getTurnAllowances()
    controls = board_controls(turn_phase, game.pendingSpecial is not None, turn_allowances)
    mark_blocked_hand_cards(own_board["handCards"], controls["playBlockedTitle"])
    context = {
        "player_id": participant.player_id,
        "player": participant.player,
        "current_participant": participant,
        "game": game,
        "error_message": error_message,
        "actionUrl": reverse("MMM:boardAction", args=(game.id, participant.player_id)),
        "handCards": own_board["handCards"],
        "handFans": own_board["handFans"],
        "ownLaneRows": own_board["laneRows"],
        "ownDeckCount": own_board["deckCount"],
        "ownDeckStack": own_board["deckStack"],
        "ownDeckIndicators": own_board["deckIndicators"],
        "turnAllowances": turn_allowances,
        "enemyBoards": enemy_boards,
        "turnPhase": turn_phase,
        "pendingSpecial": game.pendingSpecial,
        **controls,
        "nextUrl": result_url if finished and turn_phase != "playerMoves" else board_url,
        "actionPlays": action_plays,
        "timelineSteps": timeline_steps,
        "cardZoomEnabled": card_zoom_enabled(request.session),
        "shortcutHoldMs": shortcut_hold_ms(request.session),
    }
    response = render(request, "MMM/battle/viewBoard.jinja2", context)
    if stage_cookie_plays:
        clear_play_cookies(response, request.COOKIES, board_url)
    return response


def viewBoard(request, game_id, player_id):
    game, participant = game_seat(game_id, player_id)
    if not game_started(game):
        return redirect(reverse("MMM:viewGameAsPlayer", args=(game_id, player_id)))
    board_url = reverse("MMM:viewBoard", args=(game_id, player_id))
    turn_phase = request.COOKIES.get(TURN_PHASE_COOKIE, "")

    bot_actions, bot_timeline, error_message = [], [], ""
    if turn_phase == "enemy":
        try:
            bot_actions, bot_timeline = run_enemy_phase(
                game, player_id, specials_autochoose(request.session)
            ) or ([], [])
        except Exception as bot_error:
            error_message = str(bot_error)

    finished = game_outcome(game)[0]
    if finished and turn_phase != "enemy":
        response = redirect(reverse("MMM:viewResult", args=(game_id, player_id)))
        if TURN_PHASE_COOKIE in request.COOKIES:
            write_turn_phase(response, board_url, "")
        return response

    response = _render_board(
        request,
        game,
        participant,
        finished,
        turn_phase,
        card_flight_plays(bot_actions),
        bot_timeline,
        error_message,
        stage_cookie_plays=turn_phase == "enemy",
    )
    next_turn_phase = turn_phase_after_board_view(turn_phase, finished)
    if next_turn_phase is not None:
        write_turn_phase(response, board_url, next_turn_phase)
    return response


def boardAction(request, game_id, player_id):
    if request.method != "POST":
        return redirect(reverse("MMM:viewBoard", args=(game_id, player_id)))
    game, participant = game_seat(game_id, player_id)
    action_name = request.POST.get("action", "")
    focused_hand_card = request.POST.get("focused_hand_card", "")

    action_plays, timeline_steps, error_message = take_board_action(
        game,
        participant,
        action_name,
        cookie_staged_plays(request.COOKIES, game),
        int(focused_hand_card) if focused_hand_card.isdigit() else None,
        specials_autochoose(request.session),
    )
    game.refresh_from_db()
    participant.refresh_from_db()
    enemy_phase_starts = starts_enemy_phase(action_name, error_message, timeline_steps)
    response = _render_board(
        request,
        game,
        participant,
        game_outcome(game)[0],
        "playerMoves" if enemy_phase_starts or timeline_steps else "",
        action_plays,
        timeline_steps,
        error_message,
        stage_cookie_plays=True,
    )
    if enemy_phase_starts:
        write_turn_phase(response, reverse("MMM:viewBoard", args=(game_id, player_id)), "enemy")
    return response


def viewResult(request, game_id, player_id):
    game, participant = game_seat(game_id, player_id)
    finished, win, last_participants = game_outcome(game)
    if not finished:
        return redirect(reverse("MMM:viewBoard", args=(game_id, player_id)))
    if last_participants:
        outcome = f"{'winners' if win else 'losers'}: " + ", ".join(
            last_participant.player.name for last_participant in last_participants
        )
    else:
        outcome = "The game ended in a draw."
    context = {
        "player": participant.player,
        "game": game,
        "outcome": outcome,
        "participantRows": [
            {"name": battler.player.name, "lastStanding": battler in (last_participants or [])}
            for battler in game.history.participants.select_related("player")
        ],
        "playAgainUrl": reverse("MMM:viewPlayer", args=(player_id,)),
    }
    return render(request, "MMM/battle/viewResult.jinja2", context)
