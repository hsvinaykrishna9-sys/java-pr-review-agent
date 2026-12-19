# AI Code Review Agent for Java Pull Requests

An agent that reviews every GitHub pull request that touches Java code. It reads the changed files, runs **PMD** static analysis, asks an **LLM** to review logic, naming and edge cases, and posts **one review with inline comments grouped by severity**. Anything PMD already caught is not repeated by the LLM, to keep the noise down.

**Stack:** Python, LangGraph, GitHub REST API, PMD 7, Gemini (OpenAI also works), Docker, GitHub Actions.

## How it works

```mermaid
flowchart LR
    A[pull_request event] --> F(fetch_pr<br/>GitHub REST: files, patches, head contents)
    F -- no Java changes --> E((end))
    F --> P(run_pmd<br/>PMD on changed files,<br/>keep only changed lines)
    P --> L(llm_review<br/>numbered diff + PMD list<br/>structured output)
    L --> M(merge<br/>skip LLM dups of PMD,<br/>keep anchorable lines,<br/>sort and cap)
    M --> G(publish<br/>one review, inline comments)
```

1. **fetch_pr** reads the PR's changed files and patches, and the full head version of each changed `.java` file.
2. **run_pmd** writes those files to a temp directory and runs PMD with `rulesets/java-review.xml` (PMD's curated quickstart rules minus pure formatting). Violations on lines the PR did not change are dropped, so authors only hear about their own code. PMD priority and category map to **high / medium / low**.
3. **llm_review** sends the diff with new-side line numbers (`  42|+ code`) and the list of PMD findings, and asks for structured `LLMReview` output: path, line, severity, category (logic, edge_case, naming, error_handling, concurrency, performance, security, readability), title and body.
4. **merge** drops LLM comments within one line of a PMD finding, moves comments on lines GitHub can't anchor to into the summary, keeps the more severe of two comments on one line, sorts by severity and caps the number of inline comments.
5. **publish** posts a single `COMMENT` review (one notification for the author) with a summary grouped by severity and an inline comment per finding.

If PMD or the LLM fails, the other half still runs and the error is recorded.

Example inline comment:

> 🟠 **MEDIUM: CloseResource**
>
> Ensure that resources like this InputStream object are closed after use ([CloseResource](https://docs.pmd-code.org/latest/pmd_rules_java_errorprone.html#closeresource))
>
> <sub>PMD `CloseResource`</sub>

## Use it in a repository

Add a repository secret named `GEMINI_API_KEY` (Settings > Secrets and variables > Actions), then add `.github/workflows/java-review.yml`:

```yaml
name: Java PR review
on:
  pull_request:
    types: [opened, synchronize, reopened]
permissions:
  contents: read
  pull-requests: write
jobs:
  review:
    runs-on: ubuntu-latest
    steps:
      - uses: hsvinaykrishna9-sys/java-pr-review-agent@main
        with:
          gemini-api-key: ${{ secrets.GEMINI_API_KEY }}
```

Without the secret, the action still runs PMD and posts those findings. This repository reviews its own PRs the same way (`.github/workflows/pr-review.yml`).

## Run it locally (macOS / Linux)

```bash
brew install pmd            # macOS; or download PMD 7 from https://pmd.github.io
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest -q         # 13 tests

# Review any local change without posting anything
python -m reviewer --local path/to/java/repo --base main --head my-branch --no-llm

# Review a GitHub PR and print the result instead of posting (needs GITHUB_TOKEN for private repos)
export GEMINI_API_KEY=...   # from https://aistudio.google.com/apikey
python -m reviewer --repo owner/name --pr 123 --dry-run
```

Or with Docker: `docker build -t java-pr-review-agent . && docker run --rm -v "$PWD:/repo" java-pr-review-agent --local /repo --no-llm`

## Testing on real open-source PRs

`eval/run_public_prs.py` runs the agent in dry-run mode on real pull requests from open-source Java projects. It fetches each PR's merge ref with plain git (`refs/pull/<n>/merge`) and reviews `HEAD^1..HEAD`, which is the same diff GitHub shows. **Nothing is posted to those repositories.** `eval/public_prs.txt` lists the PRs: the 5 newest open PRs with Java changes in each of apache/commons-lang, apache/commons-io, apache/commons-text, google/gson and jhy/jsoup.

PMD stage, measured locally on 19 Dec 2026 (`eval/results/public_prs_pmd_only.md`):

| PRs reviewed | Repos | Java files changed | PMD findings on changed lines |
|---|---|---|---|
| 25 of 25 | 5 | 56 | 35 |

The full run with the LLM review needs a Gemini key. Run the **Evaluate on public PRs** workflow from the Actions tab once the `GEMINI_API_KEY` secret is set. It writes the per-PR table, including AI comments and how many were skipped as PMD duplicates, to the run summary.

## Project layout

```
reviewer/
  graph.py      LangGraph pipeline (fetch_pr -> run_pmd -> llm_review -> merge -> publish)
  github.py     GitHub REST client (PR files, file contents, create review)
  localgit.py   build a PR from a local git checkout (dry runs, evaluation)
  pmd.py        run PMD, filter to changed lines, severity mapping
  llm.py        prompt, structured LLM review
  merge.py      de-duplication, anchoring, ordering, rendering
  diff.py       unified diff parsing and line numbering
  cli.py        command line and GitHub Actions entry point
rulesets/java-review.xml   PMD rules
action.yml, Dockerfile, entrypoint.sh   Docker-based GitHub Action
eval/           real-PR dry-run script, PR list and results
tests/          pytest suite (fake LLM, mocked GitHub API, PMD fixtures)
```

## License

MIT
