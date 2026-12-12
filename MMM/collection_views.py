from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.http import HttpResponseForbidden
from django.shortcuts import render
from django.urls import reverse

from .account_access import is_admin_account
from .collection import (
    admin_overview,
    card_type_name,
    first_card_ownership,
    owned_card_sort,
    owned_card_sort_controls,
    owned_cards,
    player_challenges,
)
from .models import Card, Player


def index(request):
    if not request.user.is_authenticated:
        return redirect_to_login(reverse("MMM:index"))
    if not is_admin_account(request.user):
        return HttpResponseForbidden(
            "The admin area is accessible only to the designated admin account."
        )
    context = {
        **admin_overview(),
        "dashboardEnabled": settings.DASHBOARD_ENABLED,
    }
    return render(request, "MMM/index.jinja2", context)


def viewPlayer(request, player_id):
    player = Player.objects.get(pk=player_id)
    active_sort = owned_card_sort(request.GET.get("sort"))
    context = {
        "player": player,
        "cardOwner": first_card_ownership(player.id),
        "ownedCards": owned_cards(player, active_sort),
        "sortControls": owned_card_sort_controls(player, active_sort),
        "challenges": player_challenges(player),
        "returnURL": reverse("MMM:home"),
        "error_message": "",
    }
    return render(request, "MMM/viewPlayer.jinja2", context)


def viewCard(request, card_id):
    card = Card.objects.get(pk=card_id)
    context = {
        "card": card,
        "cardType": card_type_name(card),
        "symbols": list(card.symbols.all()),
        "ownerships": list(card.ownerHistory.select_related("cardOwner")),
        "returnURL": reverse("MMM:home"),
        "error_message": "",
    }
    return render(request, "MMM/viewCard.jinja2", context)
