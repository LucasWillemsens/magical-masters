"""Django TestCase that saves normalized renders of the main pages to $SNAPSHOT_OUT; run via snapshot.sh."""
import os
import random
import re
from pathlib import Path

from django.test import TestCase
from django.urls import reverse

from MMM.models import BattleParticipant, Card, CardOwnerHistory, Game, GameCard, Player
from MMM.tests import ADMIN_ACCOUNT_EMAIL, _verified_account

OUT = Path(os.environ["SNAPSHOT_OUT"])


class Snapshot(TestCase):
    def save(self, name, response):
        self.assertEqual(response.status_code, 200, name)
        html = response.content.decode()
        html = re.sub(r'name="csrfmiddlewaretoken" value="[^"]*"', 'CSRF', html)
        html = re.sub(r"\d{2} \w+ \d{4} \d{2}:\d{2}", "DATE", html)
        html = re.sub(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+\+00:00", "STAMP", html)
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / f"{name}.html").write_text(html)

    def test_snapshot(self):
        random.seed(7)
        lucas = Player.objects.create(name="Lucas")
        owner = CardOwnerHistory.objects.create(cardOwner=lucas)
        arts = ["", "static", "MMM/profile.jpg"]
        for index in range(30):
            card = Card.objects.create(title=f"C-{index}", artSource=arts[index % 3], cardType=index % 4)
            card.ownerHistory.add(owner)

        self.save("title", self.client.get(reverse("MMM:titlePage")))
        self.save("deck_anon", self.client.get(reverse("MMM:deckPage")))
        response = self.client.post(reverse("MMM:pickDeckTeam"), {"team": "Owlbears"})
        game_page = response["Location"]
        self.save("deck", self.client.get(reverse("MMM:deckPage")))
        self.save("settings", self.client.get(reverse("MMM:demoSettings")))
        self.save("game_as_player", self.client.get(game_page))
        game = Game.objects.latest("id")
        human = Player.objects.get(name="Owlbears")
        self.save("game", self.client.get(reverse("MMM:viewGame", args=[game.id])))
        self.client.post(reverse("MMM:confirmChallenge", args=[game.id, human.id]))
        board_url = reverse("MMM:viewBoard", args=[game.id, human.id])
        action_url = reverse("MMM:boardAction", args=[game.id, human.id])
        self.save("board_fresh", self.client.get(board_url))

        for participant in game.history.participants.all():
            cards = list(GameCard.objects.filter(game=game, user=participant).select_related("state").order_by("id"))
            for index, game_card in enumerate(cards[:6]):
                state = game_card.state
                state.inDeck = False
                state.lane = (index % 5)
                state.laneOrdinal = index
                state.faceDown = index % 3 == 0 and state.lane > 0
                state.trusted = index % 4 == 1 and state.lane > 0
                state.save()
        self.save("board_mid", self.client.get(board_url))
        self.save("board_draw", self.client.post(action_url, {"action": "draw"}))
        self.save("board_end_turn", self.client.post(action_url, {"action": "end_turn", "focused_hand_card": ""}))
        self.save("board_enemy", self.client.get(board_url))
        self.client.cookies.clear()
        self.client.post(reverse("MMM:pickDeckTeam"), {"team": "Owlbears"})
        self.save("player", self.client.get(reverse("MMM:viewPlayer", args=[lucas.id])))
        self.save("player_sorted", self.client.get(reverse("MMM:viewPlayer", args=[human.id]) + "?sort=type"))
        for card in Card.objects.filter(ownerHistory=owner).order_by("id")[:3]:
            self.save(f"card_{card.artSource.replace('/', '_') or 'none'}", self.client.get(reverse("MMM:viewCard", args=[card.id])))

        game.history.participants.all().exclude(player=human).update(defeated=True)
        self.save("result", self.client.get(reverse("MMM:viewResult", args=[game.id, human.id])))

        self.save("create_game", self.client.get(reverse("MMM:createGame", args=[lucas.id])))
        self.client.force_login(_verified_account("paintedpillars", ADMIN_ACCOUNT_EMAIL))
        self.save("index", self.client.get(reverse("MMM:index")))
        self.save("settings_admin", self.client.get(reverse("MMM:demoSettings")))
        self.save("deck_admin", self.client.get(reverse("MMM:deckPage")))
