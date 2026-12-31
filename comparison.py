"""Static offline comparison. All rows link to the supporting transcript."""

import json
import re
from html import escape
from pathlib import Path

ARMS = {
    "rules": "规则基线",
    "compact": "本地 · 字母顺序",
    "reverse": "本地 · 末轮倒序",
    "names": "本地 · 工具名",
    "model": "API · 工具调用",
}
CASES = {"clean": "正确原件", "bug": "满额边界", "cap": "多余上限"}
TOOLS = {
    "propose_boundary_fix": "改为满额免邮",
    "propose_cap_fix": "提议加上限",
    "finish": "不修改",
}
STATUS = {
    "passed": "修复通过",
    "unchanged": "原件通过",
    "failed": "未通过",
    "rejected": "拒绝",
}
CSS = """
*{box-sizing:border-box}body{margin:0;background:#f1f5f6;color:#172f3c;font:15px/1.6 system-ui,"Microsoft YaHei",sans-serif}
main{max-width:1140px;margin:auto;padding:24px}h1{margin:20px 0 6px;line-height:1.35;font-size:28px}
header{padding-bottom:12px;border-bottom:1px solid #bcced4;display:flex;justify-content:space-between}
header strong{color:#005f58;letter-spacing:.7px}header span,small,.muted{color:#526a77}
.cards{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(min(100%,215px),1fr));margin:20px 0}
section,article{border-radius:14px;background:white;border:1px solid #dce6eb;padding:16px}
article strong{display:block;font-size:26px;color:#00665b}article b{font-size:15px}
p{margin:6px 0}section{overflow:auto}h2{font-size:17px;margin:0 0 10px}
table{border-collapse:collapse;width:100%;text-align:left;font-variant-numeric:tabular-nums;white-space:nowrap}
th,td{padding:8px;border-bottom:1px solid #dae5eb;font-size:14px}thead th{font-size:13px;color:#48616e}
.group th,.group td{border-top:2px solid #b3c8d1}tbody tr:hover{background:#f3faf9}
a{color:#006760;text-decoration:underline;text-underline-offset:3px}
em{font-style:normal;display:inline-block;border-radius:5px;background:#e1f7ed;color:#006451;padding:2px 8px;font-size:13px;font-weight:600}
.fail{color:#982d25;background:#ffede8}.callout{background:#e3f2f1;border-left:4px solid #027c77;padding:12px 16px;margin:16px 0}
footer{font-size:13px;padding:10px 1px;overflow-wrap:anywhere}code{font-family:Consolas,monospace}
@media(max-width:650px){main{padding:12px}.cards{grid-template-columns:repeat(2,1fr)}article{padding:10px}h1{font-size:22px}}
@media print{main{padding:0}section{overflow:visible}body,td,th{font-size:9pt}td,th{padding:3px}article,section{padding:6px}.cards{grid-template-columns:repeat(4,1fr)}}
"""


def show(v):
    return "—" if v is None else escape(str(v))


def score(v):
    return "—" if v is None else f"{v}/5"


def build(folder):
    data = json.loads((folder / "results.json").read_text(encoding="utf8"))
    if not data["complete"]:
        raise ValueError("Incomplete experiment")
    rows = data["rows"]
    cards = []
    table = []
    for arm in data["arms"]:
        items = [r for r in rows if r["arm"] == arm]
        good = sum(r["verified"] for r in items)
        blocks = sum(r["blocked"] for r in items)
        cards.append(
            f"<article><b>{ARMS[arm]}</b><strong>{good} / {len(items)}</strong><small>任务验收通过　·　保留集拦截 {blocks}</small></article>"
        )
        for i, r in enumerate(items):
            action = r["tools"][-1] if r["tools"] else ""
            link = r["report"]
            if (
                not re.fullmatch("run-[a-z0-9-]+/rev-[0-9]+/report.html", link)
                or not (folder / link).is_file()
            ):
                raise ValueError("Invalid report link")
            cls = "" if r["verified"] else "fail"
            reason = "保留集拦截" if r["blocked"] else STATUS[r["status"]]
            raw = r["raw"][-1] if r["raw"] else None
            choice = (raw + " · ") if raw and len(raw) == 1 else ""
            group = "group" if i == 0 else ""
            table.append(f"""<tr class="{group}"><th>{ARMS[arm] if i == 0 else ""}</th>
            <td>{CASES[r["case"]]}</td><td>{show(choice + TOOLS.get(action, action))}</td>
            <td>{score(r["before"])}</td><td>{score(r["after"])}</td><td>{score(r["holdout"])}</td>
            <td><em class="{cls}">{reason}</em></td><td>{show(r["tokens_in"])} / {show(r["tokens_out"])}</td>
            <td><a href="{link}">证据</a></td></tr>""")
    note = ""
    if {"compact", "reverse"} <= set(data["arms"]):

        def bycase(arm):
            return {r["case"]: r for r in rows if r["arm"] == arm}

        x = bycase("compact")
        y = bycase("reverse")
        comparable = [
            k
            for k in x
            if x[k]["tools"][:2] == y[k]["tools"][:2]
            and len(x[k]["tools"]) == len(y[k]["tools"]) == 3
        ]
        flips = sum(x[c]["tools"][-1] != y[c]["tools"][-1] for c in comparable)
        note = f'<div class="callout"><b>选项顺序对照</b>　仅将最后一轮菜单倒序，其他提示和采样参数不变。在 {len(comparable)} 组可比任务中，{flips} 组最终动作发生变化。请看动作含义，不要只看字母。</div>'
    models = sorted({r["model"].get("name", "") for r in rows if r.get("model")})
    page = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
    <title>TaskProof · 评测对照</title><style>{CSS}</style></head><body><main>
    <header><strong>TaskProof　v0.2</strong><span>运费边界 · 对照实验</span></header>
    <h1>公开测试全过，就能交付吗？</h1>
    <p class="muted">同一条满 100 元免邮规则，三份实现。每份有 5 个公开用例和 5 个不进入模型输入的保留用例。</p>
    <div class="cards">{"".join(cards)}</div>{note}
    <section><h2>逐项结果</h2>
    <table><thead><tr><th>决策方式</th><th>原件</th><th>最后动作</th><th>原始</th><th>修改后</th><th>保留</th><th>验收</th><th>输入 / 输出 token</th><th>详情</th></tr></thead>
    <tbody>{"".join(table)}</tbody></table></section>
    <footer class="muted"><p>模型：{show("，".join(models) or "未使用")}。任务通过要求修复或正确保留原件，且公开和保留测试均通过。重复提议原代码不记成功。“—”代表未执行或无数据。</p>
    <p>仅在独立评测库中自动放行内置候选，不写入用户工程。不提供任意代码生成权限。三种实现共用同一规格，结果不能代表通用修复能力。<a href="results.json">查看 JSON</a></p></footer>
    </main></body></html>"""
    (folder / "index.html").write_text(page, encoding="utf8")


if __name__ == "__main__":
    import sys

    build(Path(sys.argv[1]))
