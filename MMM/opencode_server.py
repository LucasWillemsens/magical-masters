import base64
import json
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlencode

from django.utils.timezone import localtime, now

from .dashboard_data import day_stamp, working_repo

SERVER_TIMEOUT_SECONDS = 2.5

USAGE_METER_KEYS = (("Rolling", "rolling"), ("Weekly", "weekly"), ("Monthly", "monthly"))


def opencode_service_path():
    return Path.home() / ".local/state/opencode/service.json"


def server_report():
    report = {}
    for key, read in (
        ("runningSessions", _running_sessions),
        ("tokenUsage", _token_usage),
        ("usageLimits", _usage_limits),
    ):
        try:
            report[key] = read()
        except (OSError, ValueError, KeyError, TypeError):
            report[key] = None
    return report


def send_prompt(prompt_text, session_id="", agent="", title=""):
    if not session_id:
        payload = {"location": {"directory": str(working_repo())}}
        if agent:
            payload["agent"] = agent
        if title:
            payload["title"] = title
        session_id = _request_json("/api/session", "POST", payload=payload)["data"]["id"]
    _request_json(
        f"/api/session/{quote(session_id, safe='')}/prompt",
        "POST",
        payload={"text": prompt_text},
    )
    return session_id


def session_activity(session_id, family):
    """Whether the session runs and what it or its subagent sessions wait for; None when the server is unreachable."""
    location = {"location[directory]": str(working_repo())}
    try:
        running = session_id in _request_json("/api/session/active")["data"]
        permissions = _request_json("/api/permission/request", query=location)["data"]
        forms = _request_json("/api/form", query=location)["data"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return {
        "running": running,
        "requests": [
            {**request, "kind": kind, "sessionTitle": family[request["sessionID"]]}
            for kind, requests in (("permission", permissions), ("form", forms))
            for request in requests
            if request["sessionID"] in family
        ],
    }


def answer_request(request, posted):
    """Raises ValueError when the posted fields do not answer the pending request."""
    path = (
        f"/api/session/{quote(request['sessionID'], safe='')}"
        f"/{request['kind']}/{quote(request['id'], safe='')}"
    )
    decision = posted.get("decision", "")
    if request["kind"] == "form" and decision == "dismiss":
        _request_json(path, "DELETE")
    elif request["kind"] == "form":
        _request_json(
            f"{path}/reply", "POST", payload={"answer": _form_answer(request["fields"], posted)}
        )
    elif decision in ("once", "always", "reject"):
        payload = {"decision": decision}
        message = posted.get("message", "").strip()
        if decision == "reject" and message:
            payload["message"] = message
        _request_json(f"{path}/reply", "POST", payload=payload)
    else:
        raise ValueError("Choose whether to allow or reject the request.")


def refusal_message(refusal):
    try:
        return json.loads(refusal.read().decode())["message"]
    except (ValueError, KeyError, TypeError):
        return f"HTTP {refusal.code}"


def _form_answer(fields, posted):
    answer = {}
    for field in fields:
        key, kind = field["key"], field["type"]
        asked = all(
            (answer.get(condition["key"]) == condition["value"]) == (condition["op"] == "eq")
            for condition in field.get("when") or []
        )
        if not asked:
            continue
        if field.get("hidden"):
            if "default" in field:
                answer[key] = field["default"]
            continue
        chosen = [value for value in posted.getlist(f"field-{key}") if value.strip()]
        typed = posted.get(f"custom-{key}", "").strip()
        if typed:
            chosen = chosen + [typed] if kind == "multiselect" else [typed]
        if not chosen:
            if field.get("required") or kind == "external":
                raise ValueError(f"Answer \"{field.get('title') or key}\" first.")
        elif kind == "multiselect":
            answer[key] = chosen
        elif kind in ("boolean", "external"):
            answer[key] = chosen[0] == "true"
        elif kind == "integer":
            answer[key] = int(chosen[0])
        elif kind == "number":
            answer[key] = float(chosen[0])
        else:
            answer[key] = chosen[0]
    if not answer:
        raise ValueError("Answer at least one question first.")
    return answer


def _request_json(path, method="GET", query=None, payload=None):
    service = json.loads(opencode_service_path().read_text())
    url = f"{service['url'].rstrip('/')}{path}"
    if query is not None:
        url += "?" + urlencode(query)
    credentials = base64.b64encode(f"opencode:{service['password']}".encode()).decode()
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Authorization": f"Basic {credentials}"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=SERVER_TIMEOUT_SECONDS) as response:
        body = response.read().decode()
    return json.loads(body) if body else None


def _running_sessions():
    running_ids = _request_json("/api/session/active")["data"]
    briefs = []
    for session_id in sorted(running_ids):
        try:
            info = _request_json(f"/api/session/{session_id}")["data"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if (info.get("location") or {}).get("directory") != str(working_repo()):
            continue
        tokens = info["tokens"]
        briefs.append(
            {
                "id": session_id,
                "title": info.get("title") or "(untitled)",
                "agent": info.get("agent") or "",
                "model": (info.get("model") or {}).get("id", ""),
                "timeUpdated": _epoch_moment(info["time"]["updated"]),
                "tokenCount": _token_count_text(
                    tokens["input"] + tokens["output"] + tokens["reasoning"]
                ),
            }
        )
    briefs.sort(key=lambda brief: brief["timeUpdated"], reverse=True)
    return briefs


def _token_usage():
    periods = []
    anthropic_periods = []
    anthropic_used = False
    for label, range_from, range_to in _usage_ranges():
        stats = _request_json(
            "/api/experimental/session/stats",
            query={"from": _epoch_ms(range_from), "to": _epoch_ms(range_to), "tools": "none"},
        )["data"]
        periods.append(_usage_row(label, stats["tokens"], stats["cost"]))
        anthropic_models = [
            model for model in stats["models"] if model["model"]["providerID"] == "anthropic"
        ]
        anthropic_tokens = {
            "input": sum(model["tokens"]["input"] for model in anthropic_models),
            "output": sum(model["tokens"]["output"] for model in anthropic_models),
            "reasoning": sum(model["tokens"]["reasoning"] for model in anthropic_models),
            "cache": {"read": sum(model["tokens"]["cache"]["read"] for model in anthropic_models)},
        }
        anthropic_cost = sum(model["cost"] for model in anthropic_models)
        anthropic_used = anthropic_used or any(model["steps"] for model in anthropic_models)
        anthropic_periods.append(_usage_row(label, anthropic_tokens, anthropic_cost))
    return {
        "periods": periods,
        "anthropicPeriods": anthropic_periods if anthropic_used else [],
    }


def _usage_row(label, tokens, cost):
    return {
        "label": label,
        "input": _token_count_text(tokens["input"]),
        "output": _token_count_text(tokens["output"]),
        "reasoning": _token_count_text(tokens["reasoning"]),
        "cacheRead": _token_count_text(tokens["cache"]["read"]),
        "cost": _cost_text(cost),
    }


def _usage_limits():
    payload = _request_json("/api/experimental/usage/limits")["data"]
    go = payload.get("go") or {}
    meters = []
    for label, key in USAGE_METER_KEYS:
        meter = go.get(key)
        if meter is None:
            continue
        meters.append(
            {
                "label": label,
                "percent": int(round(meter["percent"])),
                "limited": bool(meter["limited"]),
                "resets": day_stamp(_epoch_moment(meter["resetsAt"])),
            }
        )
    budgets = [
        {
            "spent": _cost_text(budget["spent"]),
            "limit": _cost_text(budget["limit"]),
            "resets": day_stamp(_epoch_moment(budget["resetsAt"])),
        }
        for budget in payload.get("budgets") or []
    ]
    workspace = payload.get("workspace") or {}
    return {
        "workspace": workspace.get("name") or "",
        "usageUrl": workspace.get("usageURL") or "",
        "meters": meters,
        "budgets": budgets,
    }


def _usage_ranges():
    local_moment = localtime(now())
    midnight = local_moment.replace(hour=0, minute=0, second=0, microsecond=0)
    return [
        ("Today", midnight, local_moment),
        ("This week", midnight - timedelta(days=local_moment.weekday()), local_moment),
        ("This month", midnight.replace(day=1), local_moment),
    ]


def _epoch_moment(epoch_ms):
    return datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.utc)


def _epoch_ms(moment):
    return int(moment.timestamp() * 1000)


def _token_count_text(count):
    if count >= 1_000_000_000:
        return f"{count / 1_000_000_000:.2f}B"
    if count >= 1_000_000:
        return f"{count / 1_000_000:.1f}M"
    if count >= 1_000:
        return f"{count / 1_000:.1f}k"
    return str(int(count))


def _cost_text(cost):
    return f"${cost:.2f}"
