#!/usr/bin/env python3
"""
How much could a block-aware order compact sigma's per-factor exact blocks?

Per factor, the labels relevant there are cut into blocks along the order: a label b joins the
current block unless an earlier member a has a real target where b is applicable (tgt(a) & app(b))
or a self-loop at a real source of b (SL(a) & src(b)) -- the rule of factor_groups_exact. This
script counts the blocks under a given order (default GC2D) and, as an optimistic bound, under the
best arrangement per factor found by first-fit (each label into the first block it is compatible
with, in GC2D order) -- a single global order cannot reach the per-factor optima for all factors.

Usage: block_bound.py DATASET TASKS [--jsonl OUT]
"""
import argparse, collections, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "fts_dumps"))
from fts_lib import read_fts


def roles(fts, f):
    out = {}
    for l, tr in fts.trans[f].items():
        app = {s for s, _ in tr}
        if len(app) == fts.size[f] and all(s == t for s, t in tr):
            continue                       # irrelevant
        tgt = {t for s, t in tr if s != t}
        src = {s for s, t in tr if s != t}
        sl = {s for s, t in tr if s == t}
        out[l] = (app, src, tgt, sl)
    return out


def joins(members, b, R):
    appb, srcb, _, _ = R[b]
    return all(not (R[a][2] & appb) and not (R[a][3] & srcb) for a in members)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks")
    ap.add_argument("--jsonl")
    a = ap.parse_args()
    out = open(a.jsonl, "w") if a.jsonl else None
    tot = collections.Counter()
    for t in [l.strip() for l in open(a.tasks) if l.strip()]:
        td = f"{a.dataset}/{t}"
        fts = read_fts(f"{td}/fts.txt.gz")
        order = [int(x) for x in open(f"{td}/gc2d_order.txt").read().split()]
        c = collections.Counter()
        for f in range(fts.F):
            R = roles(fts, f)
            seq = [l for l in order if l in R]
            c["entries"] += len(seq)
            blocks, cur = 0, []
            for l in seq:                                   # under the order
                if cur and joins(cur, l, R):
                    cur.append(l)
                else:
                    blocks += 1; cur = [l]
            c["blocks_order"] += blocks
            ff = []                                         # first-fit bound
            for l in seq:
                for blk in ff:
                    if joins(blk, l, R):
                        blk.append(l); break
                else:
                    ff.append([l])
            c["blocks_firstfit"] += len(ff)
        tot.update(c)
        if out:
            out.write(json.dumps(dict(task=t, **c)) + "\n")
    print(json.dumps(dict(tot)), "order ratio %.3f, first-fit ratio %.3f" %
          (tot["blocks_order"] / tot["entries"], tot["blocks_firstfit"] / tot["entries"]))


if __name__ == "__main__":
    main()
