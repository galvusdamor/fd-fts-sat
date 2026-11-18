#!/usr/bin/env python3
"""
Leftover placement by reachability from the replayed chain order.

The chain labels (GC2's chain pairs) keep their GC2D order. Replaying that order on every factor as
a set of states (a label maps the set to its successors where it has transitions from it; where it
has none, the set stays -- permissive) gives, before every chain position p, the states each
factor is in at that point. A leftover label l is placed into the gap p minimising

    cost(l, p) = sum over factors f where l has a precondition of
                 the BFS distance in f from the states at p to the states where l is applicable,

i.e. where it is easiest to reach a state in which l can be executed; ties go to the gap closest
to l's GC2D position. Within a gap, leftovers keep their GC2D order.

Usage: reach_placement.py DATASET TASKS OUTDIR [--name reach] [--max-factor 3000]
"""
import argparse, bisect, collections, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "fts_dumps"))
from fts_lib import read_fts

INF = 1 << 30


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks"); ap.add_argument("outdir")
    ap.add_argument("--name", default="reach")
    ap.add_argument("--max-factor", type=int, default=3000, help="larger factors are ignored in the cost")
    ap.add_argument("--base", help="base order DIR/<task lower>.txt (default: the dataset's gc2d_order.txt)")
    ap.add_argument("--hints", help="chain pairs DIR/<task lower>.txt (default: the dataset's gc2d_hints.txt)")
    ap.add_argument("--min-gain", type=int, default=1,
                    help="move a leftover only if its cost at GC2D's gap exceeds the best by at least this")
    ap.add_argument("--replay", choices=["chain", "all"], default="chain",
                    help="all: the snapshots replay the whole base order (leftovers at their base "
                         "positions too), taken before every chain label")
    ap.add_argument("--direction", choices=["any", "later"], default="any",
                    help="later: a leftover only moves to GC2D's gap or a later one")
    a = ap.parse_args()
    os.makedirs(f"{a.outdir}/{a.name}", exist_ok=True)
    for t in [l.strip() for l in open(a.tasks) if l.strip()]:
        td = f"{a.dataset}/{t}"
        out = f"{a.outdir}/{a.name}/{t.lower()}.txt"
        bf = f"{a.base}/{t.lower()}.txt" if a.base else f"{td}/gc2d_order.txt"
        hf = f"{a.hints}/{t.lower()}.txt" if a.hints else f"{td}/gc2d_hints.txt"
        if os.path.exists(out) or not os.path.exists(hf) or not os.path.exists(bf):
            continue
        fts = read_fts(f"{td}/fts.txt.gz")
        gc2 = [int(x) for x in open(bf).read().split()]
        gpos = {l: i for i, l in enumerate(gc2)}
        chain = {int(x) for h in open(hf).read().split() for x in h.split(">")}
        corder = [l for l in gc2 if l in chain]
        cpos = [gpos[l] for l in corder]
        if not corder:
            open(out, "w").write("\n".join(map(str, gc2)) + "\n"); continue
        F = fts.F
        succ = [collections.defaultdict(lambda: collections.defaultdict(set)) for _ in range(F)]
        graph = [collections.defaultdict(set) for _ in range(F)]
        pre = collections.defaultdict(dict)       # l -> f -> states where l is applicable (if not all)
        for f in range(F):
            for l, tr in fts.trans[f].items():
                src = set()
                for s, u in tr:
                    succ[f][l][s].add(u); src.add(s)
                    if s != u:
                        graph[f][s].add(u)
                if len(src) < fts.size[f]:
                    pre[l][f] = src
        # replay: state sets before each chain position (and after the last)
        cur = [{fts.init[f]} for f in range(F)]
        snaps = [list(cur)]
        def apply(c, cur):
            nxt = list(cur)
            for f in range(F):
                if c in fts.trans[f]:
                    s2 = set()
                    for s in cur[f]:
                        s2 |= succ[f][c].get(s, set())
                    if s2:
                        nxt[f] = s2
            return nxt
        if a.replay == "chain":
            for c in corder:
                cur = apply(c, cur)
                snaps.append(list(cur))
        else:                                   # the whole base order; snapshot right before each chain label
            snaps = []
            for l in gc2:
                if l in chain:
                    snaps.append(list(cur))
                cur = apply(l, cur)
            snaps.append(list(cur))
        assert len(snaps) == len(corder) + 1
        # distances: per factor, multi-source BFS from each distinct snapshot set (cached)
        cache = {}
        def dist(f, S):
            key = (f, frozenset(S))
            if key not in cache:
                d = {s: 0 for s in S}
                q = collections.deque(S)
                while q:
                    v = q.popleft()
                    for w in graph[f].get(v, ()):
                        if w not in d:
                            d[w] = d[v] + 1; q.append(w)
                cache[key] = d
            return cache[key]
        placed = collections.defaultdict(list)     # gap -> leftovers
        for l in gc2:
            if l in chain:
                continue
            fs = [f for f in pre.get(l, {}) if fts.size[f] <= a.max_factor]
            home = bisect.bisect_left(cpos, gpos[l])   # GC2D's gap of l
            best = None
            for p, snap in enumerate(snaps):
                if a.direction == "later" and p < home:
                    continue
                c = 0
                for f in fs:
                    d = dist(f, snap[f])
                    c += min((d.get(s, INF) for s in pre[l][f]), default=INF)
                    if best is not None and c > best[0][0]:
                        break
                key = (c, abs(p - home))
                if best is None or key < best[0]:
                    best = (key, p)
            p_best = best[1]
            if p_best != home and a.min_gain > 1:
                c_home = 0
                for f in fs:
                    d = dist(f, snaps[home][f])
                    c_home += min((d.get(s, INF) for s in pre[l][f]), default=INF)
                if c_home - best[0][0] < a.min_gain:
                    p_best = home
            placed[p_best].append(l)
        order = []
        for p in range(len(corder) + 1):
            order.extend(placed.get(p, ()))
            if p < len(corder):
                order.append(corder[p])
        assert sorted(order) == sorted(gc2)
        open(out, "w").write("\n".join(map(str, order)) + "\n")


if __name__ == "__main__":
    main()
