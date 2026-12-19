"""Dry-run the reviewer on real pull requests from open-source Java repositories.

Nothing is posted anywhere: each PR's merge ref is fetched with plain git
(``refs/pull/<n>/merge``), the diff is HEAD^1..HEAD, and the review is written to
eval/results/ instead of GitHub.

    # pick the newest open PRs that change Java files and save the list
    python -m eval.run_public_prs --discover --per-repo 5

    # review every PR in eval/public_prs.txt (add --no-llm for PMD only)
    python -m eval.run_public_prs
"""
from __future__ import annotations

import argparse
import json
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from reviewer.graph import build_review_graph, summarize
from reviewer.localgit import pull_request_from_git

HERE = Path(__file__).resolve().parent
PR_LIST = HERE / "public_prs.txt"
RESULTS = HERE / "results"
CACHE = Path.home() / ".cache" / "java-pr-review-agent" / "repos"
DEFAULT_REPOS = ["apache/commons-lang", "apache/commons-io", "apache/commons-text", "google/gson", "jhy/jsoup"]


def git(repo_dir: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo_dir), *args], capture_output=True, text=True, check=check)


def repo_cache(repo: str) -> Path:
    d = CACHE / repo.replace("/", "__")
    if not (d / ".git").exists():
        d.mkdir(parents=True, exist_ok=True)
        git(d, "init", "-q")
        git(d, "remote", "add", "origin", f"https://github.com/{repo}")
    return d


def fetch_pr(repo: str, number: int) -> Path:
    d = repo_cache(repo)
    ref = f"refs/remotes/pr/{number}"
    git(d, "fetch", "-q", "--depth", "2", "origin", f"+refs/pull/{number}/merge:{ref}")
    return d


def changes_java(repo: str, number: int) -> bool:
    d = fetch_pr(repo, number)
    names = git(d, "diff", "--name-only", f"pr/{number}^1", f"pr/{number}").stdout.split()
    return any(n.endswith(".java") for n in names)


def discover(repos: list[str], per_repo: int) -> list[str]:
    picked = []
    for repo in repos:
        out = subprocess.run(["git", "ls-remote", f"https://github.com/{repo}", "refs/pull/*/merge"],
                             capture_output=True, text=True, check=True).stdout
        numbers = sorted((int(l.split("/")[2]) for l in out.splitlines()), reverse=True)
        n_found = 0
        for n in numbers:
            if n_found >= per_repo:
                break
            try:
                if changes_java(repo, n):
                    picked.append(f"{repo}#{n}")
                    n_found += 1
            except subprocess.CalledProcessError:
                continue
        print(f"{repo}: {n_found} PRs")
    return picked


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--discover", action="store_true")
    ap.add_argument("--repos", nargs="+", default=DEFAULT_REPOS)
    ap.add_argument("--per-repo", type=int, default=5)
    ap.add_argument("--no-llm", action="store_true")
    args = ap.parse_args()

    if args.discover:
        PR_LIST.write_text("\n".join(discover(args.repos, args.per_repo)) + "\n")
        print(f"wrote {PR_LIST}")

    llm = None
    if not args.no_llm:
        from reviewer.llm import get_chat_model

        llm = get_chat_model()

    RESULTS.mkdir(exist_ok=True)
    rows, reviews = [], {}
    for item in [l.strip() for l in PR_LIST.read_text().splitlines() if l.strip()]:
        repo, num = item.split("#")
        number = int(num)
        try:
            d = fetch_pr(repo, number)
            pr_fetch = lambda: pull_request_from_git(d, f"pr/{number}^1", f"pr/{number}", repo=repo,  # noqa: E731
                                                      number=number)
            captured = {}
            graph = build_review_graph(pr_fetch, llm, lambda pr, body, comments: captured.update(
                body=body, comments=comments))
            t0 = time.time()
            state = graph.invoke({})
            stats = summarize(state) | {"seconds": round(time.time() - t0, 1)}
            reviews[item] = captured
        except Exception as exc:  # network / git problems: record and move on
            stats = {"repo": repo, "number": number, "errors": [f"{type(exc).__name__}: {exc}"]}
        rows.append(stats)
        print(json.dumps(stats))
        if llm is not None:
            time.sleep(4)  # stay under free-tier request limits

    ok = [r for r in rows if not r.get("errors") and "java_files" in r]
    totals = {k: sum(r.get(k, 0) for r in ok) for k in
              ("java_files", "pmd_findings", "llm_comments", "skipped_as_duplicate", "inline_comments")}
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "mode": "pmd+llm" if llm is not None else "pmd-only",
        "prs_attempted": len(rows), "prs_reviewed": len(ok),
        "repos": sorted({r["repo"] for r in ok}), "totals": totals, "per_pr": rows,
    }
    tag = "pmd_llm" if llm is not None else "pmd_only"
    (RESULTS / f"public_prs_{tag}.json").write_text(json.dumps(summary, indent=2) + "\n")
    (RESULTS / f"public_prs_{tag}_reviews.json").write_text(json.dumps(reviews, indent=2) + "\n")
    (RESULTS / f"public_prs_{tag}.md").write_text(to_markdown(summary))
    print(json.dumps({k: v for k, v in summary.items() if k != "per_pr"}, indent=2))


def to_markdown(s: dict) -> str:
    lines = [f"# Dry run on real open-source PRs ({s['mode']})", "",
             f"Generated {s['generated_at']}. Reviewed {s['prs_reviewed']} of {s['prs_attempted']} PRs from "
             f"{', '.join(s['repos'])}. Nothing was posted to these repositories.", "",
             "| PR | Java files | PMD findings | AI comments | AI skipped (PMD dup) | Inline comments | Errors |",
             "|---|---|---|---|---|---|---|"]
    for r in s["per_pr"]:
        lines.append(f"| {r['repo']}#{r['number']} | {r.get('java_files', '-')} | {r.get('pmd_findings', '-')} | "
                     f"{r.get('llm_comments', '-')} | {r.get('skipped_as_duplicate', '-')} | "
                     f"{r.get('inline_comments', '-')} | {'; '.join(r.get('errors', []))[:80]} |")
    t = s["totals"]
    lines += ["", f"**Totals:** {t['java_files']} Java files, {t['pmd_findings']} PMD findings on changed lines, "
                  f"{t['llm_comments']} AI comments ({t['skipped_as_duplicate']} skipped as PMD duplicates), "
                  f"{t['inline_comments']} inline comments.", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    main()
