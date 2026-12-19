"""Command line entry point.

    # In GitHub Actions (reads the PR number from the event):
    python -m reviewer

    # Any PR, without posting (prints the review):
    python -m reviewer --repo owner/name --pr 123 --dry-run

    # A local checkout, comparing two refs:
    python -m reviewer --local path/to/repo --base HEAD^1 --head HEAD --dry-run
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .github import GitHubClient
from .graph import build_review_graph, summarize
from .localgit import pull_request_from_git
from .llm import get_chat_model


def _event_pr() -> tuple[str, int] | None:
    path = os.getenv("GITHUB_EVENT_PATH")
    if not path or not Path(path).exists():
        return None
    event = json.loads(Path(path).read_text())
    pr = event.get("pull_request") or {}
    if not pr:
        return None
    return os.environ["GITHUB_REPOSITORY"], int(pr["number"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="reviewer", description="AI code review for Java pull requests")
    ap.add_argument("--repo", help="owner/name")
    ap.add_argument("--pr", type=int, help="pull request number")
    ap.add_argument("--local", type=Path, help="review a local git checkout instead of the API")
    ap.add_argument("--base", default="HEAD^1")
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--dry-run", action="store_true", help="print the review instead of posting it")
    ap.add_argument("--no-llm", action="store_true", help="PMD only")
    ap.add_argument("--max-comments", type=int, default=int(os.getenv("MAX_COMMENTS", "25")))
    ap.add_argument("--json", type=Path, help="write the review and stats as JSON")
    args = ap.parse_args(argv)

    llm = None if args.no_llm else get_chat_model()
    gh: GitHubClient | None = None

    if args.local:
        fetch = lambda: pull_request_from_git(args.local, args.base, args.head, repo=str(args.local))  # noqa: E731
        args.dry_run = True
    else:
        target = (args.repo, args.pr) if args.repo and args.pr else _event_pr()
        if not target:
            ap.error("give --repo and --pr, --local, or run inside a pull_request workflow")
        gh = GitHubClient()
        fetch = lambda: gh.get_pull_request(*target)  # noqa: E731

    def publish(pr, body, comments):
        if args.dry_run:
            return None
        if not comments and "0 high · 0 medium · 0 low" in body and llm is None:
            return None  # nothing to say
        return gh.create_review(pr.repo, pr.number, pr.head_sha, body, comments)

    graph = build_review_graph(fetch, llm, publish, max_comments=args.max_comments)
    state = graph.invoke({})
    stats = summarize(state)

    if args.dry_run:
        print(state.get("body", "No Java files changed."))
        for c in state.get("comments", []):
            print(f"\n--- {c['path']}:{c['line']}\n{c['body']}")
    print("\n" + json.dumps(stats), file=sys.stderr)
    if args.json:
        args.json.write_text(json.dumps({"stats": stats, "body": state.get("body"),
                                         "comments": state.get("comments", [])}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
