#!/usr/bin/env python3
"""
GC2D repaired by the SCC precedences of factors that are not strongly connected (factor_scc.py):
the topological order of those precedences that stays closest to GC2D.

Per factor, the precedences are represented by a linear-size gadget instead of all pairs: an entry
and an exit node per SCC A (entry_A -> exit_A), exit_A -> entry_B for every SCC edge A -> B; a label
pinned inside A sits between entry_A and exit_A, a label pinned to crossings A -> B between exit_A
and entry_B. Reachability between labels in the gadget is exactly the pair relation of
factor_scc.py. Kahn's algorithm over all labels and gadget nodes, always taking the ready label with
the smallest GC2D position (gadget nodes as soon as they are ready); if nothing is ready (a cycle
across factors), the waiting label with the smallest GC2D position is released.

Usage: scc_repair.py DATASET TASKS OUTDIR [--name scc] [--base gc2d|DIR]
"""
import argparse, collections, heapq, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "fts_dumps"))
from fts_lib import read_fts
from optimal_orders import sccs


def gadget(fts, f, add_edge, node):
    init = fts.init[f]
    succ = collections.defaultdict(set)
    for l, tr in fts.trans[f].items():
        for s, t in tr:
            if s != t:
                succ[s].add(t)
    seen, st = {init}, [init]
    while st:
        v = st.pop()
        for w in succ.get(v, ()):
            if w not in seen:
                seen.add(w); st.append(w)
    comps = sccs(sorted(seen), {s: [t for t in succ[s] if t in seen] for s in seen})
    if len(comps) < 2:
        return 0
    comp = {s: i for i, c in enumerate(comps) for s in c}
    entry = [node() for _ in comps]
    exit_ = [node() for _ in comps]
    for i in range(len(comps)):
        add_edge(entry[i], exit_[i])
    cedges = {(comp[s], comp[t]) for s in seen for t in succ[s] if t in seen and comp[s] != comp[t]}
    for A, B in cedges:
        add_edge(exit_[A], entry[B])
    pinned = 0
    for l, tr in fts.trans[f].items():
        tr = [(s, t) for s, t in tr if s in seen]
        if not tr:
            continue
        inside = {comp[s] for s, t in tr if comp[s] == comp[t]}
        cross = {(comp[s], comp[t]) for s, t in tr if comp[s] != comp[t]}
        if inside and not cross and len(inside) == 1:
            A = next(iter(inside)); add_edge(entry[A], ("L", l)); add_edge(("L", l), exit_[A]); pinned += 1
        elif cross and not inside and len(cross) == 1:
            A, B = next(iter(cross)); add_edge(exit_[A], ("L", l)); add_edge(("L", l), entry[B]); pinned += 1
    return pinned


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks"); ap.add_argument("outdir")
    ap.add_argument("--name", default="scc")
    ap.add_argument("--base", default="gc2d")
    a = ap.parse_args()
    os.makedirs(f"{a.outdir}/{a.name}", exist_ok=True)
    for t in [l.strip() for l in open(a.tasks) if l.strip()]:
        td = f"{a.dataset}/{t}"
        out = f"{a.outdir}/{a.name}/{t.lower()}.txt"
        if os.path.exists(out):
            continue
        bf = f"{td}/gc2d_order.txt" if a.base == "gc2d" else f"{a.base}/{t.lower()}.txt"
        base = [int(x) for x in open(bf).read().split()]
        pos = {l: i for i, l in enumerate(base)}
        fts = read_fts(f"{td}/fts.txt.gz")
        succ = collections.defaultdict(list)
        indeg = collections.Counter()
        counter = [0]
        def node():
            counter[0] += 1
            return ("G", counter[0])
        def add_edge(x, y):
            succ[x].append(y); indeg[y] += 1
        pinned = sum(gadget(fts, f, add_edge, node) for f in range(fts.F))
        if not pinned:
            open(out, "w").write("\n".join(map(str, base)) + "\n"); continue
        nodes = set(succ) | set(indeg) | {("L", l) for l in base}
        ready_g = [n for n in nodes if n[0] == "G" and indeg[n] == 0]
        heap = [(pos[n[1]], n[1]) for n in nodes if n[0] == "L" and indeg[n] == 0]
        heapq.heapify(heap)
        waiting = {n[1] for n in nodes if n[0] == "L" and indeg[n] > 0}
        done = set()
        order = []
        def release(n):
            for m in succ.get(n, ()):
                indeg[m] -= 1
                if indeg[m] == 0:
                    if m[0] == "G":
                        ready_g.append(m)
                    elif m[1] not in done:
                        waiting.discard(m[1]); heapq.heappush(heap, (pos[m[1]], m[1]))
        while len(order) < len(base):
            while ready_g:
                g = ready_g.pop()
                if g in done:
                    continue
                done.add(g); release(g)
            if heap:
                _, l = heapq.heappop(heap)
                if l in done:
                    continue
            else:                                  # a cycle across factors: release the earliest
                l = min(waiting, key=pos.get)
                waiting.discard(l)
            done.add(l); order.append(l); release(("L", l))
        assert sorted(order) == sorted(base)
        open(out, "w").write("\n".join(map(str, order)) + "\n")


if __name__ == "__main__":
    main()
