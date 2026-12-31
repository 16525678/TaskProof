"""Build the four-page, offline HTML report; use print09.cjs for the PDF."""
from __future__ import annotations
import argparse
from html import escape
import re

from .bounds09 import OUT, ROOT
from .fourpoint09 import verify
from .runtime import ensure, read

REPORT = ROOT / "reports" / "TaskProof-v0.9-DeepSeek技术报告.html"


def build():
    q = verify()
    res = read(OUT / "results.json")
    grid, first = [res["cohorts"][x] for x in ("grid", "first")]
    firstbad = next(x for x in res["missed_by_holdout"] if x["expression"] == "9999 < n <= 50001"
                    and x["task"] == "shipping")["witness"]["n"]
    qg = q["cohorts"]["grid"]
    scores = {**grid, "four": qg}
    flags = [("single", "只收单比较＋公开"), ("public", "仅公开"),
             ("holdout", "公开＋原保留"), ("zero", "公开＋0"),
             ("upper", "公开＋1000000"), ("ends", "公开＋两端"), ("four", "四点法")]
    table = []
    for key, label in flags:
        vals = scores[key]
        cells = "".join(f'<td class="num">{vals[k]}</td>' for k in ("accepted", "false_accept", "false_reject"))
        table.append('<tr class="' + ('good' if key == 'four' else '') + '"><td>'+label+'</td>'+cells+'</tr>')
    bars = []
    for (key, label), color in zip([flags[1], flags[2], flags[6]], ["#ba4663", "#bb6719", "#067668"]):
        value = scores[key]["false_accept"]
        width = value*100 / grid["public"]["false_accept"]
        bars.append(f'<div class="bar" style="--color:{color}"><label>{label}</label>'
                    f'<i><s style="width:{width:.2f}%"></s></i><strong>{value}</strong></div>')
    cost = []
    for arm, label in (("blind", "原样"), ("feedback", "带反馈")):
        data = res["retry_budget"][arm]
        total, skip = (data[k]["tokens"] for k in ("all", "avoidable"))
        cost.append(f'<tr><td>{label}</td><td class="num">{data["all"]["requests"]}</td>'
                    f'<td class="num">{total:,}</td><td class="num">{skip}</td>'
                    f'<td class="num">{skip/total:.1%}</td></tr>')
    loo = []
    for row in q["cases"]["page"]["ablation"]:
        loo.append(f'<tr><td>{row["omitted"]:,}</td><td><code>{escape(row["expression"])}</code></td>'
                   f'<td class="num">{row["first_error"]["n"]:,}</td></tr>')
    # Narrative is specific to this snapshot, not a report generator for arbitrary new evidence.
    ensure((first["n"], first["single"]["accepted"], q["cohorts"]["first"]["accepted"],
            len(res["eligible"]), grid["different"], grid["equivalent"],
            grid["holdout"]["false_accept"], q["ablation_witnesses"], firstbad)
           == (110, 105, 108, 3, 2648, 40, 24, 56, 50002), "Report narrative drift")
    values = dict(LAYERS=(ROOT / "ui/layers.svg").read_text("utf8"),
                  SINGLE=first["single"]["accepted"], FOUR=q["cohorts"]["first"]["accepted"],
                  ELIGIBLE="、".join(map(escape, res["eligible"])), FIRSTBAD=firstbad, TOTAL=f'{grid["n"]:,}',
                  GOOD=grid["equivalent"], BAD=f'{grid["different"]:,}', CHART="".join(bars),
                  TABLE="".join(table), LOO="".join(loo), COST="".join(cost),
                  REPS=f'{q["representatives"]:,}', ABLATIONS=q["ablation_witnesses"])
    source = OUT / "report"
    html = ['<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width,initial-scale=1">',
            '''<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">''',
            '<title>TaskProof v0.9 · DeepSeek 条件复验技术报告</title>',
            '<style>', (source / "layout.css").read_text("utf8"), '</style></head><body>']
    for n in range(1, 5):
        page = (source / f"page{n}.html").read_text("utf8")
        for key, val in values.items():
            page = page.replace("@@" + key + "@@", str(val))
        ensure(not re.search(r"@@\w+@@", page), "Incomplete report")
        html += ['<article class="sheet"><header><div class="word"><svg viewBox="0 0 40 40" aria-hidden="true">'
                 '<path fill="#394cce" d="M20 2 2 11l18 9 18-9ZM2 17l18 9 18-9v6l-18 9-18-9ZM2 27l18 9 18-9-18 12Z"/>'
                 '<path d="m14 11 4 2.5L26 9" fill="none" stroke="white" stroke-width="2"/></svg>TaskProof</div>'
                 '<span>DEEPSEEK · VERIFICATION / 0.9</span></header>',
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
