from django.shortcuts import redirect, render
from django.urls import reverse

from .battle_rules import ensure_game_initialized, reset_games
from .challenges import challenge_choices, create_challenge, initialize_challenge
from .models import Game, Player


def _render_game_page(request, game, player, extra_context):
    context = {
        "player": player,
        "game": game,
        "challenger": game.history.challenger,
        "battlers": list(game.history.participants.select_related("player")),
        "gameMode": "Free for all!" if game.freeForAll else "Unknown game mode!",
        "roundText": f"Round {game.roundNumber}" if game.roundNumber > 0 else "Game has yet to begin!",
        "returnURL": reverse("MMM:home"),
        "error_message": "",
        **extra_context,
    }
    return render(request, "MMM/viewGame.jinja2", context)


def viewGame(request, game_id):
    return _render_game_page(request, Game.objects.get(pk=game_id), None, {})


def viewGameAsPlayer(request, game_id, player_id):
    game = Game.objects.get(pk=game_id)
    player = Player.objects.get(pk=player_id)
    request.session["player_id"] = player_id
    submit_url = reverse("MMM:confirmChallenge", args=(game.id, player_id))
    return _render_game_page(request, game, player, {"submitUrl": submit_url})


def createGame(request, player_id):
    new_game = create_challenge(player_id)
    if new_game is None:
        return redirect(reverse("MMM:viewPlayer", args=(player_id,)))
    context = {
        **challenge_choices(player_id),
        "newGameId": new_game.id,
        "submitUrl": reverse("MMM:initializeGame"),
        "returnURL": reverse("MMM:viewPlayer", args=(player_id,)),
        "error_message": "",
    }
    return render(request, "MMM/createGame.jinja2", context)


def initializeGame(request):
    if request.method != "POST":
        return redirect(reverse("MMM:home"))
    challenger_id = int(request.POST["challenger"])
    game = initialize_challenge(
        int(request.POST["newGameIdValue"]),
        challenger_id,
        int(request.POST["challengePlayer"]),
        request.POST["startingDeck"],
        int(request.POST["startingCard"]),
    )
    return redirect(reverse("MMM:viewGameAsPlayer", args=(game.id, challenger_id)))


def confirmChallenge(request, game_id, player_id):
    if request.method == "POST":
        ensure_game_initialized(Game.objects.get(pk=game_id))
        return redirect(reverse("MMM:viewBoard", args=(game_id, player_id)))
    return redirect(reverse("MMM:viewGameAsPlayer", args=(game_id, player_id)))


def resetGames(request):
    reset_games()
    return redirect(reverse("MMM:home"))
