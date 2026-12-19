"""Combine PMD and LLM findings: drop what the linter already caught, keep comments on
lines GitHub can anchor to, order by severity, and render the review."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from .diff import parse_patch
from .models import SEVERITY_ORDER, Finding, PullRequest

ICON = {"high": "🔴", "medium": "🟠", "low": "🟡"}


@dataclass
class MergeResult:
    inline: list[Finding] = field(default_factory=list)
    outside_diff: list[Finding] = field(default_factory=list)  # valid issues on lines GitHub can't anchor to
    skipped_duplicates: list[Finding] = field(default_factory=list)  # LLM comments PMD already covered
    dropped_over_limit: int = 0


def merge_findings(pr: PullRequest, pmd: list[Finding], llm: list[Finding], max_comments: int = 25,
                   line_window: int = 1) -> MergeResult:
    commentable = {f.path: parse_patch(f.patch).commentable for f in pr.java_files}
    result = MergeResult()
    pmd_spots = {(p.path, p.line) for p in pmd}

    kept: list[Finding] = list(pmd)
    for c in llm:
        near_pmd = any((c.path, c.line + d) in pmd_spots for d in range(-line_window, line_window + 1))
        if near_pmd:
            result.skipped_duplicates.append(c)
            continue
        kept.append(c)

    # Same spot reported twice by the LLM -> keep the more severe one. PMD rules stay distinct.
    unique: dict[tuple[str, int, str, str], Finding] = {}
    for f in kept:
        key = (f.path, f.line, f.source, f.rule if f.source == "pmd" else "")
        if key not in unique or SEVERITY_ORDER[f.severity] < SEVERITY_ORDER[unique[key].severity]:
            unique[key] = f

    ordered = sorted(unique.values(), key=lambda f: (SEVERITY_ORDER[f.severity], f.source != "llm", f.path, f.line))
    for f in ordered:
        if f.line in commentable.get(f.path, set()):
            result.inline.append(f)
        else:
            result.outside_diff.append(f)
    if len(result.inline) > max_comments:
        result.dropped_over_limit = len(result.inline) - max_comments
        result.inline = result.inline[:max_comments]
    return result


def comment_body(f: Finding) -> str:
    origin = f"PMD `{f.rule}`" if f.source == "pmd" else f"AI review ({f.rule})"
    return f"{ICON[f.severity]} **{f.severity.upper()}: {f.title}**\n\n{f.body}\n\n<sub>{origin}</sub>"


def review_body(pr: PullRequest, merged: MergeResult, llm_summary: str | None, llm_enabled: bool) -> str:
    counts = Counter(f.severity for f in merged.inline + merged.outside_diff)
    lines = ["## 🤖 Java PR review", ""]
    if llm_summary:
        lines += [llm_summary, ""]
    lines.append(f"**{counts['high']} high · {counts['medium']} medium · {counts['low']} low** "
                 f"across {len(pr.java_files)} changed Java file(s).")
    for sev in ("high", "medium", "low"):
        group = [f for f in merged.inline + merged.outside_diff if f.severity == sev]
        if group:
            lines += ["", f"### {ICON[sev]} {sev.capitalize()}"]
            lines += [f"- `{f.path}:{f.line}` {f.title} ({'PMD' if f.source == 'pmd' else 'AI'})" for f in group]
    notes = []
    if merged.skipped_duplicates:
        notes.append(f"{len(merged.skipped_duplicates)} AI comment(s) skipped because PMD already flagged the same lines.")
    if merged.dropped_over_limit:
        notes.append(f"{merged.dropped_over_limit} lower-severity comment(s) not posted inline to limit noise.")
    if not llm_enabled:
        notes.append("AI review was off for this run (PMD only).")
    if notes:
        lines += ["", "<sub>" + " ".join(notes) + "</sub>"]
    return "\n".join(lines)


def github_comments(merged: MergeResult) -> list[dict]:
    return [{"path": f.path, "line": f.line, "side": "RIGHT", "body": comment_body(f)} for f in merged.inline]
