import hashlib
import re
import tempfile
from pathlib import Path

from django.conf import settings
from django.utils.timezone import localtime, now

from . import dashboard_data
from .main_publishing import (
    NETWORK_TIMEOUT_SECONDS,
    checked_out_branch,
    commit_tree,
    fetch_main,
    git,
    has_unfinished_operation,
    is_ancestor,
    publish_paths,
    publishing_lock,
    run,
)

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

CONFLICT_STATES = ("DD", "AU", "UD", "UA", "DU", "AA", "UU")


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
    if key == "working" and destination != "main":
        raise ValueError("The working repository publishes to main only.")
    repo = repositories()[key]["path"]
    with publishing_lock(repo), tempfile.TemporaryDirectory() as scratch:
        changes = _changes(repo)
        if changes is None:
            raise ValueError("git cannot answer in this checkout.")
        if changes["problem"]:
            raise ValueError(changes["problem"])
        if not changes["files"]:
            raise ValueError("There are no open changes to commit.")
        if changes["fingerprint"] != fingerprint:
            raise ValueError("The list of open changes is different now — review it and send again.")
        if key == "working" and changes["branch"] != "main":
            published = publish_paths(repo, [change["path"] for change in changes["files"]], message, partially=True)
            text = (
                f"Committed {published['commit'][:7]} to main on GitHub; the files stay in this checkout."
                if published["commit"]
                else "GitHub's main already has these changes."
            )
            if published["differing"]:
                text += (
                    " Left as open changes, because their version on this branch differs from main's: "
                    + ", ".join(published["differing"]) + "."
                )
            if published["unrecorded"]:
                text += f" This checkout could not record the commit, so the files are still open changes: {published['unrecorded']}"
            return {"text": text, "url": ""}
        index = {"GIT_INDEX_FILE": str(Path(scratch) / "index")}
        head = git(repo, "rev-parse", "HEAD")
        git(repo, "read-tree", "HEAD", environment=index)
        git(repo, "update-index", "-q", "--refresh", environment=index, accepted=(0, 1))
        git(
            repo, "add", "-A", "--pathspec-from-file=-", "--pathspec-file-nul",
            environment={**index, "GIT_LITERAL_PATHSPECS": "1"},
            stdin="\0".join(change["path"] for change in changes["files"]),
        )
        changed_tree = git(repo, "write-tree", environment=index)
        commit = commit_tree(repo, changed_tree, head, message)

        fetch_main(repo)
        remote_main = git(repo, "rev-parse", "refs/remotes/origin/main")
        updates_checkout = destination == "main" and changes["branch"] == "main"
        if updates_checkout and is_ancestor(repo, remote_main, head):
            published = commit
        elif updates_checkout and not is_ancestor(repo, head, remote_main):
            raise ValueError(
                "This checkout's main and GitHub's main both have commits the other lacks — "
                + ("bring it up to date with GitHub first." if key == "working" else "open a pull request instead.")
            )
        else:
            published = _replayed_on(repo, remote_main, head, commit, message)

        if destination == "main":
            git(repo, "push", "--quiet", "origin", f"{published}:refs/heads/main", timeout=NETWORK_TIMEOUT_SECONDS)
            url, text = "", f"Committed {published[:7]} to main on GitHub."
        else:
            url = _open_pull_request(repo, published, message)
            text = "Opened a pull request; merge it below."

        new_head = published if updates_checkout else head
        try:
            if git(repo, "rev-parse", "HEAD") != head or checked_out_branch(repo) != changes["branch"]:
                raise ValueError("another commit or branch switch happened meanwhile")
            if git(repo, "rev-parse", f"{new_head}^{{tree}}") != changed_tree:
                git(repo, "read-tree", "-m", "-u", changed_tree, new_head, environment=index)
            if new_head != head:
                git(repo, "update-ref", "-m", "dashboard: publish open changes", "HEAD", new_head, head)
            git(repo, "reset", "--quiet")
        except ValueError as problem:
            text += f" The files are also still open changes in this checkout: {problem}"
    return {"text": text, "url": url}


def _changes(repo):
    try:
        status = git(repo, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all")
        branch = checked_out_branch(repo)
        unpushed = int(git(repo, "rev-list", "--count", "HEAD", "--not", "--remotes=origin"))
        unfinished = has_unfinished_operation(repo)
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


def _replayed_on(repo, remote_main, head, commit, message):
    try:
        tree = git(repo, "merge-tree", "--write-tree", "--no-messages", f"--merge-base={head}", remote_main, commit)
    except ValueError:
        raise ValueError(
            "These changes do not fit on GitHub's main without conflicts, usually because they"
            " build on commits main lacks. Merge those first, or ask an agent to resolve it."
        )
    if tree == git(repo, "rev-parse", f"{remote_main}^{{tree}}"):
        raise ValueError("GitHub's main already contains these changes.")
    return commit_tree(repo, tree, remote_main, message)


def _open_pull_request(repo, commit, message):
    title, _, body = message.partition("\n")
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40].strip("-")
    branch = f"dashboard/{localtime(now()):%Y%m%d-%H%M%S}-{slug or 'changes'}"
    git(repo, "push", "--quiet", "origin", f"{commit}:refs/heads/{branch}", timeout=NETWORK_TIMEOUT_SECONDS)
    try:
        return run(
            repo,
            [
                dashboard_data.gh_executable(), "pr", "create", "--base", "main", "--head", branch,
                "--title", title[:200], "--body", body.strip() or title,
            ],
            timeout=NETWORK_TIMEOUT_SECONDS,
        ).split()[-1]
    except (ValueError, IndexError) as problem:
        try:
            git(repo, "push", "--quiet", "origin", "--delete", branch, timeout=NETWORK_TIMEOUT_SECONDS)
            leftover = ""
        except ValueError:
            leftover = f" The branch {branch} is still on GitHub."
        raise ValueError(f"The pull request could not be opened: {problem}{leftover}")
