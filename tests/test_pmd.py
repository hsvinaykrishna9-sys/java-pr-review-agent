import json
import shutil
from pathlib import Path

import pytest

from reviewer.pmd import parse_pmd_report, run_pmd_on_pr, severity_for
from tests.conftest import FIX


def test_severity_mapping():
    assert severity_for(1, "Error Prone") == "high"
    assert severity_for(1, "Design") == "medium"
    assert severity_for(3, "Error Prone") == "medium"
    assert severity_for(3, "Code Style") == "low"
    assert severity_for(5, "Error Prone") == "low"


def test_parse_report_keeps_only_changed_lines(calc_pr, tmp_path):
    report = json.loads((FIX / "pmd_report.json").read_text().replace("ROOT/", f"{tmp_path}/"))
    findings = parse_pmd_report(report, tmp_path, calc_pr)
    assert {(f.line, f.rule) for f in findings} == {
        (17, "EmptyCatchBlock"), (23, "CompareObjectsWithEquals"), (23, "UseEqualsToCompareStrings")}
    assert all(f.source == "pmd" and f.path == "src/main/java/demo/Calc.java" for f in findings)


def test_unchanged_lines_are_ignored(calc_pr, tmp_path):
    report = {"files": [{"filename": str(tmp_path / "src/main/java/demo/Calc.java"), "violations": [
        {"beginline": 5, "endline": 5, "rule": "X", "ruleset": "Error Prone", "priority": 1, "description": "old"}]}]}
    assert parse_pmd_report(report, tmp_path, calc_pr) == []


@pytest.mark.skipif(not (shutil.which("pmd") or __import__("os").getenv("PMD_BIN")), reason="PMD not installed")
def test_real_pmd_run(calc_pr):
    rules = {f.rule for f in run_pmd_on_pr(calc_pr)}
    assert {"EmptyCatchBlock", "CompareObjectsWithEquals"} <= rules
