"""Read-only git helpers. Safe on non-git directories."""
import subprocess
from pathlib import Path


def is_git_repo(project_root: Path) -> bool:
    result = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"],
        cwd=project_root, capture_output=True, text=True,
    )
    return result.returncode == 0 and result.stdout.strip() == "true"


def commits_since(project_root: Path, since_iso: str) -> list[dict]:
    """Return commits authored since the given ISO-8601 timestamp.

    Returns a list of {sha, author, date, message} dicts. Empty list if not a repo.
    """
    if not is_git_repo(project_root):
        return []
    fmt = "%H%x09%an%x09%aI%x09%s"
    result = subprocess.run(
        ["git", "log", f"--since={since_iso}", f"--pretty=format:{fmt}"],
        cwd=project_root, capture_output=True, text=True,
    )
    if result.returncode != 0:
        return []
    out: list[dict] = []
    for line in result.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t", 3)
        if len(parts) != 4:
            continue
        sha, author, date, message = parts
        out.append({"sha": sha, "author": author, "date": date, "message": message})
    return out


def changed_files(project_root: Path) -> list[str]:
    """Paths with uncommitted changes (modified, added, deleted, untracked)."""
    if not is_git_repo(project_root):
        return []
    result = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"],
        cwd=project_root, capture_output=True, text=True,
    )
    if result.returncode != 0:
        return []
    out: list[str] = []
    for line in result.stdout.splitlines():
        if len(line) < 4:
            continue
        path = line[3:]
        if " -> " in path:  # rename: "old -> new"
            path = path.split(" -> ", 1)[1]
        out.append(path.strip().strip('"'))
    return out


def changed_file_hashes(project_root: Path) -> dict[str, str | None]:
    """Uncommitted paths with the SHA-256 of their current content (None if gone)."""
    import hashlib

    out: dict[str, str | None] = {}
    for rel in changed_files(project_root):
        target = project_root / rel
        try:
            out[rel] = hashlib.sha256(target.read_bytes()).hexdigest() if target.is_file() else None
        except OSError:
            out[rel] = None
    return out


def head_commit(project_root: Path) -> str | None:
    if not is_git_repo(project_root):
        return None
    result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=project_root,
                            capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else None
