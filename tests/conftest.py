import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures"
sys.path.insert(0, str(ROOT))

from reviewer.models import ChangedFile, PullRequest  # noqa: E402


@pytest.fixture
def calc_pr() -> PullRequest:
    path = "src/main/java/demo/Calc.java"
    return PullRequest(
        repo="me/demo", number=7, title="Add average and same", body="", head_sha="abc123",
        files=[
            ChangedFile(path=path, status="modified", patch=(FIX / "calc.patch").read_text(),
                        content=(FIX / "Calc.java").read_text()),
            ChangedFile(path="README.md", status="modified", patch="@@ -1 +1 @@\n-a\n+b\n"),
        ],
    )
