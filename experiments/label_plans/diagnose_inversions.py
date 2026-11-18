#!/usr/bin/env python3
"""
Why does an order (GC2D) need more steps than the best library plan allows? For each task, the best
plan (fewest deordered steps under its own optimal order) is deordered (deorder.py); every direct
precedence edge x -> y (x must come before y) that the order inverts (y before x) forces a step
boundary. Each inverted edge is classified:

  chains    both on GC2 chains and connected by chain pairs (same chain component) / both on chains
            of different components / x on a chain, y leftover / x leftover, y on a chain / both leftover
  layers    relaxed layer (delete-relaxed reachability, as GC2 uses for leftovers) of y < x, = x, > x
  kind      in the factor of the edge: x moves it and y moves it ("move-move"), or y only has a
            precondition there ("move-read"), or x only reads and y moves ("read-move")
  repeat    x or y occurs more than once in the plan

Usage: diagnose_inversions.py DATASET TASKS [--order gc2d|DIR] [--jsonl OUT]
"""
import argparse, collections, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "fts_dumps"))
from deorder import horizon
from fts_lib import read_fts


def relaxed_layers(fts):
    reached = [{fts.init[f]} for f in range(fts.F)]
    layer = {}
    rel = collections.defaultdict(list)
    for f in range(fts.F):
        for l in fts.trans[f]:
            rel[l].append(f)
    k = 0
    while True:
        new = []
        for l in range(fts.L):
            if l in layer:
                continue
            if all(any(s in reached[f] for s, _ in fts.trans[f][l]) for f in rel.get(l, ())):
                new.append(l)
        for l in new:
            layer[l] = k
        grew = False
        for l in layer:
            for f in rel.get(l, ()):
                for s, t in fts.trans[f][l]:
                    if s in reached[f] and t not in reached[f]:
                        reached[f].add(t); grew = True
        if new:
            k += 1
        if not new and not grew:
            return layer


def deorder_edges(fts, plan):
    """direct precedence edges (i, j, factor, kind) of the per-factor deordering"""
    def kind(f, l):
        tr = fts.trans[f].get(l)
        if not tr:
            return 0
        if any(s != t for s, t in tr):
            return 2
        return 1 if len({s for s, _ in tr}) < fts.size[f] else 0
    rel = collections.defaultdict(list)
    for f in range(fts.F):
        for l in fts.trans[f]:
            rel[l].append(f)
    edges = []
    last_mover, readers = {}, collections.defaultdict(list)
    for j, l in enumerate(plan):
        for f in rel.get(l, ()):
            k = kind(f, l)
            if k == 0:
                continue
            if f in last_mover:
                i = last_mover[f]
                edges.append((i, j, f, "move-move" if k == 2 else "move-read"))
            if k == 2:
                for i in readers[f]:
                    edges.append((i, j, f, "read-move"))
                last_mover[f] = j; readers[f] = []
            else:
                readers[f].append(j)
    return edges


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks")
    ap.add_argument("--order", default="gc2d")
    ap.add_argument("--jsonl")
    a = ap.parse_args()
    out = open(a.jsonl, "w") if a.jsonl else None
    tot = collections.Counter()
    dom = collections.defaultdict(collections.Counter)
    for t in [l.strip() for l in open(a.tasks) if l.strip()]:
        td = f"{a.dataset}/{t}"
        f_order = f"{td}/gc2d_order.txt" if a.order == "gc2d" else f"{a.order}/{t.lower()}.txt"
        if not (os.path.exists(f_order) and os.path.exists(f"{td}/gc2d_hints.txt") and os.path.exists(f"{td}/orders.jsonl")):
            continue
        order = [int(x) for x in open(f_order).read().split()]
        pos = {l: i for i, l in enumerate(order)}
        plans = [json.loads(l) for l in open(f"{td}/plans.jsonl")]
        plans = [p for p in plans if p["valid"]]
        ords = [json.loads(l) for l in open(f"{td}/orders.jsonl")]
        fts = read_fts(f"{td}/fts.txt.gz")
        # best plan: fewest deordered steps under its own optimal order (ties: shorter)
        best = None
        h_ord_best = None
        for p, o in zip(plans[:40], ords[:40]):
            if len(p["sequence"]) > 3000:
                continue
            seq = p["sequence"]
            es = deorder_edges(fts, seq)
            preds = [set() for _ in seq]
            for i, j, _, _ in es:
                preds[j].add(i)
            last = {}
            for j, l in enumerate(seq):
                if l in last:
                    preds[j].add(last[l])
                last[l] = j
            full = o["order"] + [l for l in order if l not in set(o["order"])]
            h_opt = horizon(full, seq, preds)
            h_o = horizon(order, seq, preds)
            h_ord_best = h_o if h_ord_best is None else min(h_ord_best, h_o)
            key = (h_opt, len(seq))
            if best is None or key < best[0]:
                best = (key, seq, es, preds, h_opt)
        if best is None:
            continue
        _, seq, es, preds, h_opt = best
        h_ord = h_ord_best                      # the order's best over all plans
        if h_ord <= h_opt:
            continue
        # the inversions are those of the best plan (the one the order would have to admit)
        hints = [tuple(map(int, h.split(">"))) for h in open(f"{td}/gc2d_hints.txt").read().split()]
        comp = {}
        def find(x):
            while comp.get(x, x) != x:
                x = comp[x]
            return x
        for x, y in hints:
            comp.setdefault(x, x); comp.setdefault(y, y)
            rx, ry = find(x), find(y)
            if rx != ry:
                comp[rx] = ry
        chain = set(comp)
        layer = relaxed_layers(fts)
        count = collections.Counter(seq)
        c = collections.Counter()
        c["tasks"] = 1; c["steps_order"] = h_ord; c["steps_opt"] = h_opt
        for i, j, f, kind in es:
            x, y = seq[i], seq[j]
            if x == y or pos[y] > pos[x]:
                continue
            c["inverted"] += 1
            if x in chain and y in chain:
                w = "chain-chain(same)" if find(x) == find(y) else "chain-chain(other)"
            else:
                w = ("chain" if x in chain else "leftover") + "-" + ("chain" if y in chain else "leftover")
            lx, ly = layer.get(x, 1 << 20), layer.get(y, 1 << 20)
            c["where:" + w] += 1
            c["layer:" + ("y<x" if ly < lx else "y=x" if ly == lx else "y>x")] += 1
            c["kind:" + kind] += 1
            c["repeat:" + ("yes" if count[x] > 1 or count[y] > 1 else "no")] += 1
        tot.update(c)
        dom[t.split("__")[0]].update(c)
        if out:
            out.write(json.dumps(dict(task=t, **c)) + "\n")
    print("TOTAL", json.dumps(dict(sorted(tot.items()))))
    for d in sorted(dom, key=lambda d: -(dom[d]["steps_order"] - dom[d]["steps_opt"])):
        v = dom[d]
        print(d, v["tasks"], v["steps_order"], v["steps_opt"], v["inverted"],
              {k.split(":", 1)[1]: v[k] for k in sorted(v) if k.startswith("where:")},
              {k.split(":", 1)[1]: v[k] for k in sorted(v) if k.startswith("layer:")})


if __name__ == "__main__":
    main()
