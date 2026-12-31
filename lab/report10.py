"""Build the four-page, offline HTML report; use print10.cjs for the PDF."""
from __future__ import annotations
import argparse
from html import escape
import re

from .release10 import OUT, ROOT, CASES, verify
from .guard10 import TASKS
from .runtime import ensure, read

REPORT = ROOT / "reports" / "TaskProof-v1.0-DeepSeek技术报告.html"


def build():
    summary = verify()
    data = read(OUT / "trace.json")
    first = summary["first"]
    run = summary["run"]
    ensure((first["n"], first["previous"], first["accepted"], run["inputs"], run["approvals"],
            run["rows"], run["missed_rejected"], summary["stress"]["four_only_misses"],
            summary["retry"]["outcomes"]) ==
           (110, 105, 108, 146, 140, 145, 24, 24, {"passed":7, "unchanged":2, "failed":1}), "Report drift")

    def code(x):
        return "<code>"+escape(x)+"</code>"

    def row(*values, numeric=False):
        cells = [f"<td>{values[0]}</td>"]
        cells.extend(('<td class="num">' if numeric else '<td>') + str(x) + '</td>' for x in values[1:])
        return "<tr>"+"".join(cells)+"</tr>"

    pages = pixels = witnesses = grid = ""
    for key in CASES[:3]:
        v = data[key]
        old = TASKS[v["task"]]["sources"][v["case"]]
        ensure(v["before"] == (4 if v["patch"] else 5), "Unexpected page behavior")
        pages += row(code(key), code(old), "批准后修复" if v["patch"] else "原件保留",
                     f'{v["public"]}/5 · {v["holdout"]}/5')
    for key in CASES[3:]:
        v = data[key]
        new = data["08-feedback-"+key]
        ensure(new["status"] == "passed" and new["raw"] == "n <= 1536", "Unexpected retry")
        pixels += row(code(key), code(v["raw"]), "未建任务" if v["status"]=="invalid" else "1536 处返回 0",
                      '<span class="pos">修复通过</span>')
    for key in ("cap-01","zero","hole"):
        v = data[key]
        g = v["gate"]
        witnesses += row(code(v["raw"]), f'{v["public"]}/5 · {v["holdout"]}/5',
                         f'{g["four_passed"]}/4', f'{g["passed"]}/{g["checked"]}',
                         '<span class="neg">n='+str(g["witness"]["n"])+'</span>')
    for group, label in (("grid", "既有网格 · 区间法"), ("stress", "新切换点 · 构造值")):
        v = summary[group]
        grid += row(label, f'{v["total"]:,}', v["equivalent"], f'{v["wrong"]:,}',
                    v["false_accept" if group=="grid" else "final_misses"], v["false_reject"], numeric=True)
    values = dict(LAYERS=(ROOT/"ui/layers.svg").read_text("utf8"), PAGES=pages, PIXELS=pixels,
                  OLD=first["previous"], NOW=first["accepted"], ROWS=run["rows"], INPUTS=run["inputs"],
                  APPROVALS=run["approvals"], WITNESSES=witnesses, GRID=grid, TRACE=summary["trace_sha256"])
    source = OUT / "report"
    html = ['<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width,initial-scale=1">',
            '''<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">''',
            '<title>TaskProof v1.0 · DeepSeek 审批与边界验收技术报告</title>',
            '<style>', (source / "layout.css").read_text("utf8"), '</style></head><body>']
    for n in range(1, 5):
        page = (source / f"page{n}.html").read_text("utf8")
        for key, val in values.items():
            page = page.replace("@@" + key + "@@", str(val))
        ensure(not re.search(r"@@\w+@@", page), "Incomplete report")
        html += ['<article class="sheet"><header><div class="word"><svg viewBox="0 0 40 40" aria-hidden="true">'
                 '<path fill="#394cce" d="M20 2 2 11l18 9 18-9ZM2 17l18 9 18-9v6l-18 9-18-9ZM2 27l18 9 18-9-18 12Z"/>'
                 '<path d="m14 11 4 2.5L26 9" fill="none" stroke="white" stroke-width="2"/></svg>TaskProof</div>'
                 '<span>DEEPSEEK · RELEASE / 1.0</span></header>',
                 '<main>', page, '</main>',
                 '<footer>非负整数条件验收实验　 /　离线复验，新增模型调用 0 次'
                 f'<b>0{n} / 04</b></footer></article>']
    html.append('</body></html>')
    return ("\n".join(html)+"\n").encode("utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    raw = build()
    if not args.check:
        REPORT.write_bytes(raw)
    ensure(REPORT.read_bytes() == raw, "Report out of date")
    print(REPORT.name, len(raw), "OK")
