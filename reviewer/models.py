"""Data passed between the agent's steps."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

Severity = Literal["high", "medium", "low"]
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}


@dataclass
class ChangedFile:
    path: str
    status: str  # added | modified | renamed | removed
    patch: str  # unified diff hunks for this file ("" for binary/huge files)
    content: str | None = None  # file content at the PR head


@dataclass
class PullRequest:
    repo: str
    number: int
    title: str
    body: str
    head_sha: str
    files: list[ChangedFile] = field(default_factory=list)

    @property
    def java_files(self) -> list[ChangedFile]:
        return [f for f in self.files if f.path.endswith(".java") and f.status != "removed" and f.content is not None]


@dataclass
class Finding:
    """One review comment candidate, from PMD or from the LLM."""

    path: str
    line: int
    severity: Severity
    title: str
    body: str
    source: Literal["pmd", "llm"]
    rule: str | None = None  # PMD rule name or LLM category


class LLMComment(BaseModel):
    path: str = Field(description="File path exactly as given in the diff header")
    line: int = Field(description="Line number in the NEW version of the file (the number shown before the |)")
    severity: Severity = Field(description="high = bug or security issue, medium = likely problem, low = minor")
    category: Literal["logic", "edge_case", "naming", "error_handling", "concurrency", "performance", "security", "readability"]
    title: str = Field(description="Short headline, under 10 words")
    body: str = Field(description="What is wrong, why it matters, and a concrete fix. 1-4 sentences.")


class LLMReview(BaseModel):
    comments: list[LLMComment] = Field(default_factory=list)
    summary: str = Field(description="2-3 sentence overall assessment of the change")
