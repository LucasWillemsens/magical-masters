from .models import Card, CardOwnerHistory, Deck, Game, Player


def create_challenge(player_id):
    """None when the player owns no cards to challenge with."""
    if not CardOwnerHistory.objects.filter(cardOwner_id=player_id).exists():
        return None
    new_game = Game.createHumanChallenge(player_id=player_id)
    new_game.save()
    return new_game


def challenge_choices(player_id):
    card_owner = CardOwnerHistory.objects.filter(cardOwner_id=player_id).first()
    return {
        "cardOwner": card_owner,
        "decks": list(Deck.objects.filter(player_id=player_id)),
        "startingCards": list(card_owner.card.all()) if card_owner else [],
        "players": Player.objects.exclude(id=player_id),
    }


def initialize_challenge(game_id, challenger_id, opponent_id, starting_deck_choice, starting_card_id):
    """Seat the challenger with the chosen (or a new) deck and a bot opponent; challenging yourself picks another player."""
    if starting_deck_choice == "New":
        deck = Deck.create(player_id=challenger_id)
    else:
        deck = Deck.objects.get(pk=int(starting_deck_choice))

    starting_card = Card.objects.get(pk=starting_card_id)
    if not deck.cards.filter(pk=starting_card_id).exists():
        deck.cards.add(starting_card)

    game = Game.objects.get(pk=game_id)
    human_participant = game.history.addHumanChallenger(challenger_id, starting_card_id, deck.id)

    if opponent_id == challenger_id:
        fallback_opponent = Player.objects.exclude(id=challenger_id).first()
        if fallback_opponent is None:
            raise Exception("no opponent available")
        opponent_id = fallback_opponent.id

    robot_participant = game.history.addRobotChallenger(opponent_id)
    if game.title == "new challenge":
        game.title = f"{human_participant.player.name} vs {robot_participant.player.name}"
        game.save(update_fields=["title"])
    return game
