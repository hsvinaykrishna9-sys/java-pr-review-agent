"""LangGraph pipeline:

    START -> fetch_pr -> run_pmd -> llm_review -> merge -> publish -> END
                              \\-- (no Java files) ------------------> END
"""
from __future__ import annotations

from typing import Any, Callable, TypedDict

from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.graph import END, START, StateGraph

from .llm import llm_review, to_findings
from .merge import MergeResult, github_comments, merge_findings, review_body
from .models import Finding, PullRequest
from .pmd import run_pmd_on_pr


class ReviewState(TypedDict, total=False):
    pr: PullRequest
    pmd: list[Finding]
    llm: list[Finding]
    llm_summary: str | None
    merged: MergeResult
    body: str
    comments: list[dict]
    posted: dict | None
    errors: list[str]


def build_review_graph(
    fetch: Callable[[], PullRequest],
    llm: BaseChatModel | None,
    publish: Callable[[PullRequest, str, list[dict]], dict | None],
    pmd_runner: Callable[[PullRequest], list[Finding]] = run_pmd_on_pr,
    max_comments: int = 25,
):
    def fetch_pr(_: ReviewState) -> dict:
        return {"pr": fetch(), "errors": []}

    def has_java(state: ReviewState) -> str:
        return "run_pmd" if state["pr"].java_files else END

    def run_pmd(state: ReviewState) -> dict:
        try:
            return {"pmd": pmd_runner(state["pr"])}
        except Exception as exc:  # keep going with the LLM review if PMD breaks
            return {"pmd": [], "errors": state["errors"] + [f"PMD: {exc}"]}

    def review(state: ReviewState) -> dict:
        if llm is None:
            return {"llm": [], "llm_summary": None}
        try:
            r = llm_review(llm, state["pr"], state["pmd"])
            return {"llm": to_findings(r), "llm_summary": r.summary}
        except Exception as exc:
            return {"llm": [], "llm_summary": None, "errors": state["errors"] + [f"LLM: {exc}"]}

    def merge(state: ReviewState) -> dict:
        merged = merge_findings(state["pr"], state["pmd"], state["llm"], max_comments=max_comments)
        body = review_body(state["pr"], merged, state.get("llm_summary"), llm_enabled=llm is not None)
        return {"merged": merged, "body": body, "comments": github_comments(merged)}

    def publish_review(state: ReviewState) -> dict:
        return {"posted": publish(state["pr"], state["body"], state["comments"])}

    g = StateGraph(ReviewState)
    g.add_node("fetch_pr", fetch_pr)
    g.add_node("run_pmd", run_pmd)
    g.add_node("llm_review", review)
    g.add_node("merge", merge)
    g.add_node("publish", publish_review)
    g.add_edge(START, "fetch_pr")
    g.add_conditional_edges("fetch_pr", has_java, ["run_pmd", END])
    g.add_edge("run_pmd", "llm_review")
    g.add_edge("llm_review", "merge")
    g.add_edge("merge", "publish")
    g.add_edge("publish", END)
    return g.compile()


def summarize(state: dict[str, Any]) -> dict[str, Any]:
    pr: PullRequest = state["pr"]
    merged: MergeResult | None = state.get("merged")
    return {
        "repo": pr.repo, "number": pr.number, "java_files": len(pr.java_files),
        "pmd_findings": len(state.get("pmd", [])), "llm_comments": len(state.get("llm", [])),
        "skipped_as_duplicate": len(merged.skipped_duplicates) if merged else 0,
        "inline_comments": len(merged.inline) if merged else 0,
        "outside_diff": len(merged.outside_diff) if merged else 0,
        "errors": state.get("errors", []),
    }
