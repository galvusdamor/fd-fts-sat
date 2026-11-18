#!/usr/bin/env python3
"""
Analytical label-order variants built from GC2D and the task (no plans), written as order files for
score_orders.py / eval_orders.py:

  jit      leftover labels (not on a GC2 goal chain) move to just before the first chain label they
           feed (GC2D position of that label); unfed/unfeeding leftovers stay where GC2D put them
  asap     leftovers move to just after the last chain label that feeds them

"feeds": in some factor, a moves into a state from which b moves (b's precondition there can be
established by a). Ties keep GC2D's relative order.

Usage: order_variants.py DATASET TASKS OUTDIR --variants jit asap
"""
import argparse, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "fts_dumps"))
from fts_lib import read_fts


def feed_sets(fts):
    """into[l], out[l]: sets of (factor, state) l moves into / out of"""
    into, out = {}, {}
    for f in range(fts.F):
        for l, tr in fts.trans[f].items():
            for s, t in tr:
                if s != t:
                    into.setdefault(l, set()).add((f, t))
                    out.setdefault(l, set()).add((f, s))
    return into, out


def reposition(gc2, chain, key):
    """leftover l gets the fractional position key(l) (or keeps its own); stable sort"""
    pos = {l: i for i, l in enumerate(gc2)}
    k = {}
    for l in gc2:
        if l in chain:
            k[l] = (pos[l], 0, pos[l])
        else:
            p = key(l)
            k[l] = (p[0], p[1], pos[l]) if p is not None else (pos[l], 0, pos[l])
    return sorted(gc2, key=k.get)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks"); ap.add_argument("outdir")
    ap.add_argument("--variants", nargs="+", default=["jit", "asap"])
    a = ap.parse_args()
    for v in a.variants:
        os.makedirs(f"{a.outdir}/{v}", exist_ok=True)
    for t in [l.strip() for l in open(a.tasks) if l.strip()]:
        td = f"{a.dataset}/{t}"
        if not os.path.exists(f"{td}/gc2d_hints.txt"):
            continue
        gc2 = [int(x) for x in open(f"{td}/gc2d_order.txt").read().split()]
        pos = {l: i for i, l in enumerate(gc2)}
        chain = {int(x) for h in open(f"{td}/gc2d_hints.txt").read().split() for x in h.split(">")}
        fts = read_fts(f"{td}/fts.txt.gz")
        into, out = feed_sets(fts)
        # chain labels by the (factor, state) pairs they move out of / into
        need = {}
        give = {}
        for c in chain:
            for fs in out.get(c, ()):
                need.setdefault(fs, []).append(pos[c])
            for fs in into.get(c, ()):
                give.setdefault(fs, []).append(pos[c])
        for v in a.variants:
            if v == "jit":
                def key(l):
                    ps = [p for fs in into.get(l, ()) for p in need.get(fs, ())]
                    return (min(ps), -1) if ps else None      # just before the consumer
            else:
                def key(l):
                    ps = [p for fs in out.get(l, ()) for p in give.get(fs, ())]
                    return (max(ps), 1) if ps else None       # just after the supplier
            order = reposition(gc2, chain, key)
            open(f"{a.outdir}/{v}/{t.lower()}.txt", "w").write("\n".join(map(str, order)) + "\n")


if __name__ == "__main__":
    main()
