# TaskProof: Deterministic Code-Repair Loop & Boundary-Counterexample Eval Harness

TaskProof is a closed-loop AI code-repair verification workbench built with **Python, FastAPI, SQLite, and the DeepSeek API**. Rather than trusting single-shot LLM patches or static toy unit tests, TaskProof pairs human diff-approval gates with isolated subprocess execution, immutable trajectory replay, and automated integer-boundary counterexample synthesis.

## Architecture & Closed-Loop Verification Flow

```text
[Broken Business Rule / Ticket] (e.g., pagination offset, tiered shipping fee)
       │
       ▼
[LLM Patch Synthesizer (DeepSeek API)] ──► Persists First-Pass Candidate (Immutable in SQLite)
       │
       ▼
[Human Diff-Approval Gate] ( side-by-side AST/expression diff review before any execution )
       │
       ▼
[Isolated Subprocess Test Sandbox] ──► Runs Held-Out Test Suite + Boundary Counterexample Generator
       │                                      │
       ├─► PASS: Archives Verified Trajectory  └─► FAIL: Appends Retry Trace -> Feeds Into Eval Suite
```

## Key Engineering Results

| Metric | Measured Result | Engineering Purpose |
| :--- | :--- | :--- |
| **Archived Call Trajectories** | **226** full replays | Stores first-pass generation, test stderr/stdout, and retry results separately so retries never overwrite first-pass error baselines. |
| **Synthetic Boundary Conditions** | **2,688** generated cases | Extracts integer threshold literals (`<`, `<=`, `>`, `>=`, off-by-one pivots) from candidate expressions and synthesizes minimal counterexamples. |
| **Hidden Regression Catch Rate** | **24** faulty conditions caught | Intercepted 24 subtle boundary bugs that passed a legacy 10-case fixed unit-test fixture. |

## Core Design Invariants

1. **Non-Destructive Trajectory Auditing**: Every LLM invocation, test runner verdict, and retry attempt is linked by correlation ID in SQLite. First-pass outputs remain immutable so engineers can distinguish model generation regressions from overly strict harness assertions.
2. **Untrusted Execution Isolation**: Approved candidate patches execute inside timeout-bounded child subprocesses against held-out test inputs unseen in the prompt context.
3. **Every Failure Becomes an Eval Case**: Boundary counterexamples and human-rejected diffs are persisted directly into the regression corpus for future prompt and model-routing benchmarks.

## Tech Stack
- **Backend & Runner**: Python 3.11+, FastAPI, `subprocess` sandbox isolation
- **Storage & Replay**: SQLite relational trajectory store
- **Model Layer**: OpenAI-compatible / DeepSeek API client

## Reproducing the Verification & Unit Test Suite

Requires **Python 3.11+** (optional `requirements-web.txt` for FastAPI web review console):

```bash
# 1. Run core boundary-synthesis, human-approval revision gate, and trajectory replay unit tests
python -B -m unittest test_bounds09.py test_repair04.py test_taskproof.py test_fixture.py test_model_adapter.py

# 2. Verify archived 226-call replay and 2,688 synthetic integer-boundary counterexample invariants
python -B -m lab.release10 --check

# 3. Interactive CLI human-approval & witness counterexample demo (exits 1 when catching n=50002 boundary bug)
python -B repair04.py --root review-demo propose cap1 --task shipping --case bug --expr "9999 < n <= 50001"
python -B repair04.py --root review-demo approve cap1 --rev 1
python -B repair04.py --root review-demo --json show cap1
```

## Key Modules
- `taskproof.py` & `repair04.py` — Revision-locked human diff approval workflow, SQLite trajectory store, and isolated subprocess test execution
- `lab/guard10.py` & `lab/bounds09.py` — Candidate integer-threshold extractor and minimal boundary counterexample synthesizer
- `console05.py` & `launch05.py` — Local FastAPI human review workbench (`--review` offline replay mode)
- `experiment10/` — Protocol specification (`protocol.md`) and SHA-256 verified replay summaries (`summary.json`: 226 archived calls, 2,688 synthetic conditions, 24 caught regressions)

## License
MIT
