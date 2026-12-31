"""Six integer business predicates. Only this module knows the private probes.
All inputs are nonnegative; all monetary amounts are integer cents.
"""

import operator

OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}
FLIP = {"<": "<=", "<=": "<", ">": ">=", ">=": ">"}


def source(task, expr):
    return (
        f"def {task['fn']}(n: int) -> int:\n"
        f"    return {task['yes']} if {expr} else {task['no']}\n"
    )


def make(name, spec, fn, op, threshold, yes, no, limit):
    t = threshold
    if op.startswith(">"):
        public = [0, t - 1, t, t + 1, limit]
        hidden = [1, t - 2, t + 2, limit - 1, limit + 1]
        cap = f"{t} {op.replace('>', '<')} n <= {limit}"
    else:
        public = [1, t - 1, t, t + 1, limit]
        hidden = [0, t - 2, t + 2, limit - 1, limit + 1]
        cap = f"1 <= n {op} {t}"

    def tests(values):
        return [(x, yes if OPS[op](x, t) else no) for x in values]

    return {
        "name": name,
        "spec": spec,
        "fn": fn,
        "yes": yes,
        "no": no,
        "public": tests(public),
        "hidden": tests(hidden),
        "sources": {"bug": f"n {FLIP[op]} {t}", "clean": f"n {op} {t}", "cap": cap},
    }


TASKS = {
    "shipping": make(
        "满额免邮",
        "订单金额 n 分，满 10000 分免邮，否则收 800 分。",
        "shipping_fee",
        ">=",
        10000,
        0,
        800,
        50000,
    ),
    "stock": make(
        "库存预警",
        "库存 n 件，少于 10 件时预警返回 1，否则返回 0。",
        "reorder",
        "<",
        10,
        1,
        0,
        60,
    ),
    "coupon": make(
        "优惠券门槛",
        "消费 n 分，超过 20000 分才减 1500 分，否则减 0 分。",
        "discount",
        ">",
        20000,
        1500,
        0,
        90000,
    ),
    "page": make(
        "分页校验",
        "请求 n 条记录，最多允许 50 条，合法返回 1，否则返回 0。",
        "valid_size",
        "<=",
        50,
        1,
        0,
        200,
    ),
    "delay": make(
        "超时判定",
        "等待 n 秒，超过 30 秒算超时并返回 1，否则返回 0。",
        "timed_out",
        ">",
        30,
        1,
        0,
        120,
    ),
    "points": make(
        "积分等级",
        "积分 n，达到 600 分返回等级 2，否则返回等级 1。",
        "tier",
        ">=",
        600,
        2,
        1,
        3000,
    ),
}
