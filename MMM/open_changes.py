import fcntl
import hashlib
import os
import re
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

from django.conf import settings
from django.utils.timezone import localtime, now

from . import dashboard_data

LOCAL_TIMEOUT_SECONDS = 15

NETWORK_TIMEOUT_SECONDS = 30

SECRET_SCAN_BYTES = 1_000_000

SECRET_FILE_NAME = re.compile(
    r"(^|/)(\.env(?!\.(example|sample)$)(\..+)?|env\.json|service\.json|hosts\.yml"
    r"|(credentials|client_secret)[^/]*\.json|id_(rsa|ed25519|ecdsa)[^/]*"
    r"|[^/]+\.(pem|key|p12|pfx|env|sqlite3?|db))$",
    re.IGNORECASE,
)

SECRET_CONTENT = re.compile(
    rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(gh[pousr]|github_pat)_[A-Za-z0-9_]{20,}"
    rb"|\bsk-ant-[\w-]{20,}|\bAKIA[0-9A-Z]{16}\b|\bGOCSPX-[\w-]{20,}"
)

COMMIT_AUTHOR = re.compile(r"^(.+?)\s*<(.+)>$")

CONFLICT_STATES = ("DD", "AU", "UD", "UA", "DU", "AA", "UU")

UNFINISHED_OPERATIONS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")


def repositories():
    return {
        "working": {"label": "Working repository", "path": dashboard_data.working_repo()},
        "game": {"label": "Game repository", "path": game_repo()},
    }


def game_repo():
    """The game checkout people edit: the one whose production manager deploys, not the served copy a deploy resets."""
    return dashboard_data.production_manager().parent.parent


def repository_changes():
    return [
        {"key": key, "label": repository["label"], **(_changes(repository["path"]) or {"available": False})}
        for key, repository in repositories().items()
    ]


def publishing_blocked():
    if settings.DASHBOARD_GIT_COMMITS:
        return ""
    return "This deployment never commits — only production publishes changes."


def publish(key, fingerprint, message, destination):
    """Commits the repository's open changes onto GitHub's main or a new pull request; the
    checkout is left alone until GitHub has the commit, so a failure loses nothing."""
    if publishing_blocked():
        raise ValueError(publishing_blocked())
    repo = repositories()[key]["path"]
    with _publishing_lock(repo), tempfile.TemporaryDirectory() as scratch:
        changes = _changes(repo)
        if changes is None:
            raise ValueError("git cannot answer in this checkout.")
        if changes["problem"]:
            raise ValueError(changes["problem"])
        if not changes["files"]:
            raise ValueError("There are no open changes to commit.")
        if changes["fingerprint"] != fingerprint:
            raise ValueError("The list of open changes is different now — review it and send again.")
        index = {"GIT_INDEX_FILE": str(Path(scratch) / "index")}
        head = _git(repo, "rev-parse", "HEAD")
        _git(repo, "read-tree", "HEAD", environment=index)
        _git(repo, "update-index", "-q", "--refresh", environment=index, accepted=(0, 1))
        _git(
            repo, "add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul",
            environment={**index, "GIT_LITERAL_PATHSPECS": "1"},
            stdin="\0".join(change["path"] for change in changes["files"]),
        )
        changed_tree = _git(repo, "write-tree", environment=index)
        commit = _commit_tree(repo, changed_tree, head, message)

        _git(repo, "fetch", "--quiet", "origin", "+refs/heads/main:refs/remotes/origin/main", timeout=NETWORK_TIMEOUT_SECONDS)
        remote_main = _git(repo, "rev-parse", "refs/remotes/origin/main")
        updates_checkout = destination == "main" and changes["branch"] == "main"
        if updates_checkout and _is_ancestor(repo, remote_main, head):
            published = commit
        elif updates_checkout and not _is_ancestor(repo, head, remote_main):
            raise ValueError(
                "This checkout's main and GitHub's main both have commits the other lacks —"
                " open a pull request instead."
            )
        else:
            published = _replayed_on(repo, remote_main, head, commit, message)

        if destination == "main":
            _git(repo, "push", "--quiet", "origin", f"{published}:refs/heads/main", timeout=NETWORK_TIMEOUT_SECONDS)
            url, text = "", f"Committed {published[:7]} to main on GitHub."
        else:
            url = _open_pull_request(repo, published, message)
            text = "Opened a pull request; merge it below."

        new_head = published if updates_checkout else head
        try:
            if _git(repo, "rev-parse", "HEAD") != head or _branch(repo) != changes["branch"]:
                raise ValueError("another commit or branch switch happened meanwhile")
            if _git(repo, "rev-parse", f"{new_head}^{{tree}}") != changed_tree:
                _git(repo, "read-tree", "-m", "-u", changed_tree, new_head, environment=index)
            if new_head != head:
                _git(repo, "update-ref", "-m", "dashboard: publish open changes", "HEAD", new_head, head)
            _git(repo, "reset", "--quiet")
        except ValueError as problem:
            text += f" The files are also still open changes in this checkout: {problem}"
    return {"text": text, "url": url}


def return_to_main():
    """Switches the working repository to an up-to-date main; git refuses when that would overwrite open changes."""
    if publishing_blocked():
        raise ValueError(publishing_blocked())
    repo = dashboard_data.working_repo()
    with _publishing_lock(repo):
        _git(repo, "fetch", "--quiet", "origin", "+refs/heads/main:refs/remotes/origin/main", timeout=NETWORK_TIMEOUT_SECONDS)
        _git(repo, "switch", "--quiet", "main")
        _git(repo, "merge", "--quiet", "--ff-only", "refs/remotes/origin/main")


def deploy_blocker():
    branch = _branch(dashboard_data.working_repo())
    if branch == "main":
        return ""
    return (
        f"The working repository is on {branch or 'no branch'}, not main —"
        " the deploy refuses until it is back on main."
    )


def _changes(repo):
    try:
        status = _git(repo, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all")
        branch = _branch(repo)
        unpushed = int(_git(repo, "rev-list", "--count", "HEAD", "--not", "--remotes=origin"))
        unfinished = any(
            (Path(repo) / _git(repo, "rev-parse", "--git-path", name)).exists()
            for name in UNFINISHED_OPERATIONS
        )
    except ValueError:
        return None
    files, withheld, problem = [], [], ""
    for line in filter(None, status.split("\0")):
        change = {"state": line[:2].strip(), "path": line[3:]}
        if line[:2] in CONFLICT_STATES or unfinished:
            problem = "A merge, rebase or conflict is unfinished in this checkout — finish it first."
        (withheld if _is_withheld(Path(repo) / change["path"], change["path"]) else files).append(change)
    listed = "\0".join([branch, *(f"{change['state']} {change['path']}" for change in files)])
    return {
        "available": True,
        "branch": branch,
        "unpushed": unpushed,
        "files": files,
        "withheld": withheld,
        "problem": problem,
        "fingerprint": hashlib.sha256(listed.encode(errors="surrogateescape")).hexdigest(),
    }


def _is_withheld(path, relative_path):
    if (path / ".git").exists():
        return True
    if path.is_symlink() or not path.is_file():
        return False
    if SECRET_FILE_NAME.search(relative_path):
        return True
    with open(path, "rb") as content:
        return SECRET_CONTENT.search(content.read(SECRET_SCAN_BYTES)) is not None


def _commit_tree(repo, tree, parent, message):
    author = COMMIT_AUTHOR.match(settings.DASHBOARD_GIT_AUTHOR)
    identity = {"GIT_AUTHOR_NAME": author[1], "GIT_AUTHOR_EMAIL": author[2]} if author else {}
    return _git(repo, "commit-tree", tree, "-p", parent, "-F", "-", environment=identity, stdin=message + "\n")


def _replayed_on(repo, remote_main, head, commit, message):
    try:
        tree = _git(repo, "merge-tree", "--write-tree", "--no-messages", f"--merge-base={head}", remote_main, commit)
    except ValueError:
        raise ValueError(
            "These changes do not fit on GitHub's main without conflicts, usually because they"
            " build on commits main lacks. Merge those first, or ask an agent to resolve it."
        )
    if tree == _git(repo, "rev-parse", f"{remote_main}^{{tree}}"):
        raise ValueError("GitHub's main already contains these changes.")
    return _commit_tree(repo, tree, remote_main, message)


def _open_pull_request(repo, commit, message):
    title, _, body = message.partition("\n")
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40].strip("-")
    branch = f"dashboard/{localtime(now()):%Y%m%d-%H%M%S}-{slug or 'changes'}"
    _git(repo, "push", "--quiet", "origin", f"{commit}:refs/heads/{branch}", timeout=NETWORK_TIMEOUT_SECONDS)
    try:
        return _run(
            repo,
            [
                dashboard_data.gh_executable(), "pr", "create", "--base", "main", "--head", branch,
                "--title", title[:200], "--body", body.strip() or title,
            ],
            timeout=NETWORK_TIMEOUT_SECONDS,
        ).split()[-1]
    except (ValueError, IndexError) as problem:
        try:
            _git(repo, "push", "--quiet", "origin", "--delete", branch, timeout=NETWORK_TIMEOUT_SECONDS)
            leftover = ""
        except ValueError:
            leftover = f" The branch {branch} is still on GitHub."
        raise ValueError(f"The pull request could not be opened: {problem}{leftover}")


@contextmanager
def _publishing_lock(repo):
    with open(Path(repo) / _git(repo, "rev-parse", "--git-path", "mmm-dashboard-publish.lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("Another publish is still running for this checkout.")
        yield


def _branch(repo):
    try:
        return _git(repo, "symbolic-ref", "--quiet", "--short", "HEAD")
    except ValueError:
        return ""


def _is_ancestor(repo, ancestor, descendant):
    return _git(repo, "rev-list", "--count", ancestor, f"^{descendant}") == "0"


def _git(repo, *arguments, **options):
    return _run(repo, ["git", *arguments], **options)


def _run(repo, command, environment=None, stdin="", timeout=LOCAL_TIMEOUT_SECONDS, accepted=(0,)):
    try:
        completed = subprocess.run(
            command,
            cwd=repo,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0", **(environment or {})},
            input=stdin,
            capture_output=True,
            text=True,
            errors="surrogateescape",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise ValueError(f"{' '.join(command[:2])} did not finish in {timeout} seconds — check GitHub before retrying.")
    except OSError as error:
        raise ValueError(str(error))
    if completed.returncode not in accepted:
        problem = (completed.stderr or completed.stdout).strip()[-600:]
        raise ValueError(f"{' '.join(command[:2])} failed: {problem}")
    return completed.stdout.rstrip("\n")
