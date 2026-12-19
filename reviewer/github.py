"""Minimal GitHub REST client: read a pull request and post a review with inline comments."""
from __future__ import annotations

import base64
import os

import httpx

from .models import ChangedFile, PullRequest

API = os.getenv("GITHUB_API_URL", "https://api.github.com")


class GitHubClient:
    def __init__(self, token: str | None = None, api_url: str = API, transport: httpx.BaseTransport | None = None):
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
                   "User-Agent": "java-pr-review-agent"}
        token = token or os.getenv("GITHUB_TOKEN")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.http = httpx.Client(base_url=api_url, headers=headers, timeout=30, transport=transport)

    def _get(self, url: str, **params) -> httpx.Response:
        r = self.http.get(url, params=params or None)
        r.raise_for_status()
        return r

    def get_pull_request(self, repo: str, number: int, max_files: int = 300) -> PullRequest:
        pr = self._get(f"/repos/{repo}/pulls/{number}").json()
        head_sha = pr["head"]["sha"]
        files: list[ChangedFile] = []
        page = 1
        while len(files) < max_files:
            batch = self._get(f"/repos/{repo}/pulls/{number}/files", per_page=100, page=page).json()
            if not batch:
                break
            for f in batch:
                cf = ChangedFile(path=f["filename"], status=f["status"], patch=f.get("patch", ""))
                if cf.path.endswith(".java") and cf.status != "removed" and cf.patch:
                    cf.content = self.get_file(pr["head"]["repo"]["full_name"] if pr["head"].get("repo") else repo,
                                               cf.path, head_sha)
                files.append(cf)
            if len(batch) < 100:
                break
            page += 1
        return PullRequest(repo=repo, number=number, title=pr.get("title", ""), body=pr.get("body") or "",
                           head_sha=head_sha, files=files)

    def get_file(self, repo: str, path: str, ref: str) -> str | None:
        r = self.http.get(f"/repos/{repo}/contents/{path}", params={"ref": ref})
        if r.status_code == 404:
            return None
        r.raise_for_status()
        data = r.json()
        if data.get("encoding") == "base64":
            return base64.b64decode(data["content"]).decode("utf-8", errors="replace")
        return None

    def create_review(self, repo: str, number: int, commit_id: str, body: str, comments: list[dict]) -> dict:
        """One review with all inline comments, so the PR author gets a single notification."""
        payload = {"commit_id": commit_id, "event": "COMMENT", "body": body, "comments": comments}
        r = self.http.post(f"/repos/{repo}/pulls/{number}/reviews", json=payload)
        r.raise_for_status()
        return r.json()
