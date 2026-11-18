#!/usr/bin/env python3
"""
Case study of one task: the inverted precedence edges of the best plan under GC2D, with operator
names (from the label map: the operators a transformed label stands for), the chain pairs that
force the inversion, and the factors involved.

Usage: case_study.py DATASET TASK [--max 15]
"""
import argparse, collections, gzip, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "fts_dumps"))
from deorder import horizon
from diagnose_inversions import deorder_edges, relaxed_layers
from fts_lib import read_fts


def label_names(path):
    steps, names, mode = [], {}, None
    with gzip.open(path, "rt") as f:
        for line in f:
            line = line.rstrip("\n")
            if line.startswith("; step"):
                steps.append({}); mode = "map"; continue
            if line.startswith("; names"):
                mode = "names"; continue
            a, b = line.split(" ", 1)
            if mode == "map":
                steps[-1][int(a)] = int(b)
            else:
                names[int(a)] = b.strip()
    out = collections.defaultdict(list)
    for atomic, name in names.items():
        l = atomic
        for st in steps:
            l = st.get(l, -1)
            if l < 0:
                break
        if l >= 0:
            out[l].append(name)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("task")
    ap.add_argument("--max", type=int, default=15)
    a = ap.parse_args()
    td = f"{a.dataset}/{a.task}"
    fts = read_fts(f"{td}/fts.txt.gz")
    names = label_names(f"{td}/labelmap.txt.gz")
    nm = lambda l: (names[l][0] + (f" (+{len(names[l]) - 1})" if len(names[l]) > 1 else "")) if names.get(l) else f"#{l}"
    order = [int(x) for x in open(f"{td}/gc2d_order.txt").read().split()]
    pos = {l: i for i, l in enumerate(order)}
    hints = [tuple(map(int, h.split(">"))) for h in open(f"{td}/gc2d_hints.txt").read().split()]
    plans = [json.loads(l) for l in open(f"{td}/plans.jsonl")]
    plans = [p for p in plans if p["valid"]]
    ords = [json.loads(l) for l in open(f"{td}/orders.jsonl")]
    best = None
    for p, o in zip(plans[:40], ords[:40]):
        seq = p["sequence"]
        es = deorder_edges(fts, seq)
        preds = [set() for _ in seq]
        for i, j, _, _ in es:
            preds[j].add(i)
        full = o["order"] + [l for l in order if l not in set(o["order"])]
        h = horizon(full, seq, preds)
        if best is None or (h, len(seq)) < best[0]:
            best = ((h, len(seq)), seq, es, preds, p["sources"][0].get("algorithm", p["sources"][0].get("kind")))
    (h_opt, n), seq, es, preds, src = best
    print(f"{a.task}: best plan ({src}) {n} labels, {h_opt} steps under its optimal order, "
          f"{horizon(order, seq, preds)} under GC2D")
    print("plan:", " | ".join(nm(l) for l in seq[:60]), "..." if len(seq) > 60 else "")
    chain_succ = collections.defaultdict(set)
    for x, y in hints:
        chain_succ[x].add(y)
    print(f"GC2D chain pairs ({len(hints)}):")
    for x, y in hints[:40]:
        print(f"   {nm(x)}  >  {nm(y)}")
    layer = relaxed_layers(fts)
    shown = 0
    for i, j, f, kind in es:
        x, y = seq[i], seq[j]
        if x == y or pos[y] > pos[x]:
            continue
        print(f"inverted: plan needs [{i}] {nm(x)} before [{j}] {nm(y)} (factor {f}, {kind}); "
              f"GC2D has y at {pos[y]}, x at {pos[x]}; relaxed layers x {layer.get(x)} y {layer.get(y)}")
        shown += 1
        if shown >= a.max:
            break


if __name__ == "__main__":
    main()
