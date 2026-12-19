import httpx
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.outputs import ChatResult
from langchain_core.runnables import RunnableLambda

from reviewer.github import GitHubClient
from reviewer.graph import build_review_graph, summarize
from reviewer.llm import build_prompt
from reviewer.merge import merge_findings
from reviewer.models import Finding, LLMComment, LLMReview

PATH = "src/main/java/demo/Calc.java"


def pmd(line, rule="EmptyCatchBlock"):
    return Finding(PATH, line, "medium", rule, "pmd says", "pmd", rule)


def llm(line, sev="high", cat="logic"):
    return Finding(PATH, line, sev, "t", "b", "llm", cat)


def test_llm_comments_near_pmd_lines_are_skipped(calc_pr):
    merged = merge_findings(calc_pr, [pmd(17)], [llm(13), llm(18, "medium", "error_handling")])
    assert [(f.source, f.line) for f in merged.inline] == [("llm", 13), ("pmd", 17)]
    assert [f.line for f in merged.skipped_duplicates] == [18]


def test_lines_outside_the_diff_go_to_summary(calc_pr):
    merged = merge_findings(calc_pr, [], [llm(40)])  # line 40 is not in any hunk
    assert merged.inline == [] and [f.line for f in merged.outside_diff] == [40]


def test_sorted_by_severity_and_capped(calc_pr):
    merged = merge_findings(calc_pr, [pmd(23, "CompareObjectsWithEquals")],
                            [llm(13, "low", "naming"), llm(11, "high")], max_comments=2)
    assert [f.severity for f in merged.inline] == ["high", "medium"]
    assert merged.dropped_over_limit == 1


def test_prompt_lists_pmd_findings_and_numbered_diff(calc_pr):
    prompt = build_prompt(calc_pr, [pmd(17)])
    assert "   12|+        for (int i = 0; i <= xs.size(); i++) {" in prompt
    assert f"- {PATH}:17 EmptyCatchBlock" in prompt
    assert "README.md" not in prompt


class FakeLLM(BaseChatModel):
    review: LLMReview

    @property
    def _llm_type(self):
        return "fake"

    def _generate(self, *a, **k) -> ChatResult:  # pragma: no cover - not used
        raise NotImplementedError

    def with_structured_output(self, schema, **kwargs):
        return RunnableLambda(lambda _: self.review)


def test_full_graph_dry_run(calc_pr):
    review = LLMReview(summary="Off-by-one in average().", comments=[
        LLMComment(path=PATH, line=12, severity="high", category="edge_case", title="Off-by-one loop",
                   body="`i <= xs.size()` reads past the end; use `<`."),
        LLMComment(path=PATH, line=17, severity="medium", category="error_handling", title="Swallowed exception",
                   body="dup of PMD"),
    ])
    posted = {}

    def publish(pr, body, comments):
        posted.update(body=body, comments=comments)

    graph = build_review_graph(lambda: calc_pr, FakeLLM(review=review), publish,
                               pmd_runner=lambda pr: [pmd(17), pmd(23, "CompareObjectsWithEquals")])
    state = graph.invoke({})
    stats = summarize(state)
    assert stats["inline_comments"] == 3 and stats["skipped_as_duplicate"] == 1
    assert posted["comments"][0]["line"] == 12 and posted["comments"][0]["side"] == "RIGHT"
    assert "HIGH: Off-by-one loop" in posted["comments"][0]["body"]
    assert "1 AI comment(s) skipped because PMD already flagged" in posted["body"]


def test_graph_stops_when_no_java(calc_pr):
    calc_pr.files = calc_pr.files[1:]
    state = build_review_graph(lambda: calc_pr, None, lambda *a: None).invoke({})
    assert "merged" not in state


def test_github_client_reads_pr_and_posts_one_review():
    calls = []

    def handler(req: httpx.Request):
        calls.append((req.method, req.url.path))
        if req.url.path == "/repos/o/r/pulls/5":
            return httpx.Response(200, json={"title": "t", "body": None, "head": {"sha": "s1", "repo": {"full_name": "o/r"}}})
        if req.url.path == "/repos/o/r/pulls/5/files":
            return httpx.Response(200, json=[{"filename": "A.java", "status": "added", "patch": "@@ -0,0 +1 @@\n+class A {}"}])
        if req.url.path == "/repos/o/r/contents/A.java":
            return httpx.Response(200, json={"encoding": "base64", "content": "Y2xhc3MgQSB7fQ=="})
        if req.method == "POST":
            import json as j
            body = j.loads(req.content)
            assert body["event"] == "COMMENT" and body["commit_id"] == "s1" and len(body["comments"]) == 1
            return httpx.Response(200, json={"id": 1})
        return httpx.Response(404)

    gh = GitHubClient(token="t", api_url="https://api.test", transport=httpx.MockTransport(handler))
    pr = gh.get_pull_request("o/r", 5)
    assert pr.java_files[0].content == "class A {}"
    gh.create_review("o/r", 5, "s1", "body", [{"path": "A.java", "line": 1, "side": "RIGHT", "body": "x"}])
    assert ("POST", "/repos/o/r/pulls/5/reviews") in calls
