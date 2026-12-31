"""Exploratory four-point verification, independent of UI and of model inference."""
from __future__ import annotations

import argparse
from itertools import product

from . import bounds09 as lab
from .runtime import checksum, ensure, file_digest, read, write


def select_points(examples, upper=lab.UPPER):
    """Return the four labelled test points. A single-threshold contract is REQUIRED."""
    ys = {}
    for x, y in examples:
        ensure(type(x) is int and x >= 0 and type(y) is bool and ys.get(x, y) == y,
               "Invalid or inconsistent public data")
        ys[x] = y
    data = sorted(ys.items())
    changes = [(left, right) for left, right in zip(data, data[1:]) if left[1] != right[1]]
    ensure(len(changes) == 1, "One public transition required")
    (a, first), (b, second) = changes[0]
    ensure(type(upper) is int and 2 <= b <= upper-2 and a+1 == b, "Unresolved or extreme boundary")
    return {0: first, a: first, b: second, upper: second}


def quartet(rule):
    ref = lab.parse(rule.reference)
    # Emulate a public labelled suite, using no hidden examples.
    return select_points([(x, ref.accepts(x)) for x in rule.public])


def first_bad(candidate, points):
    return next((x for x, wanted in points.items() if candidate.accepts(x) != wanted), None)


def leave_one_out(rule, points):
    _, a, b, end = points
    if points[0]:
        alternatives = {0: f"n == {a}", a: f"n < {a}", b: f"n <= {b}", end: f"n != {b}"}
    else:
        alternatives = {0: f"n != {a}", a: f"n >= {a}", b: f"n > {b}", end: f"n == {b}"}
    out = []
    for x, expr in alternatives.items():
        candidate = lab.parse(expr)
        reduced = {k: v for k, v in points.items() if k != x}
        truth = lab.evaluate(rule, expr)
        ensure(first_bad(candidate, reduced) is None and first_bad(candidate, points) == x
               and truth["equivalent"] is False, "Invalid ablation witness")
        out.append(dict(omitted=x, expression=expr, first_error=truth["witness"]))
    return out


def partition(points, grouped=True):
    """Cover all constants. When grouped=False this is direct enumeration for tiny tests."""
    _, a, b, end = points
    if not grouped:
        return [(i, i) for i in range(end)]
    return [(lo, hi) for lo, hi in ((0, 0), (1, a-1), (a, a), (b, b), (b+1, end-1)) if hi >= lo]


def verify_space(points, grouped=True):
    parts = partition(points, grouped)
    _, a, b, end = points
    reference = ((0, a),) if points[0] else ((b, None),)
    result = {"representatives": 0, "represented_forms": 0, "accepted_forms": 0,
              "false_accept": 0, "false_reject": 0}

    def add(candidate, weight):
        test_pass = first_bad(candidate, points) is None
        equivalent = candidate.intervals() == reference
        result["representatives"] += 1
        result["represented_forms"] += weight
        result["accepted_forms"] += weight * test_pass
        result["false_accept"] += weight * (test_pass and not equivalent)
        result["false_reject"] += weight * (not test_pass and equivalent)

    for op, (lo, hi) in product(lab.OP, parts):
        add(lab.Predicate(op, lo), hi-lo+1)
    for left, op, (lo, hi), (low, high) in product(("<", "<="), ("<", "<="), parts, parts):
        add(lab.Predicate(op, low, lo, left), (hi-lo+1)*(high-low+1))
    ensure(result["represented_forms"] == 6*end + 4*end*end, "Incomplete syntax coverage")
    # Exactly two single comparisons; two further equivalent chains for a true prefix.
    ensure(result["accepted_forms"] == 2 + 2*int(points[0]), "Unexpected strict equivalents")
    return result


def run():
    # Original experiment is read-only. Never seal a stale predecessor.
    prior = lab.verify()
    rules = lab.catalog()
    suites = {name: quartet(r) for name, r in rules.items()}
    cases = {}
    for key, spec in rules.items():
        points = suites[key]
        cases[key] = {"probes": list(points), "labels": list(points.values()),
                      "ablation": leave_one_out(spec, points), "syntax": verify_space(points)}
    cohorts = read(lab.OUT / "history.json")
    cohorts["grid"] = read(lab.OUT / "mutations.json")
    summaries = {}
    for label, rows in cohorts.items():
        admitted = wrong = missed = unparsed = disagreement = 0
        for row in rows:
            candidate = lab.parse(row["expression"])
            ok = candidate is not None and first_bad(candidate, suites[row["task"]]) is None
            admitted += ok
            unparsed += candidate is None
            wrong += ok and row["equivalent"] is not True
            missed += not ok and row["equivalent"] is True
            disagreement += ok != row["decisions"]["ends"]["accept"]
        summaries[label] = dict(n=len(rows), accepted=admitted, unparsed=unparsed,
                                false_accept=wrong, false_reject=missed,
                                disagreement_with_ends=disagreement)
    return {"phase": "exploratory", "origin_sha256": checksum(prior),
            "protocol_sha256": file_digest(lab.OUT / "follow-up.md"),
            "public_hidden_points": sum(len(r.suites()["holdout"]) for r in rules.values()),
            "endpoint_points": sum(len(r.suites()["ends"]) for r in rules.values()),
            "four_point_total": sum(len(xs) for xs in suites.values()),
            "ablation_witnesses": sum(len(v["ablation"]) for v in cases.values()),
            "representatives": sum(v["syntax"]["representatives"] for v in cases.values()),
            "cases": cases, "cohorts": summaries, "new_api_calls": 0}


def verify(save=False):
    result = run()
    dest = lab.OUT / "fourpoint.json"
    if save:
        write(dest, result)
    ensure(checksum(read(dest)) == checksum(result), "Four-point evidence drift")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--write", action="store_true")
    action.add_argument("--check", action="store_true")
    args = parser.parse_args()
    res = verify(args.write)
    print("TaskProof 0.9 | exploratory Q | new model calls: 0")
    print("suite sizes", *(f"{k}={res[k]}" for k in
          ("public_hidden_points", "endpoint_points", "four_point_total")))
    print("representatives", res["representatives"], "leave-one-out witnesses", res["ablation_witnesses"])
    for k, v in sorted(res["cohorts"].items()):
        print(k, v)
    print("syntax false accepts/rejects",
          sum(x["syntax"]["false_accept"] for x in res["cases"].values()),
          sum(x["syntax"]["false_reject"] for x in res["cases"].values()))


if __name__ == "__main__":
    main()
