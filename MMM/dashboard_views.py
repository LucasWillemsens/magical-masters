import json
import urllib.error
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.http import HttpResponseBadRequest, HttpResponseForbidden, HttpResponseNotFound
from django.shortcuts import redirect, render
from django.urls import reverse

from . import dashboard_data, open_changes, opencode_server
from .account_access import is_admin_account

OVERVIEW_SESSIONS = 4

SESSION_SENT_NOTES = {
    "prompt": "Prompt sent — this page follows the session as it works.",
    "answer": "Answer sent — the session continues with it.",
}

SESSION_PROBLEMS = {
    "rejected": "The OpenCode server rejected it",
    "unreachable": "The OpenCode server is unreachable",
}


def dashboard(request):
    blocked = _dashboard_gate(request)
    if blocked:
        return blocked
    displayed = dashboard_data.displayed_files()
    candidate_files = dashboard_data.candidate_files()
    for file in candidate_files:
        dashboard_data.priority_colors(file["candidates"])
    mindmap = dashboard_data.mindmap()
    planning_priorities = dashboard_data.planning_priorities()
    show_all_sessions = request.GET.get("sessions", "") == "all"
    sessions = dashboard_data.opencode_sessions(
        max_age_hours=None if show_all_sessions else dashboard_data.SESSION_LISTING_HOURS
    )
    for session in sessions:
        session["url"] = reverse("MMM:sessionHistory", args=[session["id"]])
    server_report = opencode_server.server_report()
    running_sessions = server_report["runningSessions"]
    running_session_ids = {session["id"] for session in running_sessions or []}
    for session in sessions:
        session["running"] = session["id"] in running_session_ids
    for session in running_sessions or []:
        session["url"] = reverse("MMM:sessionHistory", args=[session["id"]])
    goal_details = dashboard_data.details_with_recent_sessions(mindmap["details"])
    for detail in goal_details.values():
        for session in detail["sessions"]:
            session["url"] = reverse("MMM:sessionHistory", args=[session["id"]])
    parked_questions = dashboard_data.parked_questions()
    for question in parked_questions:
        question["replyUrl"] = (
            reverse("MMM:sessionHistory", args=[question["sessionId"]]) + "#sessionReply"
            if question["sessionId"]
            else ""
        )
    done_items = dashboard_data.done_items()
    for item in done_items:
        for session in item["sessions"]:
            session["url"] = reverse("MMM:sessionHistory", args=[session["id"]])
    rules = dashboard_data.rules_files()
    dashboard_data.priority_colors([rule for rule in rules if rule["strictness"] is not None])
    ideas = dashboard_data.ideas()
    running_sessions_by_title = {session["title"]: session for session in running_sessions or []}
    for idea in ideas:
        idea["conversionSession"] = running_sessions_by_title.get(idea["sessionTitle"])
    steering_content = dashboard_data.steering_content()
    overview_candidates = [
        {"title": candidate["title"], "path": file["path"]}
        for file in candidate_files
        for candidate in file["candidates"]
    ]
    saved_path = request.GET.get("saved", "")
    prompted_session_id = request.GET.get("prompted", "")
    prompted_session_name = next(
        (
            session["title"]
            for session in (running_sessions or []) + sessions
            if session["id"] == prompted_session_id
        ),
        prompted_session_id,
    )
    prompt_error = request.GET.get("promptError", "")
    if prompt_error not in ("unreachable", "rejected"):
        prompt_error = ""
    failure_signals = dashboard_data.failure_signals()
    repository_changes = open_changes.repository_changes()
    merged_pull_request = request.GET.get("merged", "")
    if not merged_pull_request.isdigit():
        merged_pull_request = ""
    context = {
        "mindmap": mindmap,
        "mindmapDetailsJson": _json_script_payload(goal_details),
        "memoryFiles": dashboard_data.unplaced_memory_files(),
        "doneItems": done_items,
        "candidateFiles": candidate_files,
        "ideas": ideas,
        "entryDetailsJson": _json_script_payload(
            dashboard_data.entry_details(
                dashboard_data.memory_files(), rules, done_items, candidate_files, ideas
            )
        ),
        "overviewCandidates": overview_candidates,
        "ruleOrderUrl": reverse("MMM:saveRuleOrder"),
        "candidateOrderUrl": reverse("MMM:saveCandidateOrder"),
        "wipGoals": dashboard_data.wip_goals(mindmap),
        "planningPriorities": planning_priorities,
        "recentMemoryEntries": dashboard_data.recent_memory_entries(),
        "rules": rules,
        "contextFiles": dashboard_data.context_files(),
        "agents": dashboard_data.agent_definitions(),
        "sessions": sessions,
        "overviewSessions": sessions[:OVERVIEW_SESSIONS],
        "runningSessions": running_sessions,
        "repositoryChanges": repository_changes,
        "changesToPublish": any(
            changes["available"] and changes["files"] and not changes["problem"]
            for changes in repository_changes
        ),
        "publishingBlocked": open_changes.publishing_blocked(),
        "publishReport": request.session.pop("publishReport", None),
        "publishChangesUrl": reverse("MMM:publishChanges"),
        "returnToMainUrl": reverse("MMM:returnToMain"),
        "pullRequestLists": [
            {
                "key": key,
                "label": repository["label"],
                "pullRequests": dashboard_data.open_pull_requests(repository["path"]),
            }
            for key, repository in open_changes.repositories().items()
        ],
        "productionStatus": dashboard_data.production_status(),
        "deployBlocker": open_changes.deploy_blocker(),
        "mergedPullRequest": merged_pull_request,
        "deployedProduction": request.GET.get("deployed", "") == "true",
        "parkedQuestions": parked_questions,
        "failureSignals": failure_signals,
        "failureSignalsClean": not any(
            group["entries"] or group["unavailable"] for group in failure_signals
        ),
        "tokenUsage": server_report["tokenUsage"],
        "usageLimits": server_report["usageLimits"],
        "sessionsShowAll": show_all_sessions,
        "olderSessionsExist": (
            not show_all_sessions and dashboard_data.has_older_sessions()
        ),
        "allSessionsUrl": reverse("MMM:dashboard") + "?sessions=all#sessions",
        "recentSessionsUrl": reverse("MMM:dashboard") + "#sessions",
        "steeringPreview": next(
            (line.strip() for line in steering_content.splitlines() if line.strip()),
            "",
        ),
        "steeringContent": steering_content,
        "steeringExists": dashboard_data.steering_path().exists(),
        "savedFile": saved_path if saved_path in displayed else "",
        "commitProblem": dashboard_data.dashboard_commit_problem(),
        "promptedSessionName": prompted_session_name,
        "promptError": prompt_error,
        "saveSteeringUrl": reverse("MMM:saveSteering"),
        "captureIdeaUrl": reverse("MMM:captureIdea"),
        "saveIdeaUrl": reverse("MMM:saveUserIdea"),
        "removeIdeaUrl": reverse("MMM:removeUserIdea"),
        "saveCandidateTextUrl": reverse("MMM:saveCandidateText"),
        "acceptCandidateUrl": reverse("MMM:acceptCandidate"),
        "denyCandidateUrl": reverse("MMM:denyCandidate"),
        "togglePlanningPriorityUrl": reverse("MMM:togglePlanningPriority"),
        "saveGoalOrderUrl": reverse("MMM:saveGoalOrder"),
        "deleteGoalsUrl": reverse("MMM:deleteGoals"),
        "createGoalUrl": reverse("MMM:createGoal"),
        "saveFileUrl": reverse("MMM:saveFile"),
        "sendPromptUrl": reverse("MMM:sendPrompt"),
        "askCriticUrl": reverse("MMM:askCritic"),
        "memoryCriticPaths": ",".join(
            entry["path"] for entry in dashboard_data.memory_files()
        ),
        "mergePullRequestUrl": reverse("MMM:mergePullRequest"),
        "deployProductionUrl": reverse("MMM:deployProduction"),
    }
    return render(request, "MMM/dashboard.jinja2", context)


def saveSteering(request):
    blocked = _dashboard_gate(request)
    if blocked:
        return blocked
    if request.method != "POST":
        return redirect(reverse("MMM:dashboard"))
    dashboard_data.save_steering(request.POST.get("steering", ""))
    return redirect(reverse("MMM:dashboard") + "#sessions")


def captureIdea(request):
    blocked = _dashboard_gate(request)
    if blocked:
        return blocked
    if request.method != "POST":
        return redirect(reverse("MMM:dashboard"))
    idea_text = request.POST.get("idea", "").strip()
    if not idea_text:
        return HttpResponseBadRequest("The idea is empty.")
    dashboard_data.capture_idea(idea_text)
    return redirect(reverse("MMM:dashboard") + "#memory")


def saveCandidateText(request):
    blocked = _dashboard_gate(request)
    if blocked:
        return blocked
    if request.method != "POST":
        return redirect(reverse("MMM:dashboard"))
    try:
        dashboard_data.save_candidate_text(
            request.POST.get("path", ""),
            request.POST.get("candidate", ""),
            request.POST.get("text", ""),
        )
    except ValueError as error:
        return HttpResponseBadRequest(str(error))
    return redirect(reverse("MMM:dashboard") + "#memory")


def acceptCandidate(request):
    blocked = _dashboard_gate(request)
    if blocked:
        return blocked
    if request.method != "POST":
        return redirect(reverse("MMM:dashboard"))
    try:
        rule_paths, refused = dashboard_data.accept_candidates(
            request.POST.get("selection", "")
        )
    except ValueError as error:
        return HttpResponseBadRequest(str(error))
    return _candidates_resolved(rule_paths[-1], refused)


def denyCandidate(request):
    blocked = _dashboard_gate(request)
    if blocked:
        return blocked
    if request.method != "POST":
        return redirect(reverse("MMM:dashboard"))
    try:
        refused = dashboard_data.deny_candidates(request.POST.get("selection", ""))
    except ValueError as error:
        return HttpResponseBadRequest(str(error))
    return _candidates_resolved("", refused)


def _candidates_resolved(saved_path, refused):
    dashboard_url = reverse("MMM:dashboard")
    if len(refused) == 1:
        return _deliver_prompt(refused[0]["prompt"], "", "", refused[0]["title"])
    for candidate in refused:
        sent_session_id, problem = _sent_prompt(candidate["prompt"], "", "", candidate["title"])
    if refused:
        outcome = f"promptError={problem}" if problem else f"prompted={quote(sent_session_id)}"
        return redirect(f"{dashboard_url}?{outcome}#sessions")
    saved_query = f"?saved={quote(saved_path)}" if saved_path else ""
    return redirect(f"{dashboard_url}{saved_query}#memory")


def togglePlanningPriority(request):
    blocked = _dashboard_gate(request)
    if blocked:
        return blocked
    if request.method != "POST":
        return redirect(reverse("MMM:dashboard"))
    path = request.POST.get("path", "")
    candidate_title = request.POST.get("candidate", "")
    marked = request.POST.get("mark", "") == "true"
    try:
        if candidate_title:
            dashboard_data.set_candidate_planning_priority(path, candidate_title, marked)
        else:
            dashboard_data.set_rule_planning_priority(path, marked)
    except ValueError as error:
        return HttpResponseBadRequest(str(error))
    section = request.POST.get("from", "")
    if section not in ("memory", "priorities"):
        section = "memory"
    return redirect(reverse("MMM:dashboard") + "#" + section)


def saveRuleOrder(request):
    blocked = _dashboard_gate(request)
    if blocked:
        return blocked
    if request.method != "POST":
        return redirect(reverse("MMM:dashboard"))
    try:
        dashboard_data.save_rule_order(request.POST.get("order", ""))
    except ValueError as error:
        return HttpResponseBadRequest(str(error))
    return redirect(reverse("MMM:dashboard") + "#memory")


def saveCandidateOrder(request):
    blocked = _dashboard_gate(request)
    if blocked:
        return blocked
    if request.method != "POST":
        return redirect(reverse("MMM:dashboard"))
    try:
        dashboard_data.save_candidate_order(
            request.POST.get("path", ""),
            request.POST.get("order", ""),
        )
    except ValueError as error:
        return HttpResponseBadRequest(str(error))
    return redirect(reverse("MMM:dashboard") + "#memory")


def saveGoalOrder(request):
    blocked = _dashboard_gate(request)
    if blocked:
        return blocked
    if request.method != "POST":
        return redirect(reverse("MMM:dashboard"))
    try:
        dashboard_data.save_goal_order(
            request.POST.get("path", ""),
            request.POST.get("order", ""),
        )
    except ValueError as error:
        return HttpResponseBadRequest(str(error))
    return redirect(_mindmap_return_url(request))


def createGoal(request):
    blocked = _dashboard_gate(request)
    if blocked:
        return blocked
    if request.method != "POST":
        return redirect(reverse("MMM:dashboard"))
    try:
        description_path = dashboard_data.create_goal(
            request.POST.get("parent", ""),
            request.POST.get("name", ""),
        )
    except ValueError as error:
        return HttpResponseBadRequest(str(error))
    return redirect(f"{reverse('MMM:dashboard')}?saved={quote(description_path)}#mindmap")


def deleteGoals(request):
    blocked = _dashboard_gate(request)
    if blocked:
        return blocked
    if request.method != "POST":
        return redirect(reverse("MMM:dashboard"))
    try:
        dashboard_data.delete_goals(request.POST.get("paths", ""))
    except ValueError as error:
        return HttpResponseBadRequest(str(error))
    return redirect(_mindmap_return_url(request))


def _mindmap_return_url(request):
    tree = dashboard_data.mindmap()
    level = request.POST.get("level", "")
    if level not in {str(number) for number in tree["levels"]}:
        level = "1"
    focus = request.POST.get("focus", "")
    if focus not in tree["details"]:
        focus = ""
    return f"{reverse('MMM:dashboard')}?level={level}&focus={quote(focus)}#mindmap"


def saveFile(request):
    blocked = _dashboard_gate(request)
    if blocked:
        return blocked
    if request.method != "POST":
        return redirect(reverse("MMM:dashboard"))
    path = request.POST.get("path", "")
    try:
        section = dashboard_data.save_file(path, request.POST.get("content", ""))
    except ValueError as error:
        return HttpResponseBadRequest(str(error))
    return redirect(f"{reverse('MMM:dashboard')}?saved={quote(path)}#{section}")


def sendPrompt(request):
    blocked = _dashboard_gate(request)
    if blocked:
        return blocked
    if request.method != "POST":
        return redirect(reverse("MMM:dashboard"))
    prompt_text = request.POST.get("prompt", "").strip()
    if not prompt_text:
        return HttpResponseBadRequest("The prompt is empty.")
    return _deliver_prompt(
        prompt_text,
        request.POST.get("session", ""),
        request.POST.get("agent", "").strip(),
        request.POST.get("title", "").strip(),
    )


def askCritic(request):
    blocked = _dashboard_gate(request)
    if blocked:
        return blocked
    if request.method != "POST":
        return redirect(reverse("MMM:dashboard"))
    try:
        prompt_text = dashboard_data.memory_critic_prompt(request.POST.get("paths", ""))
    except ValueError as error:
        return HttpResponseBadRequest(str(error))
    return _deliver_prompt(prompt_text, "", "critic", "Memory ladder review")


def _deliver_prompt(prompt_text, session_id="", agent="", title=""):
    sent_session_id, problem = _sent_prompt(prompt_text, session_id, agent, title)
    if problem:
        return redirect(f"{reverse('MMM:dashboard')}?promptError={problem}#sessions")
    return redirect(reverse("MMM:sessionHistory", args=[sent_session_id]) + "?sent=prompt")


def _sent_prompt(prompt_text, session_id="", agent="", title=""):
    """The session the prompt reached and the problem that stopped it, one of them empty."""
    if session_id and not dashboard_data.session_family(session_id):
        return "", "rejected"
    try:
        return opencode_server.send_prompt(prompt_text, session_id, agent, title), ""
    except urllib.error.HTTPError:
        return "", "rejected"
    except (OSError, ValueError, KeyError, TypeError):
        return "", "unreachable"


def publishChanges(request):
    blocked = _dashboard_gate(request)
    if blocked:
        return blocked
    if request.method != "POST":
        return redirect(reverse("MMM:dashboard"))
    message = request.POST.get("message", "").replace("\r\n", "\n").strip()
    destination = request.POST.get("destination", "")
    repositories = open_changes.repositories()
    keys = [key for key in repositories if key in request.POST.getlist("repository")]
    problem = ""
    if request.POST.get("confirm") != "confirmed":
        problem = "Confirm first — nothing was committed."
    elif not message:
        problem = "Write a commit message — nothing was committed."
    elif destination not in ("main", "pull-request"):
        problem = "Choose main or a pull request — nothing was committed."
    elif not keys:
        problem = "Choose at least one repository — nothing was committed."
    results = [{"label": "Open changes", "problem": problem}] if problem else []
    for key in [] if problem else keys:
        result = {"label": repositories[key]["label"], "problem": ""}
        try:
            result.update(
                open_changes.publish(
                    key, request.POST.get(f"fingerprint-{key}", ""), message, destination
                )
            )
        except ValueError as error:
            result["problem"] = f"Not published; every change is still in the checkout. {error}"
        results.append(result)
    failed = any(result["problem"] for result in results)
    request.session["publishReport"] = {
        "results": results,
        "message": message if failed else "",
        "destination": destination if failed else "",
    }
    return redirect(reverse("MMM:dashboard") + "#sessions")


def returnToMain(request):
    blocked = _dashboard_gate(request)
    if blocked:
        return blocked
    if request.method != "POST":
        return redirect(reverse("MMM:dashboard"))
    if request.POST.get("confirm") != "confirmed":
        return HttpResponseBadRequest("Confirm the switch first.")
    try:
        open_changes.return_to_main()
    except ValueError as error:
        return HttpResponseBadRequest(str(error))
    return redirect(reverse("MMM:dashboard") + "#sessions")


def mergePullRequest(request):
    blocked = _dashboard_gate(request)
    if blocked:
        return blocked
    if request.method != "POST":
        return redirect(reverse("MMM:dashboard"))
    if request.POST.get("confirm") != "confirmed":
        return HttpResponseBadRequest(
            "Confirm the merge first — merging cannot be undone."
        )
    repository = open_changes.repositories().get(request.POST.get("repository", ""))
    if repository is None:
        return HttpResponseBadRequest("The merge names no repository of this dashboard.")
    try:
        merged_number = dashboard_data.merge_pull_request(
            repository["path"], request.POST.get("number", "")
        )
    except ValueError as error:
        return HttpResponseBadRequest(str(error))
    return redirect(f"{reverse('MMM:dashboard')}?merged={merged_number}#sessions")


def deployProduction(request):
    blocked = _dashboard_gate(request)
    if blocked:
        return blocked
    if request.method != "POST":
        return redirect(reverse("MMM:dashboard"))
    if request.POST.get("confirm") != "confirmed":
        return HttpResponseBadRequest(
            "Confirm the redeploy first — it rebuilds production from main and swaps"
            " the running server."
        )
    if open_changes.deploy_blocker():
        return HttpResponseBadRequest(open_changes.deploy_blocker())
    try:
        dashboard_data.deploy_production()
    except ValueError as error:
        return HttpResponseBadRequest(str(error))
    return redirect(reverse("MMM:dashboard") + "?deployed=true#sessions")


def sessionHistory(request, session_id):
    blocked = _dashboard_gate(request)
    if blocked:
        return blocked
    return _session_page(
        request, session_id, note=SESSION_SENT_NOTES.get(request.GET.get("sent", ""), "")
    )


def replyToSession(request, session_id):
    blocked = _dashboard_gate(request)
    if blocked:
        return blocked
    session_url = reverse("MMM:sessionHistory", args=[session_id])
    if request.method != "POST":
        return redirect(session_url)
    reply_text = request.POST.get("prompt", "").strip()
    if not reply_text:
        return _session_page(request, session_id, error="The reply is empty.", status=400)
    _, problem = _sent_prompt(reply_text, session_id)
    if problem:
        return _session_page(
            request,
            session_id,
            error=f"{SESSION_PROBLEMS[problem]} — the reply was not sent.",
            draft=reply_text,
            status=409,
        )
    return redirect(session_url + "?sent=prompt")


def answerSessionRequest(request, session_id):
    blocked = _dashboard_gate(request)
    if blocked:
        return blocked
    session_url = reverse("MMM:sessionHistory", args=[session_id])
    if request.method != "POST":
        return redirect(session_url)
    activity = opencode_server.session_activity(
        session_id, dashboard_data.session_family(session_id)
    )
    pending = next(
        (
            pending
            for pending in (activity or {"requests": []})["requests"]
            if pending["id"] == request.POST.get("request", "")
        ),
        None,
    )
    if activity is None:
        problem = f"{SESSION_PROBLEMS['unreachable']} — the answer was not sent."
    elif pending is None:
        problem = "This request is no longer waiting for an answer."
    else:
        try:
            opencode_server.answer_request(pending, request.POST)
            return redirect(session_url + "?sent=answer")
        except urllib.error.HTTPError as refusal:
            problem = (
                f"{SESSION_PROBLEMS['rejected']} — the answer was not sent."
                f" {opencode_server.refusal_message(refusal)}"
            )
        except ValueError as error:
            problem = str(error)
        except OSError:
            problem = f"{SESSION_PROBLEMS['unreachable']} — the answer was not sent."
    return _session_page(request, session_id, error=problem, status=409)


def _session_page(request, session_id, note="", error="", draft="", status=200):
    history = dashboard_data.session_history(session_id)
    if history is None:
        return HttpResponseNotFound(
            "No OpenCode session with this id was found for the working repository."
        )
    return render(
        request,
        "MMM/dashboard_session.jinja2",
        {
            "session": history["session"],
            "outcome": history["outcome"],
            "sessionMessages": history["messages"],
            "activity": opencode_server.session_activity(
                session_id, dashboard_data.session_family(session_id)
            ),
            "note": note,
            "error": error,
            "draft": draft,
            "replyUrl": reverse("MMM:replyToSession", args=[session_id]),
            "answerUrl": reverse("MMM:answerSessionRequest", args=[session_id]),
        },
        status=status,
    )


def _dashboard_gate(request):
    if not settings.DASHBOARD_ENABLED:
        return HttpResponseNotFound("The dashboard is not enabled on this deployment.")
    if not request.user.is_authenticated:
        return redirect_to_login(reverse("MMM:dashboard"))
    if not is_admin_account(request.user):
        return HttpResponseForbidden(
            "The dashboard is accessible only to the designated admin account."
        )
    return None


def _json_script_payload(data):
    return (
        json.dumps(data)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
