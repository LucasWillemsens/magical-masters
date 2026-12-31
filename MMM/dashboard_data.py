import hashlib
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings
from django.utils.timezone import localtime, now

from . import main_publishing

SESSION_LISTING_HOURS = 24

SESSION_LINK_DAYS = 7

SESSION_SUMMARY_EXCERPTS = 8

SESSION_SUMMARY_EXCERPT_CHARS = 320

SESSION_SUMMARY_CHARS = 640

SESSION_OUTCOME_EXCERPT_CHARS = 240

SESSION_OUTCOME_CHARS = 20000

MESSAGE_TEXT_CHARS = 4000

OVERVIEW_SUBGOALS = 10

OVERVIEW_MEMORY_ENTRIES = 6

MEMORY_ENTRY_CHARS = 200

MEMORY_ENTRY_FILES = ("scratchpad.md", "lessons.md")

PARKED_QUESTION_MARKER = re.compile(r"(?:#{1,6}\s*|[-*]\s*)?parked question:", re.IGNORECASE)

PROJECT_SOURCES = ("roadmap", "done")

MEMORY_FILE_NAMES = ("scratchpad.md", "lessons.md", "candidates.md")

SECTION_HEADING = "## "

PLANNING_PRIORITY_LINE = "priority: current"

PLANNING_PRIORITY_MARKER = re.compile(r"^priority:\s*current\s*$")

GOAL_ENTRY_LINE = re.compile(r"^- \[([ xX~])\]\s*(.+)$")

GOAL_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

SIZE_ANNOTATION_LINE = re.compile(r"^size:\s*(\S+)\s*$")

SESSIONS_ANNOTATION_LINE = re.compile(r"^Sessions:\s*(.*)$")

BASE10_DIGITS = re.compile(r"^[0-9]+$")

PRIORITY_FIRST_HUE = 12

PRIORITY_LAST_HUE = 235

RULES_FORMAT_SCRIPT = Path(".opencode/skills/rules-management/scripts/rules_format.py")

ACCEPTED_RULE_SCOPE = "repo wide"

KEBAB_WORD_SEPARATORS = re.compile(r"[^a-z0-9]+")

SNAPSHOT_ATTACHMENTS_DIR = "roadmap/attachments"

IDEA_PAGE_LINE = re.compile(r"^- page: \S.*$")

IDEA_GAME_LINE = re.compile(r"^- game: \d+$")

IDEA_SNAPSHOT_LINE = re.compile(r"^- snapshot: \S.*$")

IDEA_AUTHOR_LINE = re.compile(r"^- (?:idea|reported) by .+ at .+$")

IDEA_CONTEXT_LINES_IN_CAPTURE_ORDER = (
    IDEA_PAGE_LINE,
    IDEA_GAME_LINE,
    IDEA_SNAPSHOT_LINE,
    IDEA_AUTHOR_LINE,
)


SESSION_REPORT_SCRIPT = Path("scripts/session_report.py")


def working_repo():
    return Path(settings.WORKING_REPO)


def scaffolding_tool(module_name, relative_script):
    """Loads a tooling script from the working repository; None when that checkout lacks it."""
    script_path = working_repo() / relative_script
    if not script_path.is_file():
        return None
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


DASHBOARD_PUSH_FAILURE_FILE = "mmm-dashboard-push-failure"

DASHBOARD_GIT_TIMEOUT_SECONDS = 60


def commit_dashboard_edit(message, paths):
    """Commits the saved paths that git does not ignore and gets them onto GitHub's main; a failure is kept as a notice."""
    if not settings.DASHBOARD_GIT_COMMITS or not settings.DASHBOARD_GIT_AUTHOR:
        return
    repo = working_repo().resolve()
    relative_paths = [Path(path).resolve().relative_to(repo).as_posix() for path in paths]
    ignored = _git(repo, "check-ignore", "--", *relative_paths, check=False).stdout.splitlines()
    saved_paths = [path for path in relative_paths if path not in ignored]
    unpushed = (
        "Dashboard edits are not pushed — the edit stays an open change in the working checkout;"
        " save it again to retry."
    )
    try:
        with main_publishing.publishing_lock(repo):
            if main_publishing.checked_out_branch(repo) == "main":
                _commit_and_push_main(repo, message, saved_paths)
                return
            try:
                published = main_publishing.publish_paths(
                    repo, saved_paths, message, settings.DASHBOARD_GIT_AUTHOR
                )
            except ValueError as problem:
                main_publishing.keep_notice(repo, saved_paths, f"{unpushed} {problem}")
                return
            if published["unrecorded"]:
                main_publishing.keep_notice(
                    repo,
                    saved_paths,
                    f"GitHub has the save of {', '.join(saved_paths)}, but this checkout could not record it:"
                    f" {published['unrecorded']}.",
                )
    except ValueError as problem:
        main_publishing.keep_notice(repo, saved_paths, f"{unpushed} {problem}")


def _commit_and_push_main(repo, message, relative_paths):
    failure_file = repo / _git(repo, "rev-parse", "--git-path", DASHBOARD_PUSH_FAILURE_FILE).stdout.strip()
    committed_paths = [
        path for path in relative_paths if (repo / path).exists() or _git(repo, "ls-files", "--", path).stdout
    ]
    try:
        if committed_paths:
            _git(repo, "add", "-A", "--", *committed_paths)
            if _git(repo, "diff", "--cached", "--quiet", "--", *committed_paths, check=False).returncode:
                _git(
                    repo, "commit", "--quiet", "--author", settings.DASHBOARD_GIT_AUTHOR,
                    "--message", message, "--", *committed_paths,
                )
    except subprocess.CalledProcessError as error:
        failure_file.write_text(f"git {error.cmd[1]} failed: {error.stderr.strip()}")
        return
    pull = _git(repo, "pull", "--rebase", "--autostash", "--quiet", check=False)
    if pull.returncode:
        if (repo / _git(repo, "rev-parse", "--git-path", "rebase-merge").stdout.strip()).exists():
            _git(repo, "rebase", "--abort", check=False)
        failure_file.write_text(f"git pull --rebase failed: {pull.stderr.strip()}")
        return
    push = _git(repo, "push", "--quiet", "origin", "refs/heads/main:refs/heads/main", check=False)
    if push.returncode:
        failure_file.write_text(f"git push failed: {push.stderr.strip()}")
        return
    failure_file.unlink(missing_ok=True)


def dashboard_commit_problem():
    if not settings.DASHBOARD_GIT_COMMITS:
        return ""
    if not settings.DASHBOARD_GIT_AUTHOR:
        return (
            "Commit author not configured (MMM_DASHBOARD_GIT_AUTHOR) — dashboard saves"
            " are written to the working checkout but not committed or pushed."
        )
    repo = working_repo()
    try:
        failure_file = repo / _git(repo, "rev-parse", "--git-path", DASHBOARD_PUSH_FAILURE_FILE).stdout.strip()
        unpublished = main_publishing.notices(repo)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        return f"git cannot answer in the working checkout: {error}"
    if not failure_file.is_file():
        return unpublished
    return (
        "Dashboard edits are not pushed — committed edits stay local and the next save retries. "
        + f"{failure_file.read_text()} {unpublished}".strip()
    )


def _git(repo, *arguments, check=True):
    return subprocess.run(
        ["git", *arguments],
        cwd=repo,
        capture_output=True,
        text=True,
        timeout=DASHBOARD_GIT_TIMEOUT_SECONDS,
        check=check,
    )


def steering_path():
    return working_repo() / "STEERING.md"


def steering_content():
    steering = steering_path()
    if not steering.exists():
        return ""
    return steering.read_text()


def save_steering(content):
    steering_path().write_text(content)


def ideas_path():
    return working_repo() / "roadmap" / "ideas.md"


def capture_idea(text):
    ideas_file = _append_idea(text)
    heading = text.partition("\n")[0]
    commit_dashboard_edit(f"Dashboard: capture idea '{heading}'", [ideas_file])


def _append_idea(text):
    heading, _, body = text.partition("\n")
    ideas_file = ideas_path()
    ideas_file.parent.mkdir(exist_ok=True)
    content = ideas_file.read_text() if ideas_file.is_file() else ""
    if content and not content.endswith("\n"):
        content += "\n"
    ideas_file.write_text(
        content + f"## {heading}\n" + (body + "\n" if body else "")
    )
    return ideas_file


def capture_user_report(note, page_path, game_id, reporter_name):
    heading, _, body = note.partition("\n")
    context = [f"- page: {page_path}"]
    if game_id is not None:
        context.append(f"- game: {game_id}")
    context.append(
        f"- reported by {reporter_name} at"
        f" {localtime(now()).strftime('%d %B %Y %H:%M')}"
    )
    ideas_file = _append_idea(
        f"User report: {heading}\n"
        + (body + "\n" if body else "")
        + "\n".join(context)
    )
    commit_dashboard_edit(f"Dashboard: capture user report '{heading}'", [ideas_file])


def capture_user_idea(text, page_path, game_id, author_name, page_html):
    heading, _, body = text.partition("\n")
    context = [f"- page: {page_path}"]
    if game_id is not None:
        context.append(f"- game: {game_id}")
    snapshot_path = save_page_snapshot(page_path, page_html)
    if snapshot_path is not None:
        context.append(f"- snapshot: {snapshot_path}")
    context.append(
        f"- idea by {author_name} at"
        f" {localtime(now()).strftime('%d %B %Y %H:%M')}"
    )
    ideas_file = _append_idea(
        f"User idea: {heading}\n"
        + (body + "\n" if body else "")
        + "\n".join(context)
    )
    commit_dashboard_edit(
        f"Dashboard: capture user idea '{heading}'",
        [ideas_file] + ([working_repo() / snapshot_path] if snapshot_path else []),
    )


def save_page_snapshot(page_path, page_html):
    if not page_html.strip():
        return None
    attachments_dir = working_repo() / SNAPSHOT_ATTACHMENTS_DIR
    attachments_dir.mkdir(parents=True, exist_ok=True)
    stamp = localtime(now()).strftime("%Y%m%d-%H%M%S")
    digest = hashlib.sha1(page_html.encode()).hexdigest()[:8]
    file_name = f"{stamp}-{_kebab_name(page_path)}-{digest}.html"
    (attachments_dir / file_name).write_text(page_html)
    return f"{SNAPSHOT_ATTACHMENTS_DIR}/{file_name}"


def user_idea_entries(page_path, author_name):
    ideas_file = ideas_path()
    if not ideas_file.is_file():
        return []
    _, sections = _section_parts(ideas_file.read_text())
    entries = []
    for section in sections:
        title, prose, context = _idea_parts(section)
        if f"- page: {page_path}" not in context.splitlines():
            continue
        if _idea_author(context) != author_name:
            continue
        entries.append({"title": title, "prose": prose})
    return entries


def idea_entry(title, author_name):
    ideas_file = ideas_path()
    if not ideas_file.is_file():
        raise ValueError("roadmap/ideas.md holds no idea with this name.")
    _, sections = _section_parts(ideas_file.read_text())
    matching, own = _idea_section_indices(sections, title, author_name)
    entry_title, prose, context = _idea_parts(sections[own[0] if own else matching[0]])
    return {"title": entry_title, "prose": prose, "author": _idea_author(context)}


def save_idea_text(title, author_name, new_title, prose):
    ideas_file = ideas_path()
    preamble, sections = _section_parts(ideas_file.read_text())
    _, own = _idea_section_indices(sections, title, author_name)
    if not own:
        raise ValueError("roadmap/ideas.md holds no idea with this name.")
    index = own[0]
    if not new_title:
        raise ValueError("The idea's heading must name it.")
    for other_index, section in enumerate(sections):
        if other_index != index and _section_title(section) == new_title:
            raise ValueError("roadmap/ideas.md already holds an idea with this name.")
    _, context = _prose_and_context(sections[index].partition("\n")[2])
    trailing_newlines = len(sections[index]) - len(sections[index].rstrip("\n"))
    sections[index] = (
        f"## {new_title}\n"
        + (prose.rstrip("\n") + "\n" if prose.strip() else "")
        + context.rstrip("\n")
        + "\n" * max(trailing_newlines, 1)
    )
    ideas_file.write_text(preamble + "".join(sections))
    commit_dashboard_edit(f"Dashboard: edit idea '{new_title}'", [ideas_file])


def remove_idea(title, author_name):
    ideas_file = ideas_path()
    if not ideas_file.is_file():
        raise ValueError("roadmap/ideas.md holds no idea with this name.")
    preamble, sections = _section_parts(ideas_file.read_text())
    _, own = _idea_section_indices(sections, title, author_name)
    if not own:
        raise ValueError("roadmap/ideas.md holds no idea with this name.")
    del sections[own[0]]
    ideas_file.write_text(preamble + "".join(sections))
    commit_dashboard_edit(f"Dashboard: remove idea '{title}'", [ideas_file])


def save_candidate_text(relative_path, title, text):
    file_path = _candidate_file_path(relative_path)
    preamble, candidates = _section_parts(file_path.read_text())
    index = _candidate_index(candidates, title)
    heading, newline, _ = text.partition("\n")
    if newline == "" or not heading.startswith(SECTION_HEADING):
        raise ValueError("The candidate text must begin with its '## ' heading line.")
    new_title = heading[len(SECTION_HEADING):].strip()
    if not new_title:
        raise ValueError("The candidate's heading must name it.")
    for other_index, section in enumerate(candidates):
        if other_index != index and _section_title(section) == new_title:
            raise ValueError("The candidates.md already holds a candidate with this name.")
    trailing_newlines = len(candidates[index]) - len(candidates[index].rstrip("\n"))
    candidates[index] = text.rstrip("\n") + "\n" * max(trailing_newlines, 1)
    file_path.write_text(preamble + "".join(candidates))
    commit_dashboard_edit(
        f"Dashboard: edit rule candidate '{new_title}' in {relative_path}", [file_path]
    )


def accept_candidate(relative_path, title):
    file_path = _candidate_file_path(relative_path)
    preamble, candidates = _section_parts(file_path.read_text())
    index = _candidate_index(candidates, title)
    rule_title = _kebab_name(title)
    if not rule_title:
        raise ValueError(
            "The candidate's name gives no kebab-case rule title — edit the candidate first."
        )
    description = candidates[index].partition("\n")[2].strip()
    if not description:
        raise ValueError("description must not be empty")
    repo = working_repo().resolve()
    rule_path = repo / "rules" / f"{rule_title}.md"
    if rule_path.exists():
        raise ValueError(
            f"rules/{rule_title}.md already exists — edit it and note its next"
            " version in rules.md instead"
        )
    manifest_path = repo / "rules.md"
    if not manifest_path.exists():
        raise ValueError("rules.md is missing")
    rules_format = scaffolding_tool("mmm_rules_format", RULES_FORMAT_SCRIPT)
    if rules_format is None:
        raise ValueError(f"{RULES_FORMAT_SCRIPT} is missing from the working repository")
    manifest_text = manifest_path.read_text()
    rules_format.read_version_log(manifest_text)
    rule_path.write_text(
        rules_format.render_rule_file(
            str(len(candidates) - index),
            ACCEPTED_RULE_SCOPE,
            description,
            [
                f"{file_path.parent.relative_to(repo)}"
                " — rule candidate accepted from the improving board"
            ],
        )
    )
    manifest_path.write_text(
        rules_format.append_version_log_entry(
            manifest_text,
            rules_format.render_version_entry(
                localtime(now()).date(), rule_title, 1, f"promoted from {relative_path}"
            ),
        )
    )
    del candidates[index]
    file_path.write_text(preamble + "".join(candidates))
    commit_dashboard_edit(
        f"Dashboard: accept rule candidate '{title}' as rules/{rule_title}.md",
        [rule_path, manifest_path, file_path],
    )
    return rule_path.relative_to(repo).as_posix()


def deny_candidate(relative_path, title):
    file_path = _candidate_file_path(relative_path)
    preamble, candidates = _section_parts(file_path.read_text())
    index = _candidate_index(candidates, title)
    section = candidates[index]
    del candidates[index]
    file_path.write_text(preamble + "".join(candidates))
    lessons_path = file_path.parent / "lessons.md"
    content = lessons_path.read_text() if lessons_path.is_file() else ""
    if content and not content.endswith("\n"):
        content += "\n"
    if content and not content.endswith("\n\n"):
        content += "\n"
    lesson = (
        content
        + f"## {localtime(now()).date().isoformat()} — withdrawn rule candidate: {title}\n"
        "- Denied from the improving board: the proposed rule is not wanted as a rule.\n"
    )
    body = section.partition("\n")[2].rstrip("\n")
    if body:
        lesson += body + "\n"
    lesson += (
        "- Do not re-propose this rule; a PR showing the pattern again records it as"
        " a lesson citing this withdrawal.\n"
    )
    lessons_path.write_text(lesson)
    commit_dashboard_edit(
        f"Dashboard: deny rule candidate '{title}' in {relative_path}", [file_path, lessons_path]
    )


def accept_candidates(selection_text):
    return _apply_candidate_selection(selection_text, "accepted", accept_candidate)


def deny_candidates(selection_text):
    return _apply_candidate_selection(selection_text, "denied", deny_candidate)[1]


def _apply_candidate_selection(selection_text, decision, resolve):
    """Returns what `resolve` produced per selected candidate in page order,
    and for each one it refused the session title and prompt handing it to an agent."""
    selected = set(_posted_lines(selection_text))
    files = candidate_files()
    shown = {
        candidate["detailKey"] for file in files for candidate in file["candidates"]
    }
    if not selected:
        raise ValueError("Select at least one rule candidate.")
    if selected - shown:
        raise ValueError(
            "The selection names a rule candidate the improving page does not show."
        )
    resolved, refused = [], []
    for file in files:
        for candidate in file["candidates"]:
            if candidate["detailKey"] not in selected:
                continue
            try:
                resolved.append(resolve(file["path"], candidate["title"]))
            except ValueError as problem:
                refused.append(
                    {
                        "title": f"Rule candidate: {candidate['title']}",
                        "prompt": (
                            f"The admin chose to have this rule candidate {decision} from"
                            f" the improving page, which failed: {problem}\n\n"
                            f"{candidate['prompt']}"
                        ),
                    }
                )
    return resolved, refused


def save_rule_order(order_text):
    repo = working_repo().resolve()
    rules_format = scaffolding_tool("mmm_rules_format", RULES_FORMAT_SCRIPT)
    if rules_format is None:
        raise ValueError(f"{RULES_FORMAT_SCRIPT} is missing from the working repository")
    order = _posted_lines(order_text)
    strictness_by_path = {}
    for rule_path in sorted((repo / "rules").glob("*.md")):
        try:
            strictness_by_path[f"rules/{rule_path.name}"] = rules_format.parse_rule_file(
                rule_path.read_text()
            )["strictness"]
        except ValueError:
            strictness_by_path[f"rules/{rule_path.name}"] = None
    orderable = sorted(
        path for path, strictness in strictness_by_path.items() if strictness is not None
    )
    if len(set(order)) != len(order) or sorted(order) != orderable:
        raise ValueError(
            "The rule order does not match the rule files in rules/ that follow the"
            " rule format."
        )
    manifest_path = repo / "rules.md"
    manifest_text = manifest_path.read_text()
    logged_versions = {}
    for entry in rules_format.read_version_log(manifest_text):
        logged = rules_format.parse_version_entry(entry)
        logged_versions.setdefault(logged["title"], []).append(logged["version"])
    today = localtime(now()).date()
    rule_changes = []
    for position, rule_path in enumerate(order):
        strictness = len(order) - position
        if strictness == strictness_by_path[rule_path]:
            continue
        title = Path(rule_path).stem
        versions = logged_versions.get(title)
        if not versions:
            raise ValueError(f"rules.md logs no version for {rule_path}; add its entry first.")
        rule_changes.append((repo / rule_path, strictness_by_path[rule_path], strictness, title, max(versions) + 1))
    changed_paths = []
    for rule_path, old_strictness, strictness, title, version in rule_changes:
        rule_path.write_text(
            _rule_text_with_strictness(rule_path.read_text(), strictness)
        )
        manifest_text = rules_format.append_version_log_entry(
            manifest_text,
            rules_format.render_version_entry(
                today,
                title,
                version,
                f"strictness {old_strictness} to {strictness} after reordering the"
                " rules on the improving page",
            ),
        )
        changed_paths.append(rule_path)
    if not changed_paths:
        return
    manifest_path.write_text(manifest_text)
    commit_dashboard_edit(
        "Dashboard: reorder rules — strictness follows the order",
        changed_paths + [manifest_path],
    )


def _rule_text_with_strictness(content, strictness):
    lines = content.splitlines(keepends=True)
    in_strictness = False
    for index, line in enumerate(lines):
        if line.startswith("## "):
            if in_strictness:
                break
            in_strictness = line.strip() == "## Strictness"
        elif in_strictness and line.strip():
            lines[index] = f"{strictness}\n"
            break
    return "".join(lines)


def save_candidate_order(relative_path, order_text):
    file_path = _candidate_file_path(relative_path)
    preamble, candidates = _section_parts(file_path.read_text())
    order = _posted_lines(order_text)
    body_by_title = {
        _section_title(section): section.rstrip("\n") for section in candidates
    }
    if len(set(order)) != len(order) or sorted(order) != sorted(body_by_title):
        raise ValueError(
            "The candidate order does not match the candidates the candidates.md"
            " currently lists."
        )
    blank_lines_after = [
        len(section) - len(body) for section, body in zip(candidates, body_by_title.values())
    ]
    file_path.write_text(
        preamble
        + "".join(
            body_by_title[title] + "\n" * blank_lines
            for title, blank_lines in zip(order, blank_lines_after)
        )
    )
    commit_dashboard_edit(
        f"Dashboard: reorder rule candidates in {relative_path}", [file_path]
    )


def set_rule_planning_priority(relative_path, marked):
    file_path = _rule_file_path(relative_path)
    content = file_path.read_text()
    if marked == _has_planning_priority(content):
        return
    if marked:
        file_path.write_text(PLANNING_PRIORITY_LINE + "\n" + content)
    else:
        file_path.write_text(
            "".join(
                line
                for line in content.splitlines(keepends=True)
                if not _is_planning_priority_line(line)
            )
        )
    commit_dashboard_edit(
        f"Dashboard: {'mark' if marked else 'unmark'} {relative_path} as planning priority",
        [file_path],
    )


def set_candidate_planning_priority(relative_path, title, marked):
    file_path = _candidate_file_path(relative_path)
    preamble, candidates = _section_parts(file_path.read_text())
    index = _candidate_index(candidates, title)
    candidates[index] = _candidate_section_with_planning_priority(
        candidates[index], marked
    )
    file_path.write_text(preamble + "".join(candidates))
    commit_dashboard_edit(
        f"Dashboard: {'mark' if marked else 'unmark'} rule candidate '{title}' as planning priority",
        [file_path],
    )


def save_goal_order(relative_path, order_text):
    file_path = _goal_order_file_path(relative_path)
    lines = file_path.read_text().splitlines(keepends=True)
    child_by_name = _mindmap_child_by_name(_goal_listing_dirs(file_path.parent))
    entry_slots = _goal_entry_line_slots(lines, child_by_name)
    order = _posted_list(order_text)
    if len(set(order)) != len(order) or sorted(order) != sorted(name for _, name in entry_slots):
        raise ValueError("The goal order does not match the goals the description currently lists.")
    entry_line_by_name = {name: lines[index] for index, name in entry_slots}
    reordered_lines = list(lines)
    for position, (index, _) in enumerate(entry_slots):
        reordered_lines[index] = entry_line_by_name[order[position]]
    file_path.write_text("".join(reordered_lines))
    commit_dashboard_edit(f"Dashboard: reorder goals in {relative_path}", [file_path])


def create_goal(relative_parent, name):
    repo = working_repo().resolve()
    parent_dir = (repo / relative_parent).resolve()
    if parent_dir != repo / "roadmap" and not (
        parent_dir.is_relative_to(repo / "roadmap") and parent_dir.is_dir()
    ):
        raise ValueError("A new goal can be created only beneath the roadmap or one of its goals.")
    if GOAL_NAME_PATTERN.match(name) is None:
        raise ValueError(
            "The goal name must be one word of letters, digits, dots, underscores,"
            " or hyphens, starting with a letter or digit."
        )
    goal_dir = parent_dir / name
    if goal_dir.exists():
        raise ValueError(f"A goal named {name} already exists beneath this parent.")
    goal_dir.mkdir()
    (goal_dir / "description.txt").write_text("")
    listing = _read_description(parent_dir)
    if listing and not listing.endswith("\n"):
        listing += "\n"
    (parent_dir / "description.txt").write_text(listing + f"- [ ] {name}\n")
    commit_dashboard_edit(
        f"Dashboard: create goal {goal_dir.relative_to(repo).as_posix()}",
        [goal_dir / "description.txt", parent_dir / "description.txt"],
    )
    return (goal_dir / "description.txt").relative_to(repo).as_posix()


def delete_goals(paths_text):
    repo = working_repo().resolve()
    paths = _posted_list(paths_text)
    if not paths:
        raise ValueError("The deletion names no goals.")
    goal_dirs = []
    for relative in paths:
        goal_dir = (repo / relative).resolve()
        if not goal_dir.is_relative_to(repo):
            raise ValueError("Only goals inside the working repository can be deleted.")
        parts = goal_dir.relative_to(repo).parts
        if len(parts) < 2 or parts[0] != "roadmap" or not goal_dir.is_dir():
            raise ValueError(f"{relative} is not a roadmap goal directory.")
        goal_dirs.append(goal_dir)
    unique_goal_dirs = set(goal_dirs)
    for goal_dir in sorted(unique_goal_dirs, key=lambda directory: len(directory.parts)):
        if goal_dir.exists():
            shutil.rmtree(goal_dir)
    edited_listings = []
    for goal_dir in unique_goal_dirs:
        listing = _listing_description(goal_dir, repo)
        if listing is not None and listing.is_file():
            _remove_goal_entry_lines(listing, goal_dir.name)
            edited_listings.append(listing)
    deleted_names = sorted(goal_dir.relative_to(repo).as_posix() for goal_dir in unique_goal_dirs)
    commit_dashboard_edit(
        f"Dashboard: delete {', '.join(deleted_names)}",
        sorted(unique_goal_dirs) + edited_listings,
    )


def displayed_files():
    files = {}
    for detail in mindmap()["details"].values():
        if detail["descriptionPath"] is not None:
            files[detail["descriptionPath"]] = "mindmap"
    for entry in memory_files():
        files[entry["path"]] = "memory"
    for goal in _done_goals(done_items()):
        if goal["descriptionPath"] is not None:
            files.setdefault(goal["descriptionPath"], "memory")
    for entry in rules_files():
        files[entry["path"]] = "memory"
    for entry in context_files() + agent_definitions():
        files[entry["path"]] = "agents"
    return files


def save_file(relative_path, content):
    displayed = displayed_files()
    repo = working_repo().resolve()
    file_path = (repo / relative_path).resolve()
    if not file_path.is_relative_to(repo):
        raise ValueError("Only files inside the working repository can be saved.")
    posted_path = file_path.relative_to(repo).as_posix()
    if not file_path.is_file():
        raise ValueError(
            "The dashboard saves only files that already exist; it cannot create files."
        )
    if posted_path not in displayed:
        raise ValueError("Only the files the dashboard displays can be saved.")
    file_path.write_text(content)
    commit_dashboard_edit(f"Dashboard: edit {posted_path}", [file_path])
    return displayed[posted_path]


def opencode_db_path():
    return Path.home() / ".local/share/opencode/opencode.db"


def mindmap():
    repo = working_repo()
    roots = []
    details = {}
    roadmap_root = repo / "roadmap"
    if roadmap_root.is_dir():
        area_dirs = [child for child in sorted(roadmap_root.iterdir()) if child.is_dir()]
        area_by_name = _mindmap_child_by_name(area_dirs)
        entry_slots = _goal_entry_line_slots(
            _read_description(roadmap_root).splitlines(keepends=True), area_by_name
        )
        listed_names = {name for _, name in entry_slots}
        for priority, (_, name) in enumerate(entry_slots):
            root = _mindmap_node(area_by_name[name], repo, details)
            root["priority"] = priority
            root["color"] = _priority_color(priority, len(entry_slots))
            if len(entry_slots) >= 2:
                root["orderable"] = True
                root["orderPath"] = "roadmap/description.txt"
            roots.append(root)
        for area_dir in area_dirs:
            if area_dir.name not in listed_names:
                roots.append(_mindmap_node(area_dir, repo, details))
    return {
        "roots": roots,
        "details": details,
        "levels": list(range(1, max(_mindmap_max_depth(roots), 1) + 1)),
    }


def wip_goals(mindmap):
    goals = []
    for root in mindmap["roots"]:
        if root["state"] != "wip":
            continue
        goals.append(
            {
                "name": root["name"],
                "path": root["path"],
                "color": root["color"],
                "subgoals": [
                    {
                        "name": child["name"],
                        "path": child["path"],
                        "state": child["state"],
                        "color": child["color"],
                    }
                    for child in root["children"][:OVERVIEW_SUBGOALS]
                ],
            }
        )
    return goals


def memory_files():
    repo = working_repo()
    files = []
    for source in PROJECT_SOURCES:
        source_root = repo / source
        if not source_root.exists():
            continue
        for path in sorted(source_root.rglob("*.md")):
            if path.name in MEMORY_FILE_NAMES:
                files.append(_memory_entry(path, repo))
    return files


def recent_memory_entries(limit=OVERVIEW_MEMORY_ENTRIES):
    repo = working_repo()
    entries = []
    for source in PROJECT_SOURCES:
        source_root = repo / source
        if not source_root.exists():
            continue
        for name in MEMORY_ENTRY_FILES:
            for path in sorted(source_root.rglob(name)):
                section = _newest_memory_section(path.read_text())
                if section is not None:
                    entries.append(
                        (
                            path.stat().st_mtime,
                            path.relative_to(repo).as_posix(),
                            section,
                        )
                    )
    entries.sort(key=lambda entry: (-entry[0], entry[1]))
    return [
        {"excerpt": _bounded_text(section, MEMORY_ENTRY_CHARS), "path": path}
        for _, path, section in entries[:limit]
    ]


def parked_questions(max_age_hours=SESSION_LISTING_HOURS):
    repo = working_repo()
    roadmap_root = repo / "roadmap"
    ideas_file = roadmap_root / "ideas.md"
    question_files = []
    if roadmap_root.is_dir():
        question_files.extend(sorted(roadmap_root.rglob("scratchpad.md")))
        if ideas_file.is_file():
            question_files.append(ideas_file)
    with _session_db() as connection:
        if connection is None:
            question_sessions = []
        else:
            question_sessions = _sessions_stating_questions(
                connection, _session_age_cutoff_ms(max_age_hours)
            )
    questions = []
    for path in question_files:
        for line in _parked_question_lines(path.read_text()):
            question_text = _stated_question_text(line)
            stating_session = next(
                (
                    session
                    for session in question_sessions
                    if question_text and question_text in session["lastMessageText"]
                ),
                None,
            )
            goal_path = None if path == ideas_file else path.parent.relative_to(repo).as_posix()
            questions.append(
                (
                    path.stat().st_mtime,
                    len(questions),
                    {
                        "text": _bounded_text(line, MEMORY_ENTRY_CHARS),
                        "path": path.relative_to(repo).as_posix(),
                        "goalPath": goal_path,
                        "goalName": goal_path.rsplit("/", 1)[-1] if goal_path else "",
                        "sessionId": stating_session["id"] if stating_session else "",
                        "sessionTitle": stating_session["title"] if stating_session else "",
                    },
                )
            )
    questions.sort(key=lambda question: (-question[0], question[1]))
    return [question for _, _, question in questions]


def done_items():
    repo = working_repo()
    done_root = repo / "done"
    items = []
    for goal_dir in _done_root_dirs(done_root):
        description_file = goal_dir / "description.txt"
        content = description_file.read_text()
        annotated_sessions = _sessions_annotation(content)
        items.append(
            {
                "name": goal_dir.name,
                "path": goal_dir.relative_to(repo).as_posix(),
                "descriptionPath": description_file.relative_to(repo).as_posix(),
                "content": content,
                "annotatedSessions": annotated_sessions or [],
                "newestFileTime": _newest_file_time(goal_dir),
                "subgoals": [
                    _done_subgoal(child, repo)
                    for child in _ordered_child_goal_dirs(goal_dir, content)
                ],
                "memoryFiles": [],
            }
        )
    item_by_path = {item["path"]: item for item in items}
    for entry in memory_files():
        entry_goal, entry_root = _memory_entry_done_goal(entry["path"])
        item = item_by_path.get(entry_root)
        if item is not None:
            _attach_memory_entry(item, entry_goal, entry)
    annotated_ids = {session_id for item in items for session_id in item["annotatedSessions"]}
    with _session_db() as connection:
        if connection is None or not annotated_ids:
            recorded = {}
        else:
            recorded = _recorded_sessions_by_id(connection, annotated_ids)
    for item in items:
        item_sessions = sorted(
            (recorded[session_id] for session_id in item["annotatedSessions"] if session_id in recorded),
            key=lambda brief: brief["updatedMs"],
            reverse=True,
        )
        item["sessions"] = [
            {
                "id": brief["id"],
                "title": brief["title"],
                "time": day_stamp(_epoch_datetime(brief["updatedMs"])),
            }
            for brief in item_sessions
        ]
        item["newestSessionMs"] = item_sessions[0]["updatedMs"] if item_sessions else 0
    items.sort(key=_done_item_order_key)
    return items


def unplaced_memory_files():
    repo = working_repo()
    item_paths = {
        goal_dir.relative_to(repo).as_posix()
        for goal_dir in _done_root_dirs(repo / "done")
    }
    return [
        entry
        for entry in memory_files()
        if _memory_entry_done_goal(entry["path"])[1] not in item_paths
    ]


def candidate_files():
    files = [entry for entry in memory_files() if entry["kind"] == "candidates"]
    for file in files:
        for candidate in file["candidates"]:
            candidate["prompt"] = candidate_prompt(file, candidate)
            candidate["detailKey"] = f"{file['path']}#{candidate['title']}"
    return files

#TODO: shorthen
def candidate_prompt(file, candidate):
    return (
        f"Resolve the rule candidate '{candidate['title']}' recorded in"
        f" {file['path']} — weigh its Pattern, Evidence, and Proposed-rule,"
        " check rules/ for a rule that already covers the substance, then"
        " either absorb it into that rule or promote it as a new one through"
        " the rules-management skill and remove the resolved entry from its"
        " candidates.md, or withdraw it with the reason recorded as a lesson"
        " so it is not proposed again.\n\n"
        f"{candidate['body']}"
    )


def ideas():
    ideas_file = ideas_path()
    if not ideas_file.is_file():
        return []
    ideas_relative_path = ideas_file.relative_to(working_repo()).as_posix()
    _, sections = _section_parts(ideas_file.read_text())
    entries = []
    for section in sections:
        title, prose, context = _idea_parts(section)
        entries.append(
            {
                "title": title,
                "prose": prose,
                "context": context,
                "body": section.partition("\n")[2],
                "path": ideas_relative_path,
                "detailKey": f"{ideas_relative_path}#{title}",
                "sessionTitle": f"Idea: {title}",
            }
        )
    for entry in entries:
        entry["prompt"] = idea_prompt(entry)
    return entries


def entry_details(memory_files, rules, done_items, candidate_files, ideas):
    details = {}
    for entry in memory_files + rules:
        details[entry["path"]] = {
            "kind": "file",
            "name": entry["name"],
            "path": entry["path"],
            "content": entry["content"],
        }
    for goal in _done_goals(done_items):
        if goal["descriptionPath"] is not None:
            details[goal["descriptionPath"]] = {
                "kind": "file",
                "name": goal["name"],
                "path": goal["descriptionPath"],
                "content": goal["content"],
            }
    for file in candidate_files:
        for candidate in file["candidates"]:
            details[candidate["detailKey"]] = {
                "kind": "candidate",
                "name": candidate["title"],
                "path": file["path"],
                "text": f"## {candidate['title']}\n{candidate['body']}",
            }
    for idea in ideas:
        details[idea["detailKey"]] = {
            "kind": "idea",
            "name": idea["title"],
            "path": idea["path"],
            "prose": idea["prose"],
            "context": idea["context"],
        }
    return details


def idea_prompt(idea):
    return (
        f"Convert the idea '{idea['title']}' from roadmap/ideas.md into a goal —"
        " think the idea through, compare it with the active goals in roadmap/,"
        " and propose where the new goal should land. You propose, the critic"
        " agent decides: route the proposal through the critic, which decides"
        " where the goal lands, writes only the compact, core idea of the new"
        " goal so new goals stay short and to the point, and removes the idea's"
        " entry from roadmap/ideas.md once its goal exists.\n\n"
        f"{idea['body']}"
    )


def memory_critic_prompt(paths_text):
    paths = list(dict.fromkeys(_posted_list(paths_text)))
    if not paths:
        raise ValueError("The critic review names no memory files.")
    memory_paths = {entry["path"] for entry in memory_files()}
    unknown = [path for path in paths if path not in memory_paths]
    if unknown:
        raise ValueError(
            "Only the memory ladder files the improving page displays can be"
            " handed to the critic."
        )
    return (
        "Review and consolidate the memory ladder files below per the memory and"
        " rules-management conventions: promote, absorb, or resolve their rule"
        " candidates — recording each outcome in the rules.md version log —"
        " distill finished threads into lessons, and leave each file holding"
        " only its live state.\n\n"
        + "\n".join(f"- {path}" for path in paths)
    )


def planning_priorities():
    rules = [
        {"name": entry["name"], "path": entry["path"]}
        for entry in rules_files()
        if entry["markable"] and entry["planningPriority"]
    ]
    candidates = []
    for file in candidate_files():
        for entry in file["candidates"]:
            if entry["planningPriority"]:
                candidates.append(
                    {"title": entry["title"], "path": file["path"], "body": entry["body"]}
                )
    return {"rules": rules, "candidates": candidates}


def rules_files():
    repo = working_repo()
    rules_format = scaffolding_tool("mmm_rules_format", RULES_FORMAT_SCRIPT)
    entries = _file_entries(
        [("rules.md", repo / "rules.md")]
        + [(f"rules/{rule.name}", rule) for rule in sorted((repo / "rules").glob("*.md"))],
        repo,
    )
    for entry in entries:
        entry["markable"] = entry["path"].startswith("rules/")
        entry["planningPriority"] = entry["markable"] and _has_planning_priority(
            entry["content"]
        )
        entry["strictness"] = None
        if entry["markable"] and rules_format is not None:
            try:
                entry["strictness"] = rules_format.parse_rule_file(entry["content"])["strictness"]
            except ValueError:
                pass
    entries[0:] = entries[:1] + sorted(
        entries[1:], key=lambda entry: (entry["strictness"] is None, -(entry["strictness"] or 0), entry["name"])
    )
    return entries


def priority_colors(entries):
    for position, entry in enumerate(entries):
        entry["color"] = _priority_color(position, len(entries))


def context_files():
    repo = working_repo()
    return _file_entries(
        [
            ("AGENTS.md", repo / "AGENTS.md"),
            ("STEERING.md", steering_path()),
        ],
        repo,
    )


def agent_definitions():
    repo = working_repo()
    agents_dir = repo / ".opencode" / "agents"
    return _file_entries(
        [(agent.stem, agent) for agent in sorted(agents_dir.glob("*.md"))], repo
    )


def opencode_sessions(max_age_hours=SESSION_LISTING_HOURS):
    with _session_db() as connection:
        if connection is None:
            return []
        cutoff_ms = _session_age_cutoff_ms(max_age_hours)
        sessions = _session_briefs(connection, cutoff_ms)
        summary_excerpts = _summary_excerpts(connection, cutoff_ms)
        outcomes = _session_outcomes(connection, [session["id"] for session in sessions])
    for session in sessions:
        outcome = outcomes[session["id"]]
        session["outcomeExcerpt"] = _bounded_text(
            _collapsed_text(outcome["failure"] or outcome["answer"]),
            SESSION_OUTCOME_EXCERPT_CHARS,
        )
        session["summary"] = _session_summary(summary_excerpts.get(session["id"], []))
    return sessions


def has_older_sessions(max_age_hours=SESSION_LISTING_HOURS):
    with _session_db() as connection:
        if connection is None:
            return False
        row = connection.execute(
            "SELECT 1 FROM session_v2 WHERE directory = ? AND time_updated < ? LIMIT 1",
            (str(working_repo()), _session_age_cutoff_ms(max_age_hours)),
        ).fetchone()
    return row is not None


GH_TIMEOUT_SECONDS = 60


def open_pull_requests(repo):
    """The repository's open pull requests as gh lists them —
    each its number, title, and GitHub url, in gh's own order — None
    when gh cannot answer."""
    try:
        completed = subprocess.run(
            [gh_executable(), "pr", "list", "--json", "number,title,url"],
            cwd=repo,
            capture_output=True,
            text=True,
            timeout=GH_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if completed.returncode != 0:
        return None
    return [
        {"number": int(entry["number"]), "title": entry["title"], "url": entry["url"]}
        for entry in json.loads(completed.stdout or "[]")
    ]


def merge_pull_request(repo, number_text):
    number = number_text.strip()
    if not BASE10_DIGITS.match(number):
        raise ValueError("A pull request is named by its number alone.")
    try:
        completed = subprocess.run(
            [gh_executable(), "pr", "merge", number, "--merge", "--delete-branch"],
            cwd=repo,
            capture_output=True,
            text=True,
            timeout=GH_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError(f"gh could not merge pull request #{number}: {error}")
    if completed.returncode != 0 and not _pull_request_is_merged(repo, number):
        raise ValueError(
            _bounded_text((completed.stderr or completed.stdout).strip(), 400)
        )
    return int(number)


def _pull_request_is_merged(repo, number):
    """gh also fails when only its local cleanup failed after GitHub merged."""
    try:
        completed = subprocess.run(
            [gh_executable(), "pr", "view", number, "--json", "state", "--jq", ".state"],
            cwd=repo,
            capture_output=True,
            text=True,
            timeout=GH_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return completed.returncode == 0 and completed.stdout.strip() == "MERGED"


def gh_executable():
    return "gh"


def failure_signals(max_age_hours=SESSION_LISTING_HOURS):
    session_report = scaffolding_tool("mmm_session_report", SESSION_REPORT_SCRIPT)
    if session_report is None:
        return [{
            "label": "Failure signals",
            "entries": [],
            "unavailable": f"{SESSION_REPORT_SCRIPT} is missing from the working repository",
        }]
    end_ms = int(now().timestamp() * 1000)
    start_ms = end_ms - max_age_hours * 3600 * 1000
    return session_report.failure_signals(
        start_ms, end_ms, repo=working_repo(), gh_command=gh_executable()
    )


def production_manager():
    return Path(
        os.environ.get("MMM_PRODUCTION_MANAGER")
        or Path(settings.BASE_DIR) / "scripts" / "production.py"
    )


def production_deploy_command():
    return [sys.executable, str(production_manager()), "deploy"]


def production_directory():
    deployments_directory = os.environ.get("MMM_PRODUCTION_DEPLOYMENTS_DIR")
    return (
        Path(deployments_directory) if deployments_directory else working_repo() / "var" / "deployments"
    ) / "production"


def production_status():
    """What the production manager last recorded, None before the first deploy."""
    try:
        deployment = json.loads((production_directory() / "state.json").read_text())["deployment"]
    except (OSError, ValueError, KeyError):
        return None
    built_at = deployment.get("built_at")
    return {
        "status": deployment.get("status") or "undeployed",
        "commit": (deployment.get("head_sha") or "")[:7],
        "builtAt": datetime.fromisoformat(built_at) if built_at else None,
        "failure": (deployment.get("failure") or "").partition("\n")[0],
    }


def deploy_production():
    manager = production_manager()
    if not manager.is_file():
        raise ValueError(f"The production deploy manager {manager} does not exist.")
    deploy_directory = production_directory()
    deploy_directory.mkdir(parents=True, exist_ok=True)
    log_handle = open(deploy_directory / "deploy.log", "a")
    try:
        subprocess.Popen(
            production_deploy_command(),
            cwd=manager.parent.parent,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    except OSError as error:
        raise ValueError(f"The production deploy manager could not be started: {error}")
    finally:
        log_handle.close()


def details_with_recent_sessions(details):
    with _session_db() as connection:
        if connection is None:
            sessions = []
        else:
            sessions = _session_briefs(
                connection, _session_age_cutoff_ms(SESSION_LINK_DAYS * 24)
            )
    enriched_details = {}
    for path, detail in details.items():
        slug = detail["name"].lower()
        enriched_details[path] = {
            **detail,
            "sessions": [
                {
                    "id": session["id"],
                    "title": session["title"],
                    "time": _clock_time(session["timeUpdated"]),
                }
                for session in sessions
                if slug in session["title"].lower()
            ],
        }
    return enriched_details


def session_family(session_id):
    """Titles by id of the working repository's session and every subagent session beneath it."""
    with _session_db() as connection:
        if connection is None:
            return {}
        rows = connection.execute(
            """
            WITH RECURSIVE family(id, title) AS (
                SELECT id, title FROM session_v2 WHERE id = ? AND directory = ?
                UNION
                SELECT child.id, child.title FROM session_v2 AS child
                JOIN family ON child.parent_id = family.id
            )
            SELECT id, title FROM family
            """,
            (session_id, str(working_repo())),
        ).fetchall()
    return {family_id: title or "(untitled)" for family_id, title in rows}


def session_history(session_id):
    with _session_db() as connection:
        if connection is None:
            return None
        session_row = connection.execute(
            """
            SELECT id, title, agent, model, time_created, time_updated
            FROM session_v2
            WHERE id = ? AND directory = ?
            """,
            (session_id, str(working_repo())),
        ).fetchone()
        if session_row is None:
            return None
        message_rows = connection.execute(
            """
            SELECT id, type, data FROM session_message
            WHERE session_id = ?
            ORDER BY seq
            """,
            (session_id,),
        ).fetchall()
        recorded_parts_by_message = {}
        if _has_session_part_table(connection):
            for message_id, part_data in connection.execute(
                """
                SELECT message_id, data FROM session_part
                WHERE session_id = ?
                ORDER BY message_id, ordinal
                """,
                (session_id,),
            ):
                recorded_parts_by_message.setdefault(message_id, []).append(json.loads(part_data))
        outcome = _session_outcomes(connection, [session_id])[session_id]
    return {
        "outcome": outcome,
        "session": _session_brief(session_row, len(message_rows)),
        "messages": [
            _history_message(mtype, data, recorded_parts_by_message.get(message_id))
            for message_id, mtype, data in message_rows
        ],
    }


def _read_description(goal_dir):
    description = goal_dir / "description.txt"
    if not description.is_file():
        return ""
    return description.read_text()


def _size_annotation(content):
    annotated_values = []
    for line in content.splitlines():
        match = SIZE_ANNOTATION_LINE.match(line.strip())
        if match is not None:
            annotated_values.append(match.group(1))
    if len(annotated_values) != 1 or not BASE10_DIGITS.match(annotated_values[0]):
        return None
    value = int(annotated_values[0])
    if value < 1:
        return None
    return value


def _newest_memory_section(content):
    lines = content.splitlines(keepends=True)
    section_start = None
    for index, line in enumerate(lines):
        if line.startswith("## "):
            section_start = index
    if section_start is None:
        return None
    return "".join(lines[section_start:]).replace("## ", "", 1)


def _parked_question_lines(content):
    return [
        line
        for line in content.splitlines()
        if PARKED_QUESTION_MARKER.match(line.strip()) is not None
    ]


def _stated_question_text(line):
    stripped = line.strip()
    match = PARKED_QUESTION_MARKER.match(stripped)
    if match is None:
        return ""
    return _collapsed_text(stripped[match.end():]).casefold()


def _collapsed_text(text):
    return " ".join(text.split())


def _sessions_annotation(content):
    annotation_lines = [
        line
        for line in content.splitlines()
        if SESSIONS_ANNOTATION_LINE.match(line.strip()) is not None
    ]
    if len(annotation_lines) != 1:
        return None
    session_ids = [
        session_id.strip()
        for session_id in SESSIONS_ANNOTATION_LINE.match(annotation_lines[0].strip()).group(1).split(",")
        if session_id.strip()
    ]
    return session_ids or None


def _newest_file_time(goal_dir):
    return max(path.stat().st_mtime for path in goal_dir.rglob("*") if path.is_file())


def _done_item_order_key(item):
    if item["sessions"]:
        return (0, -item["newestSessionMs"], -item["newestFileTime"], item["name"])
    return (1, 0, -item["newestFileTime"], item["name"])


def _done_root_dirs(done_root):
    if not done_root.is_dir():
        return []
    return [
        goal_dir
        for goal_dir in sorted(done_root.iterdir())
        if goal_dir.is_dir() and (goal_dir / "description.txt").is_file()
    ]


def _ordered_child_goal_dirs(goal_dir, content):
    child_dirs = _mindmap_child_dirs(goal_dir)
    child_by_name = _mindmap_child_by_name(child_dirs)
    entry_slots = _goal_entry_line_slots(content.splitlines(keepends=True), child_by_name)
    listed_paths = {child_by_name[name] for _, name in entry_slots}
    ordered = [child_by_name[name] for _, name in entry_slots]
    ordered.extend(sorted(path for path in child_dirs if path not in listed_paths))
    return ordered


def _done_subgoal(goal_dir, repo):
    content = _read_description(goal_dir)
    description_file = goal_dir / "description.txt"
    return {
        "name": goal_dir.name,
        "path": goal_dir.relative_to(repo).as_posix(),
        "descriptionPath": (
            description_file.relative_to(repo).as_posix() if description_file.is_file() else None
        ),
        "content": content,
        "subgoals": [
            _done_subgoal(child, repo)
            for child in _ordered_child_goal_dirs(goal_dir, content)
        ],
        "memoryFiles": [],
    }


def _done_goals(goals):
    for goal in goals:
        yield goal
        yield from _done_goals(goal["subgoals"])


def _memory_entry_done_goal(entry_path):
    goal_path = entry_path.rsplit("/", 1)[0]
    if goal_path.startswith("roadmap/"):
        goal_path = "done/" + goal_path[len("roadmap/"):]
    parts = goal_path.split("/")
    return goal_path, ("done/" + parts[1] if len(parts) > 1 else None)


def _attach_memory_entry(goal, entry_goal_path, entry):
    for subgoal in goal["subgoals"]:
        if entry_goal_path == subgoal["path"] or entry_goal_path.startswith(subgoal["path"] + "/"):
            _attach_memory_entry(subgoal, entry_goal_path, entry)
            return
    goal["memoryFiles"].append(entry)


def _goal_order_file_path(relative_path):
    repo = working_repo().resolve()
    file_path = (repo / relative_path).resolve()
    if not file_path.is_relative_to(repo):
        raise ValueError("Only files inside the working repository can be reordered.")
    parts = file_path.relative_to(repo).parts
    is_areas_listing = parts == ("roadmap", "description.txt")
    is_level_1_description = (
        len(parts) == 3 and parts[0] in PROJECT_SOURCES and parts[2] == "description.txt"
    )
    if not is_areas_listing and not is_level_1_description:
        raise ValueError(
            "Only the level-1 description.txt files beneath roadmap/ or done/,"
            " and the roadmap's own area listing, can be reordered."
        )
    if not file_path.exists():
        raise ValueError("The description.txt file does not exist in the working repository.")
    return file_path


def _goal_listing_dirs(goal_dir):
    if goal_dir == working_repo().resolve() / "roadmap":
        return sorted(child for child in goal_dir.iterdir() if child.is_dir())
    return _mindmap_child_dirs(goal_dir)


def _goal_entry_name(line):
    match = GOAL_ENTRY_LINE.match(line.strip())
    if match is None:
        return None
    name = match.group(2).split(" —", 1)[0].strip()
    if "/" in name or name in (".", ".."):
        return None
    return name


def _goal_entry_line_slots(lines, child_dirs):
    slots = []
    listed = set()
    for index, line in enumerate(lines):
        name = _goal_entry_name(line)
        if name is None or name in listed or name not in child_dirs:
            continue
        slots.append((index, name))
        listed.add(name)
    return slots


def _posted_list(text):
    return [item.strip() for item in text.split(",") if item.strip()]


def _posted_lines(text):
    return [item.strip() for item in text.split("\n") if item.strip()]


def _listing_description(goal_dir, repo):
    for ancestor in goal_dir.parents:
        if ancestor != repo / "roadmap" and not ancestor.is_relative_to(repo / "roadmap"):
            return None
        description = ancestor / "description.txt"
        if description.is_file():
            return description
    return None


def _remove_goal_entry_lines(description_file, goal_name):
    lines = description_file.read_text().splitlines(keepends=True)
    description_file.write_text(
        "".join(line for line in lines if _goal_entry_name(line) != goal_name)
    )


def _mindmap_child_dirs(goal_dir):
    children = []
    if not goal_dir.is_dir():
        return children
    for child in sorted(goal_dir.iterdir()):
        if not child.is_dir():
            continue
        if (child / "description.txt").is_file():
            children.append(child)
        else:
            children.extend(_mindmap_child_dirs(child))
    return children


def _mindmap_child_by_name(child_paths):
    children = {}
    for child in child_paths:
        children.setdefault(child.name, child)
    return children


def _mindmap_node(goal_dir, repo, details, completed=False):
    content = _read_description(goal_dir)
    description_file = goal_dir / "description.txt"
    description_path = (
        description_file.relative_to(repo).as_posix()
        if description_file.is_file()
        else None
    )
    node = {
        "name": goal_dir.name,
        "path": goal_dir.relative_to(repo).as_posix(),
        "children": [],
        "descendantCount": 0,
        "size": None,
        "scale": None,
        "priority": None,
        "color": None,
        "orderable": False,
        "orderPath": None,
        "deletable": goal_dir.is_relative_to(repo / "roadmap"),
        "state": "done" if completed else _goal_state(goal_dir, repo),
        "descriptionPath": description_path,
    }
    details[node["path"]] = {
        "name": node["name"],
        "state": node["state"],
        "descriptionPath": description_path,
        "content": content,
    }
    child_dirs = _mindmap_child_dirs(goal_dir)
    child_by_name = _mindmap_child_by_name(child_dirs)
    entry_slots = _goal_entry_line_slots(content.splitlines(keepends=True), child_by_name)
    listed_paths = {child_by_name[name] for _, name in entry_slots}
    parent_is_level_1 = node["path"].startswith("roadmap/") and len(node["path"].split("/")) == 2
    for priority, (_, name) in enumerate(entry_slots):
        child = _mindmap_node(child_by_name[name], repo, details)
        child["priority"] = priority
        child["color"] = _priority_color(priority, len(entry_slots))
        if parent_is_level_1 and len(entry_slots) >= 2:
            child["orderable"] = True
            child["orderPath"] = description_path
        node["children"].append(child)
        node["descendantCount"] += 1 + child["descendantCount"]
    for unlisted_dir in sorted(path for path in child_dirs if path not in listed_paths):
        child = _mindmap_node(unlisted_dir, repo, details)
        node["children"].append(child)
        node["descendantCount"] += 1 + child["descendantCount"]
    done_counterpart = _done_counterpart(goal_dir, repo)
    if done_counterpart is not None:
        attached_names = {child["name"] for child in node["children"]}
        for delivered_dir in _mindmap_child_dirs(done_counterpart):
            if delivered_dir.name in attached_names:
                continue
            child = _mindmap_node(delivered_dir, repo, details, completed=True)
            node["children"].append(child)
            node["descendantCount"] += 1 + child["descendantCount"]
    annotation = _size_annotation(content)
    node["size"] = annotation if annotation is not None else node["descendantCount"]
    node["scale"] = _node_scale(node["size"])
    return node


def _mindmap_max_depth(nodes):
    if not nodes:
        return 0
    return 1 + max(_mindmap_max_depth(node["children"]) for node in nodes)


def _goal_state(goal_dir, repo):
    if _done_counterpart(goal_dir, repo) is not None:
        return "wip"
    return "planned"


def _done_counterpart(goal_dir, repo):
    if not goal_dir.is_relative_to(repo / "roadmap"):
        return None
    counterpart = repo / "done" / goal_dir.relative_to(repo / "roadmap")
    if counterpart.is_dir():
        return counterpart
    return None


def _priority_color(priority, listed_count):
    hue = PRIORITY_FIRST_HUE + (
        (PRIORITY_LAST_HUE - PRIORITY_FIRST_HUE) * priority // max(listed_count - 1, 1)
    )
    return f"hsl({hue} 70% 50%)"


def _node_scale(size):
    return round(0.8 + 0.08 * min(size, 14), 2)


def _file_entries(named_paths, repo):
    entries = []
    for name, path in named_paths:
        if path.exists():
            entries.append(
                {
                    "name": name,
                    "path": path.relative_to(repo).as_posix(),
                    "content": path.read_text(),
                }
            )
    return entries


def _memory_entry(path, repo):
    entry = {
        "name": path.name,
        "path": path.relative_to(repo).as_posix(),
        "kind": path.stem,
        "content": path.read_text(),
    }
    if path.name == "candidates.md":
        preamble, candidates = _section_parts(entry["content"])
        entries = _candidate_entries(candidates)
        entry["preamble"] = preamble
        entry["candidates"] = entries
    return entry


def _candidate_file_path(relative_path):
    repo = working_repo().resolve()
    file_path = (repo / relative_path).resolve()
    if not file_path.is_relative_to(repo) or file_path.name != "candidates.md":
        raise ValueError("Only the dashboard's displayed candidates.md files can be changed.")
    if file_path.relative_to(repo).parts[0] not in PROJECT_SOURCES:
        raise ValueError("Only candidates.md files beneath roadmap/ or done/ can be changed.")
    if not file_path.exists():
        raise ValueError("The candidates.md file does not exist in the working repository.")
    return file_path


def _rule_file_path(relative_path):
    repo = working_repo().resolve()
    file_path = (repo / relative_path).resolve()
    if not file_path.is_relative_to(repo):
        raise ValueError("Only files inside the working repository can be marked.")
    parts = file_path.relative_to(repo).parts
    if len(parts) != 2 or parts[0] != "rules" or not parts[1].endswith(".md"):
        raise ValueError(
            "Only the rule files in rules/ can be marked as current-planning priorities."
        )
    if not file_path.is_file():
        raise ValueError("The rule file does not exist in the working repository.")
    return file_path


def _section_parts(content):
    preamble = []
    sections = []
    section = None
    for line in content.splitlines(keepends=True):
        if line.startswith(SECTION_HEADING):
            if section is not None:
                sections.append("".join(section))
            section = [line]
        elif section is None:
            preamble.append(line)
        else:
            section.append(line)
    if section is not None:
        sections.append("".join(section))
    return "".join(preamble), sections


def _candidate_entries(candidate_sections):
    entries = []
    for section in candidate_sections:
        entries.append(
            {
                "title": _section_title(section),
                "body": section.partition("\n")[2],
                "planningPriority": _has_planning_priority(section),
            }
        )
    return entries


def _section_title(section):
    heading = section.partition("\n")[0]
    return heading[len(SECTION_HEADING):].strip()


def _candidate_section_with_planning_priority(section, marked):
    lines = section.splitlines(keepends=True)
    if marked == any(_is_planning_priority_line(line) for line in lines):
        return section
    if marked:
        heading = lines[0]
        if not heading.endswith("\n"):
            heading += "\n"
        return heading + PLANNING_PRIORITY_LINE + "\n" + "".join(lines[1:])
    return "".join(line for line in lines if not _is_planning_priority_line(line))


def _has_planning_priority(text):
    return any(_is_planning_priority_line(line) for line in text.splitlines())


def _is_planning_priority_line(line):
    return PLANNING_PRIORITY_MARKER.match(line.strip()) is not None


def _candidate_index(candidates, title):
    matching = [
        index for index, section in enumerate(candidates)
        if _section_title(section) == title
    ]
    if not matching:
        raise ValueError("The candidates.md holds no candidate with this name.")
    if len(matching) > 1:
        raise ValueError("The candidates.md holds more than one candidate with this name.")
    return matching[0]


def _kebab_name(text):
    return "-".join(
        part for part in KEBAB_WORD_SEPARATORS.split(text.lower()) if part
    )


def _idea_section_indices(sections, title, author_name):
    matching = [
        index for index, section in enumerate(sections)
        if _section_title(section) == title
    ]
    if not matching:
        raise ValueError("roadmap/ideas.md holds no idea with this name.")
    own = [
        index for index in matching
        if author_name is None
        or _idea_author(_idea_parts(sections[index])[2]) == author_name
    ]
    if len(own) > 1:
        raise ValueError(
            "roadmap/ideas.md holds more than one idea with this name — an edit"
            " cannot tell them apart; rename one of them in the file first."
        )
    return matching, own


def _idea_parts(section):
    prose, context = _prose_and_context(section.partition("\n")[2])
    return _section_title(section), prose, context


def _prose_and_context(body):
    lines = body.splitlines(keepends=True)
    context_start = len(lines)
    for line_pattern in reversed(IDEA_CONTEXT_LINES_IN_CAPTURE_ORDER):
        if context_start > 0 and line_pattern.match(lines[context_start - 1]):
            context_start -= 1
    return "".join(lines[:context_start]).rstrip("\n"), "".join(lines[context_start:])


def _idea_author(context):
    for line in context.splitlines():
        if line.startswith("- idea by "):
            return line[len("- idea by "):].rsplit(" at ", 1)[0]
    return None

def _epoch_datetime(epoch_ms):
    return datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.utc)


def _model_name(model_json):
    if not model_json:
        return ""
    try:
        return json.loads(model_json).get("id", "")
    except ValueError:
        return model_json


@contextmanager
def _session_db():
    db_path = opencode_db_path()
    connection = None
    if db_path.exists():
        connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        yield connection
    finally:
        if connection is not None:
            connection.close()


def _session_age_cutoff_ms(max_age_hours):
    if max_age_hours is None:
        return None
    return int(datetime.now(timezone.utc).timestamp() * 1000) - int(
        max_age_hours * 3600 * 1000
    )


def _session_age_filter(cutoff_ms):
    if cutoff_ms is None:
        return "", ()
    return " AND time_updated >= ?", (cutoff_ms,)


def _session_briefs(connection, cutoff_ms):
    age_filter, age_parameters = _session_age_filter(cutoff_ms)
    session_rows = connection.execute(
        f"""
        SELECT id, title, agent, model, time_created, time_updated
        FROM session_v2
        WHERE directory = ?{age_filter}
        ORDER BY time_updated DESC
        """,
        (str(working_repo()), *age_parameters),
    ).fetchall()
    message_counts = dict(
        connection.execute(
            "SELECT session_id, COUNT(*) FROM session_message GROUP BY session_id"
        )
    )
    return [
        _session_brief(session_row, message_counts.get(session_row[0], 0))
        for session_row in session_rows
    ]


def _recorded_sessions_by_id(connection, session_ids):
    ordered_ids = sorted(session_ids)
    rows = connection.execute(
        f"""
        SELECT id, title, time_updated FROM session_v2
        WHERE directory = ? AND id IN ({",".join("?" for _ in ordered_ids)})
        """,
        (str(working_repo()), *ordered_ids),
    ).fetchall()
    return {
        session_id: {
            "id": session_id,
            "title": title or "(untitled)",
            "updatedMs": updated_ms,
        }
        for session_id, title, updated_ms in rows
    }


def _has_session_part_table(connection):
    return (
        connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'session_part'"
        ).fetchone()
        is not None
    )


def _sessions_stating_questions(connection, cutoff_ms):
    briefs = _session_briefs(connection, cutoff_ms)
    if not briefs:
        return []
    age_filter, age_parameters = _session_age_filter(cutoff_ms)
    message_rows = connection.execute(
        f"""
        SELECT sid, mid, data FROM (
            SELECT m.session_id AS sid, m.id AS mid, m.data AS data,
                   ROW_NUMBER() OVER (
                       PARTITION BY m.session_id ORDER BY m.seq DESC
                   ) AS rn
            FROM session_message AS m
            WHERE m.session_id IN (SELECT id FROM session_v2 WHERE directory = ?{age_filter})
        )
        WHERE rn = 1
        """,
        (str(working_repo()), *age_parameters),
    ).fetchall()
    recorded_texts_by_message = {}
    if message_rows and _has_session_part_table(connection):
        last_message_ids = [message_id for _, message_id, _ in message_rows]
        for message_id, part_text in connection.execute(
            f"""
            SELECT message_id, json_extract(data, '$.text') FROM session_part
            WHERE message_id IN ({",".join("?" for _ in last_message_ids)})
              AND json_extract(data, '$.text') IS NOT NULL
            ORDER BY message_id, ordinal
            """,
            last_message_ids,
        ):
            recorded_texts_by_message.setdefault(message_id, []).append(part_text)
    last_message_texts = {}
    for session_id, message_id, data in message_rows:
        payload = json.loads(data)
        text_pieces = [payload.get("text") or ""]
        if message_id in recorded_texts_by_message:
            text_pieces.extend(recorded_texts_by_message[message_id])
        else:
            for part in payload.get("content") or []:
                if isinstance(part, dict):
                    text_pieces.append(part.get("text") or "")
        last_message_texts[session_id] = _collapsed_text("\n".join(text_pieces)).casefold()
    return [
        {
            "id": brief["id"],
            "title": brief["title"],
            "lastMessageText": last_message_texts.get(brief["id"], ""),
        }
        for brief in briefs
    ]


def _clock_time(moment):
    return localtime(moment).strftime("%H:%M")


SHORT_MONTHS = (
    "jan", "feb", "mrt", "apr", "mei", "jun",
    "jul", "aug", "sep", "okt", "nov", "dec",
)


def day_stamp(moment):
    local = localtime(moment)
    return f"{local.day} {SHORT_MONTHS[local.month - 1]} {local:%H:%M}"


def _session_brief(session_row, message_count):
    session_id, title, agent, model, created_ms, updated_ms = session_row
    return {
        "id": session_id,
        "shortId": session_id[:14],
        "title": title or "(untitled)",
        "agent": agent or "",
        "model": _model_name(model),
        "timeCreated": _epoch_datetime(created_ms),
        "timeUpdated": _epoch_datetime(updated_ms),
        "messageCount": message_count,
    }


def _summary_excerpts(connection, cutoff_ms):
    age_filter, age_parameters = _session_age_filter(cutoff_ms)
    has_recorded_parts = _has_session_part_table(connection)
    separate_part_piece = ""
    embedded_part_guard = ""
    summary_parameters = [
        str(working_repo()),
        *age_parameters,
        str(working_repo()),
        *age_parameters,
    ]
    if has_recorded_parts:
        separate_part_piece = f"""
            UNION ALL
            SELECT p.session_id, m.seq, p.ordinal, 'assistant',
                   substr(json_extract(p.data, '$.text'), 1, {SESSION_SUMMARY_EXCERPT_CHARS})
            FROM session_part AS p
            JOIN session_message AS m ON m.id = p.message_id
            WHERE m.type = 'assistant'
              AND json_extract(p.data, '$.type') = 'text'
              AND json_extract(p.data, '$.text') IS NOT NULL
              AND p.session_id IN (SELECT id FROM session_v2 WHERE directory = ?{age_filter})"""
        embedded_part_guard = """
              AND NOT EXISTS (
                  SELECT 1 FROM session_part AS p WHERE p.message_id = m.id
              )"""
        summary_parameters.extend([str(working_repo()), *age_parameters])
    rows = connection.execute(
        f"""
        WITH pieces AS (
            SELECT m.session_id AS sid, m.seq AS seq, -1 AS part, m.type AS kind,
                   substr(json_extract(m.data, '$.text'), 1, {SESSION_SUMMARY_EXCERPT_CHARS}) AS excerpt
            FROM session_message AS m
            WHERE m.type = 'user'
              AND json_extract(m.data, '$.text') IS NOT NULL
              AND m.session_id IN (SELECT id FROM session_v2 WHERE directory = ?{age_filter})
            UNION ALL
            SELECT m.session_id, m.seq, je.key, 'assistant',
                   substr(json_extract(je.value, '$.text'), 1, {SESSION_SUMMARY_EXCERPT_CHARS})
            FROM session_message AS m, json_each(m.data, '$.content') AS je
            WHERE m.type = 'assistant'
              AND json_extract(je.value, '$.type') = 'text'
              AND m.session_id IN (SELECT id FROM session_v2 WHERE directory = ?{age_filter}){embedded_part_guard}{separate_part_piece}
        )
        SELECT sid, kind, excerpt FROM (
            SELECT sid, kind, excerpt,
                   ROW_NUMBER() OVER (PARTITION BY sid ORDER BY seq, part) AS rn
            FROM pieces
        ) WHERE rn <= {SESSION_SUMMARY_EXCERPTS}
        """,
        summary_parameters,
    ).fetchall()
    excerpts = {}
    for session_id, kind, excerpt in rows:
        excerpts.setdefault(session_id, []).append((kind, excerpt))
    return excerpts


def _session_summary(excerpts):
    lines = []
    used_chars = 0
    for kind, excerpt in excerpts:
        line = f"{kind}: {excerpt}"
        if len(excerpt) == SESSION_SUMMARY_EXCERPT_CHARS:
            line += "…"
        if used_chars + len(line) > SESSION_SUMMARY_CHARS:
            lines.append("…")
            break
        lines.append(line)
        used_chars += len(line) + 1
    return "\n".join(lines)


def _session_outcomes(connection, session_ids):
    """Per session its last written answer, and the failure that ended it after that answer."""
    if not session_ids:
        return {}
    placeholders = ",".join("?" for _ in session_ids)
    answer_texts = f"""
        SELECT m.session_id, m.seq, je.key AS ordinal, json_extract(je.value, '$.text') AS text
        FROM session_message AS m, json_each(m.data, '$.content') AS je
        WHERE m.type = 'assistant'
          AND json_extract(je.value, '$.type') = 'text'
          AND m.session_id IN ({placeholders})"""
    parameters = list(session_ids)
    if _has_session_part_table(connection):
        answer_texts += f"""
        UNION
        SELECT m.session_id, m.seq, p.ordinal, json_extract(p.data, '$.text')
        FROM session_part AS p
        JOIN session_message AS m ON m.id = p.message_id
        WHERE m.type = 'assistant'
          AND p.type = 'text'
          AND m.session_id IN ({placeholders})"""
        parameters.extend(session_ids)
    last_answers = {}
    for session_id, seq, _, text in connection.execute(
        f"{answer_texts} ORDER BY 1, 2, 3", parameters
    ):
        if not (text or "").strip():
            continue
        answer_seq, texts = last_answers.get(session_id, (None, []))
        last_answers[session_id] = (seq, texts + [text] if seq == answer_seq else [text])
    outcomes = {
        session_id: {
            "answer": _bounded_text(
                "\n\n".join(last_answers.get(session_id, (None, []))[1]), SESSION_OUTCOME_CHARS
            ),
            "failure": "",
        }
        for session_id in session_ids
    }
    for session_id, seq, data in connection.execute(
        f"""
        SELECT session_id, MAX(seq), data FROM session_message
        WHERE type = 'idle' AND session_id IN ({placeholders})
        GROUP BY session_id
        """,
        session_ids,
    ):
        ending = json.loads(data)
        answered_later = session_id in last_answers and last_answers[session_id][0] > seq
        if ending.get("outcome") == "failed" and not answered_later:
            error_message = (ending.get("error") or {}).get("message") or "no error recorded"
            outcomes[session_id]["failure"] = f"Failed: {error_message}"
    return outcomes


def _history_message(mtype, data, recorded_parts=None):
    payload = json.loads(data)
    time_created = (payload.get("time") or {}).get("created")
    message_parts = recorded_parts if recorded_parts else payload.get("content") or []
    message = {
        "type": mtype,
        "timeCreated": _epoch_datetime(time_created) if time_created else None,
        "agent": payload.get("agent") or "",
        "description": payload.get("description") or "",
        "text": _bounded_text(payload.get("text") or payload.get("summary") or ""),
        "parts": _assistant_parts(message_parts) if mtype == "assistant" else [],
    }
    if mtype != "assistant" and not message["text"]:
        message["text"] = _event_detail(payload)
    return message


def _assistant_parts(message_parts):
    parts = []
    for part in message_parts:
        kind = part.get("type") or "part"
        if kind == "text":
            parts.append({"kind": kind, "label": "", "text": _bounded_text(part.get("text") or "")})
        elif kind == "tool":
            parts.append(
                {"kind": kind, "label": _tool_label(part), "text": _bounded_text(_tool_text(part))}
            )
        else:
            part_text = part.get("text")
            if not isinstance(part_text, str):
                part_text = json.dumps(part)
            parts.append({"kind": kind, "label": kind, "text": _bounded_text(part_text)})
    return parts


def _tool_label(part):
    state = part.get("state") or {}
    return f"{part.get('name') or 'tool'} — {state.get('status') or ''}"


def _tool_text(part):
    state = part.get("state") or {}
    lines = []
    tool_input = json.dumps(state.get("input")) if state.get("input") is not None else ""
    if tool_input and tool_input != "{}":
        lines.append(tool_input)
    for output_piece in state.get("content") or []:
        if isinstance(output_piece, dict) and output_piece.get("text"):
            lines.append(output_piece["text"])
    error = state.get("error")
    if isinstance(error, dict):
        error_text = error.get("message") or ""
    elif isinstance(error, str):
        error_text = error
    else:
        error_text = ""
    if error_text:
        lines.append(error_text)
    return "\n".join(lines)


def _event_detail(payload):
    detail = {key: value for key, value in payload.items() if key != "time"}
    return _bounded_text(json.dumps(detail))


def _bounded_text(text, limit=MESSAGE_TEXT_CHARS):
    if len(text) > limit:
        return text[:limit] + "…"
    return text
