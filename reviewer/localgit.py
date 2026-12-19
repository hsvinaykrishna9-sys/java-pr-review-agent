"""Build a PullRequest from a local git checkout (dry runs and evaluation on public PRs).

For a GitHub PR, fetch its merge ref: ``git fetch --depth 2 origin pull/<n>/merge`` and
compare ``HEAD^1`` (the base) with ``HEAD`` (base + the PR). That is exactly the diff
GitHub shows, without needing API access.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from .models import ChangedFile, PullRequest

STATUS = {"A": "added", "M": "modified", "D": "removed", "R": "renamed"}


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def pull_request_from_git(repo_dir: Path, base: str, head: str, repo: str = "local", number: int = 0,
                          title: str = "") -> PullRequest:
    files: list[ChangedFile] = []
    for line in _git(repo_dir, "diff", "--name-status", "-M", base, head).splitlines():
        parts = line.split("\t")
        code, path = parts[0][0], parts[-1]
        patch_full = _git(repo_dir, "diff", "-U3", base, head, "--", path)
        # Keep only the hunks, like GitHub's "patch" field.
        idx = patch_full.find("\n@@")
        patch = patch_full[idx + 1:] if idx >= 0 else ""
        cf = ChangedFile(path=path, status=STATUS.get(code, "modified"), patch=patch)
        if path.endswith(".java") and cf.status != "removed" and patch:
            cf.content = _git(repo_dir, "show", f"{head}:{path}")
        files.append(cf)
    head_sha = _git(repo_dir, "rev-parse", head).strip()
    return PullRequest(repo=repo, number=number, title=title, body="", head_sha=head_sha, files=files)
