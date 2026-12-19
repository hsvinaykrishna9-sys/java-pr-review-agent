"""Unified diff helpers: which new-side lines a review comment may be attached to."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


@dataclass
class DiffLines:
    added: set[int] = field(default_factory=set)  # new-side lines added or changed by the PR
    commentable: set[int] = field(default_factory=set)  # new-side lines inside a hunk (added + context)


def parse_patch(patch: str) -> DiffLines:
    """Parse one file's patch (as returned by GitHub's PR files API) into new-side line numbers."""
    out = DiffLines()
    new_line = None
    for raw in patch.splitlines():
        m = HUNK.match(raw)
        if m:
            new_line = int(m.group(1))
            continue
        if new_line is None or raw.startswith("\\"):  # "\ No newline at end of file"
            continue
        if raw.startswith("+"):
            out.added.add(new_line)
            out.commentable.add(new_line)
            new_line += 1
        elif raw.startswith("-"):
            continue
        else:
            out.commentable.add(new_line)
            new_line += 1
    return out


def annotate_patch(patch: str) -> str:
    """Prefix each new-side line with its line number so the LLM can cite exact lines.

    Removed lines are shown with a blank number, since comments cannot be attached to them.
    """
    lines = []
    new_line = None
    for raw in patch.splitlines():
        m = HUNK.match(raw)
        if m:
            new_line = int(m.group(1))
            lines.append(raw)
            continue
        if new_line is None:
            continue
        if raw.startswith("-"):
            lines.append(f"     |{raw}")
        elif raw.startswith("\\"):
            continue
        else:
            lines.append(f"{new_line:>5}|{raw}")
            new_line += 1
    return "\n".join(lines)
