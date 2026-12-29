from django.urls import path

from . import api_views
from . import board_views
from . import challenge_views
from . import collection_views
from . import dashboard_views
from . import demo_views
from . import idea_views
from . import report_views

app_name = "MMM"
urlpatterns = [
    path("admin/", collection_views.index, name="index"),

    path("dashboard/", dashboard_views.dashboard, name="dashboard"),
    path("dashboard/steering/", dashboard_views.saveSteering, name="saveSteering"),
    path("dashboard/idea/", dashboard_views.captureIdea, name="captureIdea"),
    path(
        "dashboard/candidate-text/",
        dashboard_views.saveCandidateText,
        name="saveCandidateText",
    ),
    path(
        "dashboard/candidate-accept/",
        dashboard_views.acceptCandidate,
        name="acceptCandidate",
    ),
    path(
        "dashboard/candidate-deny/",
        dashboard_views.denyCandidate,
        name="denyCandidate",
    ),
    path(
        "dashboard/planning-priority/",
        dashboard_views.togglePlanningPriority,
        name="togglePlanningPriority",
    ),
    path("dashboard/goal-order/", dashboard_views.saveGoalOrder, name="saveGoalOrder"),
    path("dashboard/rule-order/", dashboard_views.saveRuleOrder, name="saveRuleOrder"),
    path("dashboard/candidate-order/", dashboard_views.saveCandidateOrder, name="saveCandidateOrder"),
    path("dashboard/delete-goals/", dashboard_views.deleteGoals, name="deleteGoals"),
    path("dashboard/create-goal/", dashboard_views.createGoal, name="createGoal"),
    path("dashboard/file/", dashboard_views.saveFile, name="saveFile"),
    path("dashboard/prompt/", dashboard_views.sendPrompt, name="sendPrompt"),
    path("dashboard/ask-critic/", dashboard_views.askCritic, name="askCritic"),
    path("dashboard/publish-changes/", dashboard_views.publishChanges, name="publishChanges"),
    path("dashboard/return-to-main/", dashboard_views.returnToMain, name="returnToMain"),
    path("dashboard/merge-pr/", dashboard_views.mergePullRequest, name="mergePullRequest"),
    path("dashboard/deploy/", dashboard_views.deployProduction, name="deployProduction"),
    path(
        "dashboard/session/<str:session_id>/",
        dashboard_views.sessionHistory,
        name="sessionHistory",
    ),
    path(
        "dashboard/session/<str:session_id>/reply/",
        dashboard_views.replyToSession,
        name="replyToSession",
    ),
    path(
        "dashboard/session/<str:session_id>/answer/",
        dashboard_views.answerSessionRequest,
        name="answerSessionRequest",
    ),

    path("", demo_views.home, name="home"),
    path("title/", demo_views.titlePage, name="titlePage"),
    path("play/", demo_views.play, name="play"),
    path("deck/", demo_views.deckPage, name="deckPage"),
    path("deck/team/", demo_views.pickDeckTeam, name="pickDeckTeam"),
    path("deck/name/", demo_views.renameDeckPlayer, name="renameDeckPlayer"),
    path("settings/", demo_views.demoSettings, name="demoSettings"),
    path("settings/zoom/", demo_views.toggleCardZoom, name="toggleCardZoom"),
    path("settings/hold/", demo_views.setShortcutHold, name="setShortcutHold"),
    path("settings/specials/", demo_views.toggleSpecialsAutochoose, name="toggleSpecialsAutochoose"),
    path("settings/sounds/", demo_views.toggleSounds, name="toggleSounds"),
    path(
        "settings/user-reports/",
        report_views.toggleUserReports,
        name="toggleUserReports",
    ),

    path("report/", report_views.submitUserReport, name="submitUserReport"),

    path("idea/", idea_views.captureUserIdea, name="captureUserIdea"),
    path("idea/edit/", idea_views.saveUserIdea, name="saveUserIdea"),
    path("idea/remove/", idea_views.removeUserIdea, name="removeUserIdea"),

    path("player/<int:player_id>/", collection_views.viewPlayer, name="viewPlayer"),

    path("card/<int:card_id>/", collection_views.viewCard, name="viewCard"),

    path("game/reset/", challenge_views.resetGames, name="resetGames"),

    path("game/<int:game_id>/", challenge_views.viewGame, name="viewGame"),
    path("game/initialize/", challenge_views.initializeGame, name="initializeGame"),
    path("game/create/<int:player_id>/", challenge_views.createGame, name="createGame"),
    path("game/<int:game_id>/<int:player_id>/", challenge_views.viewGameAsPlayer, name="viewGameAsPlayer"),
    path("game/<int:game_id>/<int:player_id>/confirm", challenge_views.confirmChallenge, name="confirmChallenge"),
    path("game/<int:game_id>/board/<int:player_id>/", board_views.viewBoard, name="viewBoard"),
    path("game/<int:game_id>/board/<int:player_id>/action/", board_views.boardAction, name="boardAction"),
    path("game/<int:game_id>/result/<int:player_id>/", board_views.viewResult, name="viewResult"),

    path("api/schema/", api_views.openapi_schema, name="apiSchema"),
    path("api/docs/", api_views.swagger_ui, name="apiSwaggerUI"),
    path("api/games/reset/", api_views.api_reset_games, name="apiResetGames"),
    path("api/games/<int:game_id>/board/<int:player_id>/", api_views.api_board_state, name="apiBoardState"),
    path("api/games/<int:game_id>/board/<int:player_id>/play/", api_views.api_play_cards, name="apiPlayCardsAction"),
    path("api/games/<int:game_id>/board/<int:player_id>/draw/", api_views.api_draw_card, name="apiDrawCardAction"),
    path("api/games/<int:game_id>/board/<int:player_id>/end-turn/", api_views.api_end_turn, name="apiEndTurnAction"),
]
