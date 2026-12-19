"""Run PMD on the changed Java files and keep only violations on lines the PR changed."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .diff import parse_patch
from .models import Finding, PullRequest, Severity

DEFAULT_RULESET = str(Path(__file__).resolve().parents[1] / "rulesets" / "java-review.xml")
# PMD ruleset (category) -> severity for priority-3 and 4 rules.
CATEGORY_SEVERITY: dict[str, Severity] = {
    "Error Prone": "medium",
    "Security": "medium",
    "Multithreading": "medium",
    "Performance": "medium",
    "Best Practices": "medium",
    "Design": "low",
    "Code Style": "low",
    "Documentation": "low",
}


class PmdNotFound(RuntimeError):
    pass


def pmd_command() -> str:
    cmd = os.getenv("PMD_BIN") or shutil.which("pmd")
    if not cmd:
        raise PmdNotFound("PMD not found. Install PMD 7 and put `pmd` on PATH, or set PMD_BIN.")
    return cmd


# Only rules that point at real defects may be "high"; a priority-1 design rule is not a bug.
DEFECT_CATEGORIES = {"Error Prone", "Security", "Multithreading"}


def severity_for(priority: int, ruleset: str) -> Severity:
    if priority <= 2:
        return "high" if ruleset in DEFECT_CATEGORIES else "medium"
    if priority >= 5:
        return "low"
    return CATEGORY_SEVERITY.get(ruleset, "low")


def run_pmd_json(source_dir: Path, ruleset: str = DEFAULT_RULESET, timeout: int = 600) -> dict:
    proc = subprocess.run(
        [pmd_command(), "check", "-d", str(source_dir), "-R", ruleset, "-f", "json",
         "--no-cache", "--no-progress", "--no-fail-on-violation"],
        capture_output=True, text=True, timeout=timeout,
    )
    if proc.returncode not in (0, 4):
        raise RuntimeError(f"PMD failed ({proc.returncode}): {proc.stderr[-800:]}")
    start = proc.stdout.find("{")
    return json.loads(proc.stdout[start:]) if start >= 0 else {"files": []}


def parse_pmd_report(report: dict, root: Path, pr: PullRequest) -> list[Finding]:
    """Turn PMD's JSON report into findings, keeping only those on lines added by the PR."""
    added = {f.path: parse_patch(f.patch).added for f in pr.java_files}
    findings: list[Finding] = []
    for file_entry in report.get("files", []):
        path = Path(file_entry["filename"]).resolve().relative_to(root.resolve()).as_posix()
        changed = added.get(path, set())
        for v in file_entry.get("violations", []):
            lines = set(range(v["beginline"], v.get("endline", v["beginline"]) + 1))
            if not lines & changed:
                continue  # pre-existing issue on a line this PR did not touch
            line = min(lines & changed)
            findings.append(Finding(
                path=path, line=line,
                severity=severity_for(int(v.get("priority", 3)), v.get("ruleset", "")),
                title=v["rule"],
                body=f"{v['description']} ([{v['rule']}]({v.get('externalInfoUrl', '')}))",
                source="pmd", rule=v["rule"],
            ))
    return findings


def run_pmd_on_pr(pr: PullRequest, ruleset: str = DEFAULT_RULESET) -> list[Finding]:
    if not pr.java_files:
        return []
    with tempfile.TemporaryDirectory(prefix="pr-review-") as tmp:
        root = Path(tmp)
        for f in pr.java_files:
            dest = root / f.path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(f.content or "", encoding="utf-8")
        return parse_pmd_report(run_pmd_json(root, ruleset), root, pr)
