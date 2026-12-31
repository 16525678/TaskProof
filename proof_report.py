"""Render a TaskProof state snapshot as a self-contained Chinese HTML report."""

from collections import Counter
from html import escape


_STATUS = {
    "running": ("执行中", "wait"),
    "awaiting_approval": ("等待审批", "wait"),
    "passed": ("验证通过", "good"),
    "unchanged": ("无需修改 · 验证通过", "good"),
    "failed": ("任务失败", "bad"),
    "rejected": ("已拒绝", "bad"),
}
_MODES = {
    "rules": "规则模式 · 不调用模型",
    "model": "模型模式 · API",
    "local": "本地模型 · GGUF",
}
_CASES = {"bug": "满额边界", "clean": "对照原件", "cap": "免邮上限"}
_ACTIONS = {
    "create": "创建任务", "inspect_source": "检查源码", "run_tests": "公开测试",
    "propose_boundary_fix": "提出边界修复", "approve": "批准补丁", "reject": "拒绝补丁",
    "propose_cap_fix": "提出带上限的候选补丁", "holdout": "保留测试",
    "no_change": "保留原件", "verify": "复验结果", "finish": "完成任务", "fail": "任务失败",
}


def _text(value):
    return escape(str(value)) if value is not None else "—"


def _failed(result):
    return bool(result["failed"] or result["exit_code"] != 0)


def _summary(title, result):
    if result is None:
        body = '<b>暂无结果</b><span>退出码 —</span>'
    else:
        passed, failed = result["passed"], result["failed"]
        tone = "bad" if _failed(result) else "good"
        body = (
            f'<b class="{tone}">{_text(passed)} / {_text(passed + failed)} 通过</b>'
            f'<span>退出码 {_text(result["exit_code"])}</span>'
        )
    return f'<div class="summary"><span>{title}</span>{body}</div>'


def _index(result):
    # Compare like cases even if execution order changes or a test is repeated.
    counts, indexed = Counter(), {}
    for case in result["cases"] if result else ():
        key = case["input"], case["expected"]
        counts[key] += 1
        indexed[(*key, counts[key])] = case
    return indexed


def _actual(case):
    if case is None:
        return '<td aria-label="无结果">—</td>'
    tone, verdict = ("good", "通过") if case["ok"] else ("bad", "失败")
    return f'<td>{_text(case["actual"])} <small class="{tone}">{verdict}</small></td>'


def _table(title, before, after=None, *, compare=False):
    columns = "<th>修改前</th><th>修改后</th>" if compare else "<th>实际运费</th>"
    old, new = _index(before), _index(after)
    rows = []
    for key in old | new:
        amount, expected, _ = key
        boundary = amount == 10000
        tag = '<small>临界值</small>' if boundary else ""
        current = new.get(key) if after is not None else old.get(key)
        style = ' class="boundary"' if boundary else ""
        if current and not current["ok"]:
            style = ' class="mismatch"'
        actual = _actual(old.get(key))
        if compare:
            actual += _actual(new.get(key))
        rows.append(
            f'<tr{style}><th scope="row">{_text(amount)} {tag}</th><td>{_text(expected)}</td>'
            f'{actual}</tr>'
        )
    if not rows:
        return ""
    return (
        f'<table aria-label="{title}"><thead><tr><th>订单金额</th><th>预期运费</th>'
        f'{columns}</tr></thead><tbody>{"".join(rows)}</tbody></table>'
    )


def _patch(diff):
    if not diff:
        return '<p class="empty">暂无补丁差异</p>'
    lines = []
    for line in diff.splitlines():
        if line.startswith(("--- ", "+++ ", "@@")):
            tone = "meta"
        elif line.startswith("+"):
            tone = "added"
        elif line.startswith("-"):
            tone = "removed"
        else:
            tone = "context"
        lines.append(f'<span class="{tone}">{_text(line)}</span>')
    return '<pre class="patch"><code>' + "\n".join(lines) + "</code></pre>"


def _event(event):
    action = event["action"]
    return (
        f'<li><span class="step">{_text(event["seq"])}</span>'
        f'<div><b>{_text(_ACTIONS.get(action, action))}</b>'
        f'<p>{_text(event["detail"])}</p></div></li>'
    )


def _streams(title, result):
    if not result:
        return ""
    parts = [
        f'<h3>{title} · {name}</h3><pre>{_text(result[name])}</pre>'
        for name in ("stdout", "stderr") if result.get(name)
    ]
    return "<div>" + "".join(parts) + "</div>" if parts else ""


def _decision(index, step):
    allowed = " · ".join(_text(item) for item in step.get("allowed", [])) or "—"
    return (
        f'<li><span class="step">{index}</span><div>'
        f'<b><code>{_text(step.get("tool"))}</code></b>'
        f'<p>{_text(step.get("elapsed_ms"))} ms　·　输入 / 输出 token：'
        f'{_text(step.get("prompt_tokens"))} / {_text(step.get("completion_tokens"))}</p>'
        f'<p class="options">当时可选：<code>{allowed}</code></p></div></li>'
    )


def _decisions(state):
    info = state.get("model_info") or {}
    trace = state.get("trace") or []
    if not info and not trace and state["mode"] != "local":
        return ""
    model = ""
    if info:
        model = (
            f'<div class="model"><b>{_text(info.get("name"))}</b>'
            f'<p>引擎：{_text(info.get("engine"))} · {_text(info.get("profile"))}</p>'
            f'<p>SHA-256：<code>{_text(info.get("sha256"))}</code></p></div>'
        )
    rows = "".join(_decision(i, step) for i, step in enumerate(trace, 1))
    decisions = f"<ol>{rows}</ol>" if rows else '<p class="empty">暂无工具选择记录</p>'
    return (
        f'<section><div class="bar"><h2>受限工具选择</h2><span>{len(trace)} 次决策</span></div>'
        f'{model}{decisions}</section>'
    )


def _holdout(result, public, target):
    if result is None:
        body = '<p class="empty">暂无保留测试结果。仅凭公开测试不能判定任务成功。</p>'
    else:
        note = ""
        if _failed(result) and public and not _failed(public):
            note = f'<p class="alert bad">{target}通过了全部公开测试，但未通过保留测试。</p>'
        body = note + _summary(target, result) + _table("保留测试运费明细", result)
    return (
        '<section><div class="bar"><h2>保留测试</h2><span>由宿主独立运行 · 单位：分</span></div>'
        f'{body}</section>'
    )


def _proposal(state):
    status = state["status"]
    if status == "unchanged":
        return '<section><h2>无需审批</h2><p class="empty">仅验证原件，未生成或执行补丁。</p></section>'
    if not state["diff"] and not state.get("candidate"):
        return ""
    approval = {"awaiting_approval": "待审批", "rejected": "已拒绝"}.get(
        status, "已批准" if state["approved"] else "未批准"
    )
    if state.get("approval_type") == "benchmark":
        approval="评测放行 · 仅内置副本"
    candidate = f'候选 <code>{_text(state["candidate"])}</code>　·　' if state.get("candidate") else ""
    return (
        f'<section><div class="bar"><h2>补丁差异</h2><span>{candidate}{approval}</span></div>'
        f'{_patch(state["diff"])}</section>'
    )


_CSS = """
*{box-sizing:border-box}
:root{--ink:#172c36;--muted:#536975;--line:#dae4e6;--teal:#076c60;--pale:#e5f6f0}
body{margin:0;color:var(--ink);background:#f3f6f7;overflow-wrap:anywhere;
 font:15px/1.55 system-ui,"PingFang SC","Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1160px;margin:auto;padding:26px 32px 42px}
header,.bar,.pair,.summary,li,.hero{display:flex;align-items:center;gap:12px}
header,.bar,.hero{justify-content:space-between;flex-wrap:wrap}
header{padding-bottom:16px;border-bottom:1px solid var(--line);color:var(--muted);font-size:13px}
header strong{font-size:19px;color:var(--ink);letter-spacing:-.5px;margin-right:12px}
header strong:before{content:"✓";display:inline-block;color:white;background:var(--teal);border-radius:7px;
 width:26px;text-align:center;line-height:26px;margin-right:8px;font-size:16px}
.hero{margin:22px 0;gap:6px 14px}
h1,h2,h3,p,pre,ol{margin:0}
h1{font-size:clamp(22px,3vw,30px);line-height:1.35;letter-spacing:-.5px}
h2{font-size:17px}
.hero p{width:100%;white-space:pre-wrap;color:var(--muted)}
.mode,.bar span,.summary span,h3,.model p{font-size:13px;color:var(--muted)}
.grid{display:grid;grid-template-columns:minmax(0,1.65fr) minmax(0,1fr);gap:18px;align-items:start}
section,details{background:white;border:1px solid var(--line);border-radius:15px;padding:20px 22px}
section+section,details{margin-top:18px}
.bar{margin-bottom:15px;gap:6px}
.pair{gap:8px;flex-wrap:wrap}
.pair strong,small,.step{font-size:12px;font-weight:650;
 border-radius:6px;white-space:nowrap;padding:2px 6px}
small,.step{color:var(--teal);background:var(--pale)}
.pair strong{font-size:14px;padding:4px 10px}
.good{color:#006452;background:#ddf4e9}
.bad{color:#a92a22;background:#ffebe7}
.wait{color:#894f06;background:#fff1d1}
.scores,.logs{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,230px),1fr));gap:10px}
.summary{background:#f4f7f8;border-radius:9px;gap:6px 10px;flex-wrap:wrap;padding:11px 13px}
.summary b{font-size:17px;background:transparent}
.summary span:last-child{margin-left:auto}
.alert,.model{border-radius:9px;margin-bottom:12px;padding:10px 13px;font-size:14px}
.alert{font-weight:650}
.model{background:#edf8f6}
.model p{margin-top:4px}
.scope{margin-bottom:18px;padding:11px 15px;border-left:3px solid var(--teal);
 color:#334f56;background:#e6f3f1;font-size:14px}
table{margin-top:10px;width:100%;text-align:left;border-collapse:collapse}
th,td{padding:10px 9px;border-bottom:1px solid var(--line);font-weight:550}
thead th{font-size:13px;color:var(--muted);font-weight:500}
tbody tr:last-child>*{border-bottom:none}
.boundary{background:#edf8f6}
.mismatch{background:#fff5f1}
th small{background:none;padding:0}
pre,code,.step{font-family:"SFMono-Regular",Consolas,monospace}
pre{font-size:13px;line-height:1.6;white-space:pre-wrap;overflow-wrap:anywhere;tab-size:4}
.patch{background:#162d36;color:#eef7f5;padding:14px 16px;border-radius:9px}
.meta{color:#a7c3ce}
.added{color:#8bf1ca;background:#1b463f}
.removed{color:#ffb3a8;background:#46343a}
ol{list-style:none;padding:0}
li{position:relative;align-items:start;padding-bottom:17px}
li:not(:last-child):before{content:"";position:absolute;left:13px;top:24px;bottom:0;border-left:1px solid #c9dcd9}
li:last-child{padding-bottom:0}
.step{min-width:27px;text-align:center;line-height:20px}
li p,.empty{color:var(--muted);font-size:14px;white-space:pre-wrap;margin-top:3px}
li div{min-width:0}
li .options{font-size:12px}
summary{cursor:pointer;font-size:14px;font-weight:600}
h3{margin:14px 0 4px}
@media(max-width:860px){
 main{padding:18px 14px}.grid,.logs{grid-template-columns:minmax(0,1fr)}
 section,details{padding:16px}
}
@media(max-width:510px){
 th,td{padding:8px 3px;font-size:14px}small{display:block;width:fit-content}
 .summary{padding:9px;gap:6px}
}
@page{size:A4;margin:13mm}
@media print{
 body{font-size:10pt;background:white}main{padding:0}
 .grid{display:block}.hero{margin:12px 0}aside,details,section+section{margin-top:10px}
 section,details{padding:12px 15px;border-radius:6px}li{padding-bottom:8px}
 h1{font-size:18pt}h2{font-size:12pt}.bar{break-after:avoid;margin-bottom:8px}
 pre,li p{font-size:9pt}.patch{background:#fff;color:#172c36;padding:0}
 .added,.good{color:#005d46;background:none}.removed,.bad{color:#a92a22;background:none}
 .meta{color:#435c67}section,li,tr,h3+pre{break-inside:avoid}
 details::details-content{display:block;content-visibility:visible}
}
"""


def render(state: dict) -> str:
    """Return HTML only. The caller controls when and where to write the snapshot."""
    before, after = state["before"], state["after"]
    holdout = state.get("holdout")
    status = state["status"]
    label, tone = _STATUS.get(status, ("未知状态", "wait"))
    mode = _MODES.get(state["mode"], "未知模式")
    case = state.get("case")
    scenario = f'样例：{_text(_CASES.get(case, case))} <code>{_text(case)}</code>　·　' if case else ""
    revision = f'　·　修订 {_text(state["rev"])}' if "rev" in state else ""
    # The host may finish on the original without ever proposing a patch.
    compare = bool(after is not None or state["diff"] or state.get("candidate"))
    original = "修改前" if compare else "原件"
    scores = _summary(original, before) + (_summary("修改后", after) if compare else "")
    target = "候选副本" if after is not None else "原件"
    public = after if after is not None else before
    has_holdout = "holdout" in state or case or status == "unchanged" or state["mode"] == "local"
    held = _holdout(holdout, public, target) if has_holdout else ""
    events = "".join(_event(e) for e in state["events"])
    timeline = f"<ol>{events}</ol>" if events else '<p class="empty">暂无执行记录</p>'
    streams = (_streams(f"公开测试 · {original}", before) + _streams("公开测试 · 修改后", after)
               + _streams(f"保留测试 · {target}", holdout))
    logs = (
        f'<details><summary>原始测试输出</summary><div class="logs">{streams}</div></details>'
        if streams else ""
    )
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>TaskProof · 任务验证报告 · {_text(state["id"])}</title>
<style>{_CSS}</style>
</head>
<body><main>
<header><div><strong>TaskProof</strong>任务验证报告</div><div>任务编号　<code>{_text(state["id"])}</code>{revision}</div></header>
<div class="hero">
<div class="pair"><h1>订单满 100 元免邮</h1><strong class="{tone}">{label}</strong></div>
<b class="mode">{scenario}{mode}</b>
<p>{_text(state["spec"])}</p>
</div>
<p class="scope">模型只能从当步允许的工具中选择，不能审批补丁或判定任务成功。保留用例不提供给模型。
本报告只验证这组运费样例，不能证明通用修复能力。</p>
<div class="grid"><div>
<section>
<div class="bar"><h2>公开测试</h2><span>金额与运费单位：分</span></div>
<div class="scores">{scores}</div>
{_table("公开测试运费明细", before, after, compare=compare)}
</section>
{held}
{_proposal(state)}
</div>
<aside>
{_decisions(state)}
<section><div class="bar"><h2>执行时间线</h2><span>{len(state["events"])} 条记录</span></div>
{timeline}</section></aside>
</div>
{logs}
</main></body></html>"""
