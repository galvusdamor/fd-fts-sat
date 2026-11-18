#!/usr/bin/env python3
"""
Duplicate labels without changing the encoding: a copy of label l is a new label with l's cost and
l's transitions in every factor (unlisted = self-loop everywhere, as in the dump), so the encoding
may fire l twice per step -- once as l, once as the copy. A plan maps copies back to l.

Copies come from the goal chains as in dup_orders.py (shortest abstract plan per goal factor in the
product with its strongest ancestors, depth <= 2): every 2nd..k-th occurrence of a label in a chain
gets a copy right after the base-order position of the chain label preceding it. Output, per task:

  OUT/ds/<task>/fts.txt.gz      the dump with the copies appended (labels L, L+1, ...)
  OUT/ds/<task>/copies.txt      "copy original" per line
  OUT/order/<task lower>.txt    the base order with the copies at their positions (new ids)

Usage: dup_dump.py DATASET TASKS OUT --base DIR [--max-states 20000] [--time-limit 20]
  (tasks without copies are skipped; evaluate with eval_orders.py OUT/ds ... --orders dup=OUT/order)
"""
import argparse, collections, gzip, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "fts_dumps"))
from fts_lib import read_fts
from seq_chains import Task


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks"); ap.add_argument("out")
    ap.add_argument("--base", required=True)
    ap.add_argument("--max-states", type=int, default=20000)
    ap.add_argument("--time-limit", type=float, default=20)
    a = ap.parse_args()
    os.makedirs(f"{a.out}/order", exist_ok=True)
    log = open(f"{a.out}/dup_dump.jsonl", "a")
    for t in [l.strip() for l in open(a.tasks) if l.strip()]:
        if os.path.exists(f"{a.out}/ds/{t}/fts.txt.gz"):
            continue
        td = f"{a.dataset}/{t}"
        bf = f"{a.base}/{t.lower()}.txt"
        if not os.path.exists(bf):
            continue
        base = [int(x) for x in open(bf).read().split()]
        pos = {l: i for i, l in enumerate(base)}
        fts = read_fts(f"{td}/fts.txt.gz")
        T = Task(fts)
        deadline = time.time() + a.time_limit
        after = collections.defaultdict(list)          # base index (or -1) -> originals to copy after it
        for g in T.goals:
            path, _ = T.bfs(T.product_factors(g, a.max_states), list(fts.init), g, a.max_states, deadline)
            if not path:
                continue
            seen = collections.Counter()
            for i, l in enumerate(path):
                seen[l] += 1
                if seen[l] > 1:
                    anchor = pos[path[i - 1]] if i > 0 else -1
                    if l not in after[anchor]:
                        after[anchor].append(l)
        copies = []                                     # (new id, original)
        order = []
        def emit_copies(idx):
            for l in after.get(idx, ()):
                copies.append((fts.L + len(copies), l))
                order.append(copies[-1][0])
        emit_copies(-1)
        for i, l in enumerate(base):
            order.append(l)
            emit_copies(i)
        if not copies:
            log.write(json.dumps(dict(task=t, copies=0)) + "\n"); log.flush()
            continue
        os.makedirs(f"{a.out}/ds/{t}", exist_ok=True)
        orig_of = dict(copies)
        with gzip.open(f"{td}/fts.txt.gz", "rt") as src, gzip.open(f"{a.out}/ds/{t}/fts.txt.gz", "wt") as dst:
            for line in src:
                if line.startswith("fts "):
                    _, F, L = line.split()
                    line = f"fts {F} {int(L) + len(copies)}\n"
                dst.write(line)
            for c, l in copies:
                dst.write(f"label {c} {fts.cost[l]}\n")
            for f in range(fts.F):
                for c, l in copies:
                    for s, u in fts.trans[f].get(l, ()):
                        dst.write(f"t {f} {c} {s} {u}\n")
        open(f"{a.out}/ds/{t}/copies.txt", "w").write("".join(f"{c} {l}\n" for c, l in copies))
        open(f"{a.out}/order/{t.lower()}.txt", "w").write("\n".join(map(str, order)) + "\n")
        log.write(json.dumps(dict(task=t, copies=len(copies), labels=fts.L)) + "\n"); log.flush()


if __name__ == "__main__":
    main()
