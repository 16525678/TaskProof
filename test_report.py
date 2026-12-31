"""Offline report tests with synthetic snapshots, independent of the task runner."""

import unittest
from copy import deepcopy
from html import escape

from proof_report import render


def result(*rows, stdout="", stderr=""):
    cases = [
        dict(input=x, expected=y, actual=z, ok=y == z) for x, y, z in rows
    ]
    passed = sum(c["ok"] for c in cases)
    failed = len(cases) - passed
    return dict(cases=cases, passed=passed, failed=failed, exit_code=int(bool(failed)),
                stdout=stdout, stderr=stderr)


def snapshot(**updates):
    state = dict(id="report", spec="满 100 元免邮", status="running", mode="rules",
                 approved=False, diff="", events=[], before=None, after=None)
    state.update(updates)
    return state


def public_ok():
    return result((0, 800, 800), (9999, 800, 800), (10000, 0, 0),
                  (10001, 0, 0), (50000, 0, 0), stdout="public output")


class ReportTests(unittest.TestCase):
    def test_unchanged_reports_original_without_fictitious_candidate(self):
        state = snapshot(
            case="clean", status="unchanged", before=public_ok(), candidate=None,
            holdout=result((60000, 0, 0), stdout="holdout output"),
            events=[dict(seq=1, action="holdout", detail="独立验证完毕"),
                    dict(seq=2, action="no_change", detail="保留当前实现")],
        )
        original = deepcopy(state)
        html = render(state)
        self.assertEqual(state, original)
        for text in ("无需修改", "验证通过", "无需审批", "5 / 5 通过", "1 / 1 通过",
                     "公开测试 · 原件", "保留测试 · 原件", "public output", "holdout output",
                     "60000", "2 条记录", "独立验证完毕", "保留当前实现"):
            self.assertIn(text, html)
        for text in ("修改后", "未批准", "补丁差异", "暂无结果"):
            self.assertNotIn(text, html)

    def test_public_success_does_not_mask_holdout_failure(self):
        for candidate, target in ((None, "原件"), ("cap", "候选副本")):
            with self.subTest(target=target):
                state = snapshot(
                    case="bug" if candidate else "cap", status="failed", candidate=candidate,
                    before=result((10000, 0, 800)) if candidate else public_ok(),
                    approved=bool(candidate), after=public_ok() if candidate else None,
                    diff="+ if 10000 <= amount <= 50000:" if candidate else "",
                    holdout=result((60001, 0, 800), stderr="fail on 60001"),
                )
                html = render(state)
                self.assertIn("任务失败", html)
                self.assertIn("5 / 5 通过", html)
                self.assertIn("0 / 1 通过", html)
                self.assertIn(f"{target}通过了全部公开测试，但未通过保留测试", html)
                self.assertIn(f"保留测试 · {target} · stderr", html)
                self.assertIn("fail on 60001", html)
                self.assertIn("退出码 1", html)
                self.assertNotIn("验证通过", html)

    def test_local_decision_audit_and_missing_token_counts(self):
        digest = "abcd" * 16
        state = snapshot(
            case="bug", mode="local", candidate="cap", status="awaiting_approval",
            before=result((10000, 0, 800)), holdout=None, diff="+ if x <= 50000:",
            model_info=dict(name="demo.gguf", sha256=digest, engine="local-engine"),
            trace=[dict(tool="run_tests", allowed=["run_tests", "inspect_source"],
                        elapsed_ms=0, prompt_tokens=None, completion_tokens=None),
                   dict(tool="propose_cap_fix", allowed=["propose_cap_fix", "finish"],
                        elapsed_ms=314, prompt_tokens=123, completion_tokens=0)],
            events=[dict(seq=1, action="propose_cap_fix", detail="待确认")],
        )
        html = render(state)
        for text in ("GGUF", "demo.gguf", digest, "local-engine", "2 次决策", "0 ms",
                     "run_tests · inspect_source", "propose_cap_fix · finish", "314 ms",
                     "token：— / —", "token：123 / 0", "待审批", "提出带上限的候选补丁",
                     "候选 <code>cap</code>", "暂无保留测试结果", "保留用例不提供给模型",
                     "不能证明通用修复能力", "x &lt;= 50000"):
            self.assertIn(text, html)
        self.assertNotIn("白名单仅允许", html)

    def test_legacy_snapshot_and_reordered_public_cases(self):
        html = render(snapshot(
            status="passed", mode="model", approved=True, diff="- >\n+ >=",
            before=result((10000, 0, 800), (9999, 800, 800)),
            after=result((9999, 800, 800), (10000, 0, 0)),
        ))
        self.assertIn("已批准", html)
        self.assertIn("模型模式", html)
        self.assertIn("临界值", html)
        self.assertIn("2 / 2 通过", html)
        row = html.split("临界值", 1)[1].split("</tr>", 1)[0]
        self.assertIn('800 <small class="bad">失败', row)
        self.assertIn('0 <small class="good">通过', row)

    def test_all_untrusted_text_is_escaped_in_offline_document(self):
        tag = '</style><script>alert("x")</script>&'
        html = render(snapshot(
            id=tag, spec=tag, case=tag, diff="+" + tag, candidate=tag,
            model_info=dict(name=tag, engine=tag, sha256=tag),
            trace=[dict(tool=tag, allowed=[tag], private_field="do not export")],
            events=[dict(seq=1, action=tag, detail=tag)],
            holdout=result((42, 800, 800), stdout=tag, stderr=tag),
        ))
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertIn("default-src 'none'", html)
        self.assertNotIn("<script", html)
        self.assertNotIn("do not export", html)
        self.assertIn(escape(tag), html)


if __name__ == "__main__":
    unittest.main()
