"""LLM review of the diff (logic, naming, edge cases), told what PMD already reported."""
from __future__ import annotations

import os

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from .diff import annotate_patch
from .models import Finding, LLMReview, PullRequest

SYSTEM = """You are a senior Java reviewer. Review only the changes in this pull request.

Focus on what a static analyser cannot see: logic errors, wrong conditions, off-by-one errors,
missing null / empty / boundary handling, resource leaks, broken error handling, concurrency
problems, security issues, and misleading names. Skip formatting and style nitpicks.

Rules:
- Comment only on lines that start with a line number (new code). Use that number as `line`.
- Do NOT repeat anything in the "Already reported by PMD" list.
- Prefer a few high-value comments over many small ones. Return an empty list if the change is fine.
- Each comment: what is wrong, why it matters, and a concrete fix."""

MAX_DIFF_CHARS = int(os.getenv("MAX_DIFF_CHARS", "60000"))


def get_chat_model() -> BaseChatModel:
    provider = os.getenv("LLM_PROVIDER", "gemini")
    model = os.getenv("LLM_MODEL", "gemini-2.5-flash")
    if provider == "gemini":
        if not (os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")):
            raise RuntimeError("Set GEMINI_API_KEY (or GOOGLE_API_KEY) for the LLM review, or pass --no-llm.")
        os.environ.setdefault("GOOGLE_API_KEY", os.getenv("GEMINI_API_KEY", ""))
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(model=model, temperature=0)
    if provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(model=model, temperature=0)
    raise ValueError(f"Unknown LLM_PROVIDER {provider!r}")


def build_prompt(pr: PullRequest, pmd_findings: list[Finding]) -> str:
    parts = [f"Pull request: {pr.title}".strip(), (pr.body or "")[:2000], ""]
    budget = MAX_DIFF_CHARS
    for f in pr.java_files:
        block = f"### {f.path}\n{annotate_patch(f.patch)}\n"
        if len(block) > budget:
            parts.append(f"### {f.path}\n(diff omitted: too large)\n")
            continue
        parts.append(block)
        budget -= len(block)
    parts.append("Already reported by PMD (do not repeat):")
    parts += [f"- {p.path}:{p.line} {p.rule}" for p in pmd_findings] or ["- (nothing)"]
    return "\n".join(parts)


def llm_review(llm: BaseChatModel, pr: PullRequest, pmd_findings: list[Finding]) -> LLMReview:
    if not pr.java_files:
        return LLMReview(comments=[], summary="No Java changes to review.")
    result = llm.with_structured_output(LLMReview).invoke(
        [SystemMessage(SYSTEM), HumanMessage(build_prompt(pr, pmd_findings))]
    )
    return result if isinstance(result, LLMReview) else LLMReview.model_validate(result)


def to_findings(review: LLMReview) -> list[Finding]:
    return [Finding(path=c.path, line=c.line, severity=c.severity, title=c.title, body=c.body,
                    source="llm", rule=c.category) for c in review.comments]
