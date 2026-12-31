import fcntl
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

LOCAL_TIMEOUT_SECONDS = 15

NETWORK_TIMEOUT_SECONDS = 30

LOCK_TIMEOUT_SECONDS = 10

UNFINISHED_OPERATIONS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")

UNPUBLISHED_FILE = "mmm-dashboard-unpublished.json"


def publish_paths(repo, paths, message, author="", partially=False):
    """Commits only these paths onto GitHub's main, then onto the checked-out branch without pushing it.
    A path whose version on the branch differs from main's is never published: it stops everything, or stays behind when partially."""
    repo = Path(repo)
    paths = [path for path in paths if not any(str(parent) in paths for parent in Path(path).parents)]
    branch, head = checked_out_branch(repo), git(repo, "rev-parse", "HEAD")
    in_head = _objects(repo, head, paths)
    paths = [path for path in paths if path in in_head or os.path.lexists(repo / path)]
    with tempfile.TemporaryDirectory() as scratch:
        index = {"GIT_INDEX_FILE": str(Path(scratch) / "index")}
        git(repo, "read-tree", head, environment=index)
        _git_on_paths(repo, paths, "add", "-A", environment=index)
        saved_tree = git(repo, "write-tree", environment=index)
        saved = _objects(repo, saved_tree, paths)
        changed = [path for path in paths if saved.get(path) != in_head.get(path)]
        if not changed:
            return {"commit": "", "differing": [], "unrecorded": ""}

        fetch_main(repo)
        remote_main = git(repo, "rev-parse", "refs/remotes/origin/main")
        on_main = _objects(repo, remote_main, changed)
        attempts = _unpublished(repo)
        differing = [
            path
            for path in changed
            if on_main.get(path) not in (in_head.get(path), saved.get(path))
            and attempts.get(path, {}).get("versions") != [in_head.get(path), on_main.get(path)]
        ]
        published_paths = [path for path in changed if path not in differing]
        if differing and not (partially and published_paths):
            raise ValueError(
                f"{', '.join(differing)}: the version committed on {branch or 'this detached checkout'}"
                " differs from GitHub's main, so publishing would mix in unmerged work."
                " Merge that branch, or bring it up to date with main, first."
            )

        git(repo, "read-tree", remote_main, environment=index)
        _git_on_paths(repo, published_paths, "reset", "--quiet", saved_tree, environment=index)
        tree = git(repo, "write-tree", environment=index)
        commit = ""
        if tree != git(repo, "rev-parse", f"{remote_main}^{{tree}}"):
            commit = commit_tree(repo, tree, remote_main, message, author)
            with _unpublished_update(repo) as unpublished:
                for path in published_paths:
                    unpublished[path] = {
                        "notice": unpublished.get(path, {}).get("notice", ""),
                        "versions": [in_head.get(path), saved.get(path)],
                    }
            git(repo, "push", "--quiet", "origin", f"{commit}:refs/heads/main", timeout=NETWORK_TIMEOUT_SECONDS)
        with _unpublished_update(repo) as unpublished:
            for path in published_paths:
                unpublished.get(path, {})["notice"] = ""

        try:
            if has_unfinished_operation(repo):
                raise ValueError("a merge or rebase is unfinished here")
            local_main, _, main_worktree = git(
                repo, "for-each-ref", "--format=%(objectname) %(worktreepath)", "refs/heads/main"
            ).partition(" ")
            if local_main and not main_worktree and is_ancestor(repo, local_main, commit or remote_main):
                git(repo, "update-ref", "refs/heads/main", commit or remote_main, local_main)
            current = git(repo, "rev-parse", "HEAD")
            if checked_out_branch(repo) != branch or _objects(repo, current, published_paths) != {
                path: in_head[path] for path in published_paths if path in in_head
            }:
                raise ValueError("another commit or branch switch happened meanwhile")
            git(repo, "read-tree", current, environment=index)
            _git_on_paths(repo, published_paths, "reset", "--quiet", saved_tree, environment=index)
            recorded = commit_tree(repo, git(repo, "write-tree", environment=index), current, message, author)
            with _replaced_index(repo, Path(scratch) / "checkout-index") as checkout_index:
                _git_on_paths(repo, published_paths, "reset", "--quiet", recorded, environment=checkout_index)
                git(repo, "update-ref", "-m", "dashboard: record published paths", "HEAD", recorded, current)
        except (OSError, ValueError) as problem:
            return {"commit": commit, "differing": differing, "unrecorded": str(problem)}
        with _unpublished_update(repo) as unpublished:
            for path in published_paths:
                unpublished.pop(path, None)
    return {"commit": commit, "differing": differing, "unrecorded": ""}


def keep_notice(repo, paths, notice):
    with _unpublished_update(repo) as unpublished:
        for path in paths:
            unpublished[path] = {"versions": None, **unpublished.get(path, {}), "notice": notice}


def notices(repo):
    """The kept notices whose paths are still open changes, so one disappears once its edit is committed or reverted."""
    return " ".join(
        dict.fromkeys(
            entry["notice"]
            for path, entry in _unpublished(repo).items()
            if entry["notice"] and _is_open_change(repo, path)
        )
    )


def publishing_lock(repo):
    return _file_lock(repo, "mmm-dashboard-publish.lock")


@contextmanager
def _file_lock(repo, name):
    with open(Path(repo) / git(repo, "rev-parse", "--git-path", name), "w") as lock:
        deadline = time.monotonic() + LOCK_TIMEOUT_SECONDS
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > deadline:
                    raise ValueError("Another publish is still running for this checkout.")
                time.sleep(0.1)
        yield


def fetch_main(repo):
    git(repo, "fetch", "--quiet", "origin", "+refs/heads/main:refs/remotes/origin/main", timeout=NETWORK_TIMEOUT_SECONDS)


def commit_tree(repo, tree, parent, message, author=""):
    identity = {}
    if author:
        named = re.fullmatch(r"\s*(.+?)\s*<(.+)>\s*", author)
        if named is None:
            raise ValueError(f"The commit author {author} is not written as Name <email>.")
        identity = {"GIT_AUTHOR_NAME": named[1], "GIT_AUTHOR_EMAIL": named[2]}
    return git(repo, "commit-tree", tree, "-p", parent, "-F", "-", stdin=message + "\n", environment=identity)


def checked_out_branch(repo):
    try:
        return git(repo, "symbolic-ref", "--quiet", "--short", "HEAD")
    except ValueError:
        return ""


def has_unfinished_operation(repo):
    return any(
        (Path(repo) / git(repo, "rev-parse", "--git-path", name)).exists() for name in UNFINISHED_OPERATIONS
    )


def is_ancestor(repo, ancestor, descendant):
    return git(repo, "rev-list", "--count", ancestor, f"^{descendant}") == "0"


def git(repo, *arguments, **options):
    return run(repo, ["git", *arguments], **options)


def run(repo, command, environment=None, stdin="", timeout=LOCAL_TIMEOUT_SECONDS, accepted=(0,)):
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


def _git_on_paths(repo, paths, *arguments, environment=None):
    if paths:
        git(
            repo, *arguments, "--pathspec-from-file=-", "--pathspec-file-nul",
            environment={**(environment or {}), "GIT_LITERAL_PATHSPECS": "1"},
            stdin="\0".join(paths),
        )


def _objects(repo, tree, paths):
    if not paths:
        return {}
    entries = git(repo, "ls-tree", "-z", tree, "--", *paths).split("\0")
    return {path: identity for identity, _, path in (entry.partition("\t") for entry in entries if entry)}


def _is_open_change(repo, path):
    return bool(
        git(
            repo, "status", "--porcelain", "--", path,
            environment={"GIT_LITERAL_PATHSPECS": "1", "GIT_OPTIONAL_LOCKS": "0"},
        )
    )


def _unpublished_file(repo):
    return Path(repo) / git(repo, "rev-parse", "--git-path", UNPUBLISHED_FILE)


def _unpublished(repo):
    file = _unpublished_file(repo)
    return json.loads(file.read_text()) if file.is_file() else {}


@contextmanager
def _unpublished_update(repo):
    """Has its own lock, so a save that timed out on the publishing lock can still keep its notice."""
    with _file_lock(repo, f"{UNPUBLISHED_FILE}.lock"):
        unpublished = _unpublished(repo)
        yield unpublished
        file = _unpublished_file(repo)
        replacement = file.with_name(f"{file.name}.tmp")
        replacement.write_text(
            json.dumps({path: entry for path, entry in unpublished.items() if _is_open_change(repo, path)})
        )
        replacement.replace(file)


@contextmanager
def _replaced_index(repo, scratch_index):
    """Holds git's own index lock and swaps the edited copy in at the end; on a failure the checkout's index is untouched."""
    index = Path(repo) / git(repo, "rev-parse", "--git-path", "index")
    index_lock = index.with_name(f"{index.name}.lock")
    try:
        index_lock.touch(exist_ok=False)
    except FileExistsError:
        raise ValueError("another git command is using this checkout")
    try:
        shutil.copyfile(index, scratch_index)
        yield {"GIT_INDEX_FILE": str(scratch_index)}
        shutil.copyfile(scratch_index, index_lock)
        index_lock.replace(index)
    except BaseException:
        index_lock.unlink(missing_ok=True)
        raise
