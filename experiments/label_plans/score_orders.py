#!/usr/bin/env python3
"""
Offline evaluation of label orders: per task, the fewest R2E/sigma steps any dataset plan needs
under the order after deordering (deorder.py). Matches the actual sigma horizon of GC2D on 1037 of
1092 tasks and is never below it, so it predicts runs without running them.

Order sources: NAME=DIR (DIR/<task lower-case>.txt, one label per line or space-separated),
"gc2d" (gc2d_order.txt), "sigma_bs" (sigma_bs_order.txt, GC2D after the shift). Prints per-domain
sums over the tasks every source covers; --jsonl writes the per-task scores.

Usage: score_orders.py DATASET TASKS --orders gc2d NAME=DIR ... [--jsonl OUT] [--max-plans 30]
"""
import argparse, collections, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "fts_dumps"))
from deorder import deorder, horizon, horizon_dup
from fts_lib import read_fts


def load_order(td, task, name, src):
    if name in ("gc2d", "sigma_bs"):
        f = f"{td}/{'gc2d_order' if name == 'gc2d' else 'sigma_bs_order'}.txt"
    else:
        f = f"{src}/{task.lower()}.txt"
    return [int(x) for x in open(f).read().split()] if os.path.exists(f) else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks")
    ap.add_argument("--orders", nargs="+", required=True)
    ap.add_argument("--jsonl")
    ap.add_argument("--max-plans", type=int, default=30, help="shortest N distinct plans per task")
    ap.add_argument("--max-length", type=int, default=5000)
    ap.add_argument("--agreement", action="store_true", help="also the share of plan pairs put forward")
    ap.add_argument("--dup", action="store_true", help="orders may contain a label several times (horizon_dup)")
    ap.add_argument("--include", help="regex: keep a plan only if one of its sources (algorithm, or 'ff_labels') matches")
    ap.add_argument("--exclude", help="regex: drop a plan if all of its sources match")
    a = ap.parse_args()
    srcs = [(o.split("=", 1) + [None])[:2] for o in a.orders]
    out = open(a.jsonl, "w") if a.jsonl else None
    dom = collections.defaultdict(collections.Counter)
    for t in [l.strip() for l in open(a.tasks) if l.strip()]:
        td = f"{a.dataset}/{t}"
        orders = {n: load_order(td, t, n, s) for n, s in srcs}
        if any(o is None for o in orders.values()):
            continue
        plans = [json.loads(l) for l in open(f"{td}/plans.jsonl")]
        def src_names(p):
            return [s.get("algorithm") if s["kind"] != "ff_labels" else "ff_labels" for s in p["sources"]]
        if a.include:
            plans = [p for p in plans if not p["valid"] or any(re.search(a.include, n or "") for n in src_names(p))]
        if a.exclude:
            plans = [p for p in plans if not p["valid"] or not all(re.search(a.exclude, n or "") for n in src_names(p))]
        plans = sorted((p["sequence"] for p in plans if p["valid"] and len(p["sequence"]) <= a.max_length),
                       key=len)[:a.max_plans]
        if not plans:
            continue
        fts = read_fts(f"{td}/fts.txt.gz")
        preds = [deorder(fts, p) for p in plans]
        rec = {"task": t}
        for n, o in orders.items():
            pos = set(o)
            o = o + [l for l in range(fts.L) if l not in pos]   # unmentioned labels last
            hz = horizon_dup if a.dup else horizon
            rec[n] = min(hz(o, p, pr) for p, pr in zip(plans, preds))
            if a.agreement:   # share of the plans' consecutive distinct pairs the order puts forward
                ps = {l: i for i, l in enumerate(o)}
                fw = tot = 0
                for p in plans:
                    for x, y in zip(p, p[1:]):
                        if x != y:
                            tot += 1; fw += ps[x] < ps[y]
                rec[n + "_agree"] = fw / tot if tot else 1.0
        if out:
            out.write(json.dumps(rec) + "\n")
        d = dom[t.split("__")[0]]
        d["n"] += 1
        for n in orders:
            d[n] += rec[n]
    names = [n for n, _ in srcs]
    tot = collections.Counter()
    print("domain\tn\t" + "\t".join(names))
    for d in sorted(dom):
        print(d, dom[d]["n"], *[dom[d][n] for n in names], sep="\t")
        tot.update(dom[d])
    print("TOTAL", tot["n"], *[tot[n] for n in names], sep="\t")
    if a.agreement and a.jsonl:
        out.close()
        recs = [json.loads(l) for l in open(a.jsonl)]
        print("mean agreement", *[f"{n} {sum(r[n + '_agree'] for r in recs) / len(recs):.3f}" for n in names])


if __name__ == "__main__":
    main()
