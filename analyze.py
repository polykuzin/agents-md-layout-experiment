#!/usr/bin/env python3
"""analyze.py [results.csv|results.jsonl]  (ARMS="A D" picks the pair) — A vs B per task (median, IQR), pass rates, paired Wilcoxon over tasks."""
import json, math, statistics as st, sys
from collections import defaultdict
from itertools import product

path = sys.argv[1] if len(sys.argv) > 1 else "results.csv"
if path.endswith(".csv"):                       # the published, anonymised table
    import csv
    num = lambda v: v == "True" if v in ("True", "False") else (float(v) if v not in ("", "None") else 0)
    rows = [{k: (v if k in ("task", "group", "arm", "rep") else num(v)) for k, v in r.items()} for r in csv.DictReader(open(path))]
else:
    rows = [json.loads(l) for l in open(path) if l.strip()]
# rep 4 of arm A is a time-drift control run on the same day as arm D; it is reported separately
rows = [r for r in rows if str(r["rep"]) != "4" or __import__("os").environ.get("WITH_CONTROL")]
METRICS = ["cost_usd", "cache_read", "output_tokens", "num_turns", "duration_ms", "permission_denials", "files_read"]
ARMS = tuple(__import__("os").environ.get("ARMS", "A B").split())   # baseline first, e.g. ARMS="A D"
by = defaultdict(list)
for r in rows:
    by[(r["task"], r["arm"])].append(r)


def q(xs, p):
    xs = sorted(xs)
    if not xs:
        return float("nan")
    k = (len(xs) - 1) * p
    f, c = math.floor(k), math.ceil(k)
    return xs[f] + (xs[c] - xs[f]) * (k - f)


def wilcoxon_exact(diffs):
    """Two-sided exact Wilcoxon signed-rank p-value (small n, zeros dropped)."""
    d = [x for x in diffs if x != 0]
    n = len(d)
    if n == 0:
        return float("nan"), 0
    ranks = sorted(range(n), key=lambda i: abs(d[i]))
    r = [0.0] * n
    i = 0
    while i < n:                                    # average ranks for ties
        j = i
        while j + 1 < n and abs(d[ranks[j + 1]]) == abs(d[ranks[i]]):
            j += 1
        for k in range(i, j + 1):
            r[ranks[k]] = (i + j) / 2 + 1
        i = j + 1
    w_plus = sum(r[i] for i in range(n) if d[i] > 0)
    total = sum(r)
    count = extreme = 0
    for signs in product((0, 1), repeat=n):
        s = sum(r[i] for i in range(n) if signs[i])
        count += 1
        if abs(s - total / 2) >= abs(w_plus - total / 2) - 1e-9:
            extreme += 1
    return extreme / count, n


tasks = sorted({t for t, _ in by})
print(f"{'task':32} {'arm':3} {'n':>2} {'pass':>5} {'cost med [IQR]':>22} {'cacheR M':>9} {'turns':>6} {'min':>6} {'deny':>5}")
for t in tasks:
    for a in ARMS:
        rs = by.get((t, a), [])
        if not rs:
            continue
        c = [r["cost_usd"] for r in rs]
        print(f"{t:32} {a:3} {len(rs):2} {sum(r['passed'] for r in rs):2}/{len(rs):<2} "
              f"{st.median(c):7.2f} [{q(c, .25):5.2f}-{q(c, .75):5.2f}] "
              f"{st.median([r['cache_read'] for r in rs]) / 1e6:9.2f} {st.median([r['num_turns'] for r in rs]):6.0f} "
              f"{st.median([r['duration_ms'] for r in rs]) / 6e4:6.1f} {st.median([r.get('permission_denials', 0) for r in rs]):5.0f}")

print(f"\nPaired over tasks (median per task, {ARMS[1]} − {ARMS[0]}):")
for m in METRICS:
    diffs, rel = [], []
    for t in tasks:
        a, b = by.get((t, ARMS[0])), by.get((t, ARMS[1]))
        if not a or not b:
            continue
        ma, mb = st.median([r.get(m, 0) or 0 for r in a]), st.median([r.get(m, 0) or 0 for r in b])
        diffs.append(mb - ma)
        if ma:
            rel.append((mb - ma) / ma)
    p, n = wilcoxon_exact(diffs)
    print(f"  {m:20} median Δ% {st.median(rel) * 100 if rel else float('nan'):+6.1f}  "
          f"tasks 2nd<1st: {sum(d < 0 for d in diffs)}/{len(diffs)}  Wilcoxon p={p:.3f} (n={n})")

pa = {a: [r["passed"] for r in rows if r["arm"] == a] for a in ARMS}
print("\npass@1:", {a: f"{sum(v)}/{len(v)}" for a, v in pa.items()})
p3 = {a: sum(any(r["passed"] for r in by.get((t, a), [])) for t in tasks) for a in ARMS}
print("pass@3 (tasks solved at least once):", {a: f"{v}/{len(tasks)}" for a, v in p3.items()})
tot = {a: sum(r["cost_usd"] for r in rows if r["arm"] == a) for a in ARMS}
print("total cost:", {a: round(v, 2) for a, v in tot.items()})
