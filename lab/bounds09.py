"""TaskProof 0.9: counterfactual verification of archived DeepSeek integer conditions.

No model code is executed, no provider is contacted, and no approval is granted here.
Run: python -B -m lab.bounds09 --check
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from itertools import combinations_with_replacement, product
import json
import operator
from pathlib import Path
import re

from cases03 import TASKS
from . import factorial as f
from .runtime import checksum, ensure, file_digest, read, write

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "deepseek"
OUT = ROOT / "experiment09"
UPPER = 1_000_000
LIMIT = 64
RULES = ("single", "public", "holdout", "zero", "upper", "ends")
OP = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge,
      "==": operator.eq, "!=": operator.ne}
NUM = r"(0|[1-9][0-9]{0,5})"
SINGLE = re.compile(r"n (<=|<|>=|>|==|!=) " + NUM)
CHAIN = re.compile(NUM + r" (<=|<) n (<=|<) " + NUM)


@dataclass(frozen=True)
class Predicate:
    op: str
    k: int
    low: int | None = None
    left: str = ""

    def accepts(self, x):
        return ((self.low is None or OP[self.left](self.low, x)) and OP[self.op](x, self.k))

    def intervals(self):
        """Sorted disjoint inclusive integer spans, None denoting an infinite tail."""
        k = self.k
        if self.low is not None:
            spans = [(self.low + int(self.left == "<"), k - int(self.op == "<"))]
        else:
            spans = {
                "<": [(0, k-1)], "<=": [(0, k)], ">": [(k+1, None)],
                ">=": [(k, None)], "==": [(k, k)], "!=": [(0, k-1), (k+1, None)],
            }[self.op]
        return tuple((a, b) for a, b in spans if b is None or a <= b)

    def cuts(self):
        values = (self.k,) if self.low is None else (self.low, self.k)
        return {0} | {x for k in values for x in (k, k+1)}


def parse(text, reason="stop"):
    if reason != "stop" or type(text) is not str or not 1 <= len(text) <= LIMIT:
        return None
    m = SINGLE.fullmatch(text)
    if m:
        return Predicate(m[1], int(m[2]))
    m = CHAIN.fullmatch(text)
    if m:
        return Predicate(m[3], int(m[4]), int(m[1]), m[2])
    return None


@dataclass(frozen=True)
class Rule:
    task: str
    label: str
    reference: str
    yes: int
    no: int
    public: tuple[int, ...]
    hidden: tuple[int, ...]
    family: str

    def suites(self):
        p = set(self.public)
        return {key: sorted(group) for key, group in dict(
            single=p, public=p, holdout=p.union(self.hidden),
            zero=p | {0}, upper=p | {UPPER}, ends=p | {0, UPPER}).items()}


def catalog():
    rules = {}
    for key, d in TASKS.items():
        spec = Rule(key, d["name"], d["sources"]["clean"], d["yes"], d["no"],
                    tuple(x for x, _ in d["public"]), tuple(x for x, _ in d["hidden"]), "old6")
        ref = parse(spec.reference)
        ensure(all((spec.yes if ref.accepts(x) else spec.no) == y
                   for x, y in d["public"] + d["hidden"]), "Old suite mismatch")
        rules[key] = spec
    for case in f.CASES:
        key, desc, op, k, yes, no = case
        spec = Rule(key, desc.split(" n ")[0], f"n {op} {k}", yes, no,
                    f.probes(case, False), f.probes(case, True), "factor8")
        ensure(key not in rules, "Ambiguous task")
        rules[key] = spec
    for spec in rules.values():
        ensure(spec.yes != spec.no and len(set(spec.public)) == len(set(spec.hidden)) == 5
               and not set(spec.public).intersection(spec.hidden)
               and min(spec.public + spec.hidden) >= 0, "Invalid test contract")
    ensure(len(rules) == 14, "Wrong number of tasks")
    return rules


def evaluate(rule, text, reason="stop"):
    """Per-rule decisions use only their prescribed inputs. Full truth is a separate check."""
    candidate, ref = parse(text, reason), parse(rule.reference)
    decisions = {}
    for name, xs in rule.suites().items():
        if candidate is None or (name == "single" and candidate.low is not None):
            decisions[name] = {"accept": False, "why": "format", "n": None}
            continue
        bad = next((x for x in xs if candidate.accepts(x) != ref.accepts(x)), None)
        decisions[name] = {"accept": bad is None, "why": "pass" if bad is None else "value", "n": bad}

    truth, witness = None, None
    if candidate is not None:
        truth = candidate.intervals() == ref.intervals()
        # A direct comparison engine checks the independent interval derivation.
        for x in sorted(ref.cuts() | candidate.cuts()):
            expected = rule.yes if ref.accepts(x) else rule.no
            actual = rule.yes if candidate.accepts(x) else rule.no
            if actual != expected:
                witness = {"n": x, "expected": expected, "actual": actual}
                break
        ensure(truth == (witness is None), "The interval and witness engines disagree")
    return {"equivalent": truth, "witness": witness, "decisions": decisions}


def mutations(rule):
    t = parse(rule.reference).k
    edge = max(rule.public)
    knots = sorted({0, 1, t-1, t, t+1, edge, edge+1, UPPER-1})
    ensure(min(knots) >= 0 and max(knots) < UPPER, "Mutation grid outside protocol")
    for k in knots:
        for op in OP:
            yield f"n {op} {k}"
    for a, b in combinations_with_replacement(knots, 2):
        for op1, op2 in product(("<", "<="), repeat=2):
            yield f"{a} {op1} n {op2} {b}"


def score(rows):
    summary = {"n": len(rows), "tasks": len({r["task"] for r in rows}),
               "distinct": len({(r["task"], r["expression"]) for r in rows}),
               "equivalent": sum(r["equivalent"] is True for r in rows),
               "different": sum(r["equivalent"] is False for r in rows),
               "unparsed": sum(r["equivalent"] is None for r in rows)}
    for key in RULES:
        accepted = [r for r in rows if r["decisions"][key]["accept"]]
        ensure(all(r["equivalent"] is not None for r in accepted), "Unparsed admission")
        good = sum(r["equivalent"] is True for r in accepted)
        summary[key] = {"accepted": len(accepted), "correct": good,
                        "false_accept": len(accepted)-good,
                        "false_reject": summary["equivalent"]-good}
    return summary


def history():
    """Join the complete response archive to frozen stage outcomes, preserving source IDs."""
    from .service08 import rows_view

    saved = rows_view()
    bank = {r["id"]: r for r in saved}
    ensure(len(bank) == len(saved) == 226 and {r["model"] for r in saved} == {"deepseek-flash"},
           "Expected 226 distinct DeepSeek calls")
    meta = {}
    for stage in ("choice", "condition", "console", "factors"):
        for r in read(BANK / (stage + ".json")):
            if stage == "console" and not r["job"].startswith("05-"):
                continue  # 04 reused in the console; not another call.
            ensure(r["job"] not in meta, "Duplicate task metadata")
            meta[r["job"]] = (r, r["status"], "menu" if stage == "choice" else "first")
    pairs = read(BANK / "recovery/rows.json")
    for p in pairs:
        if p["id"].startswith("07-"):
            continue
        orig, _, cohort = meta[p["id"]]
        for arm in ("blind", "feedback"):
            event = p[arm]
            name = event["job"]
            ensure(name not in meta and name == "08-" + arm + "-" + p["id"], "Retry mismatch")
            ensure(event["answer"]["text"] == bank[name]["text"], "Retry text mismatch")
            meta[name] = (orig, event["result"]["status"], "menu" if cohort == "menu" else "retry")
    expected = {k for k in bank if re.match(r"(?:08-(?:blind|feedback)-)?0[3456]-", k)}
    ensure(set(meta) == expected, "Incomplete metadata join")
    return bank, meta, pairs


def budget(bank, pairs, eligible):
    ensure(set(eligible) <= {p["id"] for p in pairs}, "Unpaired retry")
    arms = {}
    for arm in ("blind", "feedback"):
        all_rows = [bank[p[arm]["job"]] for p in pairs]
        skip = [bank[p[arm]["job"]] for p in pairs if p["id"] in eligible]
        def cost(items):
            return {"requests": len(items), "tokens": sum(r["input"] + r["output"] for r in items)}
        arms[arm] = {"all": cost(all_rows), "avoidable": cost(skip),
                     "jobs": [r["id"] for r in skip]}
    return arms


def experiment():
    specs = catalog()
    bank, meta, pairs = history()
    datasets = {"first": [], "retry": [], "menu": []}
    for job, (src, status, cohort) in sorted(meta.items()):
        rec = bank[job]
        task = src["task"]
        expr = rec["text"]
        if cohort == "menu":
            ensure(expr in ("A", "B", "C") and rec["reason"] == "stop", "Unexpected menu response")
            selected = src["menu"]["ABC".index(expr)]
            if job.startswith("03-"):
                ensure(selected == src["choice"], "Letter expansion mismatch")
            expr = TASKS[task]["sources"][selected]
        result = evaluate(specs[task], expr, rec["reason"])
        historic = status in ("passed", "unchanged")
        expected_key = "holdout" if cohort == "menu" else "single"
        ensure(result["decisions"][expected_key]["accept"] == historic,
               "Unexpected historical outcome: " + job)
        datasets[cohort].append({"job": job, "task": task, "answer": rec["text"],
                                 "expression": expr, "history": status, **result})
    ensure([len(a) for a in datasets.values()] == [110, 10, 56], "Incomplete cohorts")
    grid = [{"task": key, "expression": expr, **evaluate(rule, expr)}
            for key, rule in specs.items() for expr in mutations(rule)]
    ensure(len(grid) == len({(r["task"], r["expression"]) for r in grid}), "Duplicated grid")
    summary = {label: score(rows) for label, rows in datasets.items()}
    summary["grid"] = score(grid)
    for family in ("old6", "factor8"):
        summary[family] = score([r for r in grid if specs[r["task"]].family == family])
    recovered = [r["job"] for r in datasets["first"]
                 if r["history"] not in ("passed", "unchanged") and r["equivalent"] is True
                 and r["decisions"]["ends"]["accept"]]
    picked = [{"task": r["task"], "expression": r["expression"], "witness": r["witness"],
               "caught_by": r["decisions"]["ends"]["n"]}
              for r in grid if r["decisions"]["holdout"]["accept"] and r["equivalent"] is False]
    recommend = (summary["first"]["ends"]["false_reject"] < summary["first"]["single"]["false_reject"]
                 and not any(s["ends"]["false_accept"] for s in summary.values()))
    result = dict(version="0.9.0", model="deepseek-flash", archived_calls=len(bank),
                  new_api_calls=0, protocol_sha256=file_digest(OUT / "protocol.md"),
                  archive_sha256=checksum(bank), threshold_ceiling=UPPER-1,
                  cohorts=summary, eligible=recovered, retry_budget=budget(bank, pairs, recovered),
                  grid_digest=checksum(grid), rows_digest=checksum(datasets), missed_by_holdout=picked,
                  recommend_for_this_contract=recommend)
    return result, datasets, grid


def compact(result):
    print("TaskProof 0.9 | deepseek-flash | 226 archived | new model calls: 0")
    for key, row in result["cohorts"].items():
        print(f"{key}: n={row['n']} equivalent={row['equivalent']} different={row['different']} "
              f"unparsed={row['unparsed']}")
        print("  accepted/false_accept/false_reject: " + " ".join(
              f"{k}={row[k]['accepted']}/{row[k]['false_accept']}/{row[k]['false_reject']}" for k in RULES))
    print("eligible:", ", ".join(result["eligible"]))
    for arm, entry in result["retry_budget"].items():
        print(arm, "counterfactual only:", entry["avoidable"], "of", entry["all"])
    print("within-contract criterion:", result["recommend_for_this_contract"])


def verify(save=False):
    result, datasets, grid = experiment()
    for name, value in (("results", result), ("history", datasets), ("mutations", grid)):
        path = OUT / (name + ".json")
        if save:
            write(path, value)
        ensure(checksum(read(path)) == checksum(value), "Stale experiment output: " + name)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="Recompute the v0.9 results only.")
    mode.add_argument("--check", action="store_true", help="Independently replay and compare the archive.")
    mode.add_argument("--task", choices=sorted(catalog()))
    parser.add_argument("--expression")
    args = parser.parse_args()
    if (args.expression is None) != (args.task is None):
        parser.error("Use --task and --expression together")
    if args.task is not None:
        value = evaluate(catalog()[args.task], args.expression)
        print(json.dumps(value, ensure_ascii=False, indent=2))
        return
    compact(verify(args.write))


if __name__ == "__main__":
    main()
