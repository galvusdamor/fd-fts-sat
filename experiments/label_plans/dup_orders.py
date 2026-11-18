#!/usr/bin/env python3
"""
GC2D with duplicate labels where the goal chains need a label more than once.

Per goal factor the shortest abstract plan (product of the factor and its strongest ancestors,
depth <= 2: seq_chains.Task, as GC2's chains); for every label occurring k > 1 times in such a chain,
its 2nd..k-th occurrences get a copy in the order, placed right after the GC2D position of the label
preceding that occurrence in the chain (at the front if the chain starts with it). Labels are never
removed; the result is GC2D plus copies. Score with score_orders.py --dup.

Usage: dup_orders.py DATASET TASKS OUTDIR [--name dup] [--max-states 20000] [--time-limit 20]
"""
import argparse, collections, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "fts_dumps"))
from fts_lib import read_fts
from seq_chains import Task


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks"); ap.add_argument("outdir")
    ap.add_argument("--name", default="dup")
    ap.add_argument("--max-states", type=int, default=20000)
    ap.add_argument("--time-limit", type=float, default=20)
    a = ap.parse_args()
    os.makedirs(f"{a.outdir}/{a.name}", exist_ok=True)
    log = open(f"{a.outdir}/{a.name}.jsonl", "a")
    for t in [l.strip() for l in open(a.tasks) if l.strip()]:
        out = f"{a.outdir}/{a.name}/{t.lower()}.txt"
        if os.path.exists(out):
            continue
        td = f"{a.dataset}/{t}"
        gc2 = [int(x) for x in open(f"{td}/gc2d_order.txt").read().split()]
        T = Task(read_fts(f"{td}/fts.txt.gz"))
        deadline = time.time() + a.time_limit
        after = collections.defaultdict(list)    # GC2D index (or -1) -> copies to insert after it
        pos = {l: i for i, l in enumerate(gc2)}
        copies = 0
        for g in T.goals:
            fac = T.product_factors(g, a.max_states)
            path, _ = T.bfs(fac, list(T.fts.init), g, a.max_states, deadline)
            if not path:
                continue
            seen = collections.Counter()
            for i, l in enumerate(path):
                seen[l] += 1
                if seen[l] > 1:
                    anchor = pos[path[i - 1]] if i > 0 else -1
                    if l not in after[anchor]:
                        after[anchor].append(l); copies += 1
        order = list(after.get(-1, []))
        for i, l in enumerate(gc2):
            order.append(l)
            order.extend(after.get(i, []))
        open(out, "w").write("\n".join(map(str, order)) + "\n")
        log.write(json.dumps(dict(task=t, copies=copies)) + "\n"); log.flush()


if __name__ == "__main__":
    main()
