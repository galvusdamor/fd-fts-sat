#!/usr/bin/env python3
"""
Why does GC2D need more steps than the plan-optimal order? For each task, its best plan (fewest
steps under its own optimal order) is scored under GC2D, and every break GC2D adds over the
optimum -- a consecutive pair (a, b) of the plan that GC2D orders b before a -- is classified:

  where     chain-chain-explicit  GC2's chain pairs (gc2d_hints.txt) order b before a (transitively)
            chain-chain-merge     both are chain labels, no chain relation: the merge decided
            chain-leftover / leftover-chain / leftover-leftover   (a's status first)
  feeds     a feeds b: in some factor a moves into a state where b moves (the plan's causal order),
            b feeds a, both, or neither (independent: the order of the two is free in the task)

Usage: diagnose_gc2.py DATASET TASKS [--csv OUT]
"""
import argparse, collections, csv, json, os, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fts_dumps"))
from fts_lib import read_fts


def best_plan(td):
    plans = [json.loads(l) for l in open(f"{td}/plans.jsonl")]
    plans = [p for p in plans if p["valid"]]
    ords = [json.loads(l) for l in open(f"{td}/orders.jsonl")]
    i = min(range(len(ords)), key=lambda i: (ords[i]["breaks_opt"], ords[i]["length"]))
    return plans[i]["sequence"], ords[i]


def feeders(fts):
    """moves_into[f][l] = states l moves into, moves_from[f][l] = states l moves out of"""
    into, frm = [], []
    for f in range(fts.F):
        a, b = {}, {}
        for l, tr in fts.trans[f].items():
            for s, t in tr:
                if s != t:
                    a.setdefault(l, set()).add(t)
                    b.setdefault(l, set()).add(s)
        into.append(a); frm.append(b)
    def feeds(x, y):
        return any(into[f].get(x, set()) & frm[f].get(y, set()) for f in range(fts.F))
    return feeds


def closure_before(hints):
    """reach[x] = labels the chain pairs put after x (transitively)"""
    succ = collections.defaultdict(set)
    for a, b in hints:
        succ[a].add(b)
    reach = {}
    def go(x):
        if x in reach:
            return reach[x]
        reach[x] = set()
        st, seen = [x], {x}
        while st:
            v = st.pop()
            for w in succ.get(v, ()):
                if w not in seen:
                    seen.add(w); st.append(w)
        seen.discard(x)
        reach[x] = seen
        return seen
    return go


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks")
    ap.add_argument("--csv")
    a = ap.parse_args()
    tasks = [l.strip() for l in open(a.tasks) if l.strip()]
    total = collections.Counter()
    rows = []
    for t in tasks:
        td = f"{a.dataset}/{t}"
        if not os.path.exists(f"{td}/gc2d_hints.txt"):
            continue
        plan, o = best_plan(td)
        gpos = {l: i for i, l in enumerate(map(int, open(f"{td}/gc2d_order.txt").read().split()))}
        opos = {l: i for i, l in enumerate(o["order"])}
        hints = [tuple(map(int, h.split(">"))) for h in open(f"{td}/gc2d_hints.txt").read().split()]
        chain = {x for h in hints for x in h}
        after = closure_before(hints)
        feeds = feeders(read_fts(f"{td}/fts.txt.gz"))
        c = collections.Counter()
        for x, y in zip(plan, plan[1:]):
            if x == y:
                continue
            g_break = gpos[x] >= gpos[y]
            o_break = opos[x] >= opos[y]
            c["pairs"] += 1
            c["pair_feeds"] += feeds(x, y)
            if not g_break or o_break:
                continue
            c["extra_breaks"] += 1
            if x in chain and y in chain:
                where = "chain-chain-explicit" if x in after(y) else "chain-chain-merge"
            else:
                where = ("chain" if x in chain else "leftover") + "-" + ("chain" if y in chain else "leftover")
            fx, fy = feeds(x, y), feeds(y, x)
            fd = "both" if fx and fy else "a_feeds_b" if fx else "b_feeds_a" if fy else "independent"
            c[f"where:{where}"] += 1
            c[f"feeds:{fd}"] += 1
        c["plan_labels"] = len(set(plan))
        c["plan_chain_labels"] = len(set(plan) & chain)
        c["steps_opt"] = 1 + o["breaks_opt"]
        c["steps_gc2d"] = 1 + o["breaks_gc2d"]
        total.update(c)
        rows.append(dict(task=t, **c))
    keys = sorted(total)
    for k in keys:
        print(f"{k}\t{total[k]}")
    if a.csv and rows:
        with open(a.csv, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["task"] + keys, restval=0)
            w.writeheader(); w.writerows(rows)


if __name__ == "__main__":
    main()
