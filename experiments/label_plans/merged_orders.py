#!/usr/bin/env python3
"""
Prototype label orders from GC2D's chain pairs and plan evidence, written as order files for
label_order_file (lower-case paths). Arc weights:

  chain pairs (gc2d_hints.txt)          --chain-weight each
  consecutive pairs of the FF plan      --plan-weight per occurrence

The order of the labels touched by an arc is a minimum-weight feedback arc set (per strongly
connected component, exact up to --exact-max labels, else first-occurrence + sifting; same code as
optimal_orders.py); the components are placed in topological order, ties by GC2D position. Labels
without arcs keep GC2D's relative order: the arc labels are written into the GC2D positions of
the arc labels ("slots").

Usage: merged_orders.py DATASET TASKS OUTDIR --name NAME [--chain-weight 1] [--plan-weight 1] ...
"""
import argparse, json, os, sys, tempfile, time, types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from optimal_orders import sccs, sift, arc_cost, exact_component


def ff_plan(td):
    for line in open(f"{td}/plans.jsonl"):
        r = json.loads(line)
        if r["valid"] and any(s["kind"] == "ff_labels" for s in r["sources"]):
            return r["sequence"]
    return None


def merged(gc2, arcs, a, workdir):
    gpos = {l: i for i, l in enumerate(gc2)}
    nodes = sorted({x for e in arcs for x in e}, key=gpos.get)
    succ = {}
    for (x, y) in arcs:
        succ.setdefault(x, []).append(y)
    comps = sccs(nodes, succ)[::-1]
    # topological order of the components (Tarjan's reverse), ties broken by GC2D position:
    # Kahn over the condensation with a priority on the smallest GC2D position
    comp_of = {x: i for i, c in enumerate(comps) for x in c}
    indeg = [0] * len(comps)
    cs = {}
    for (x, y) in arcs:
        cx, cy = comp_of[x], comp_of[y]
        if cx != cy and (cx, cy) not in cs:
            cs[(cx, cy)] = 1; indeg[cy] += 1
    out = {}
    for (cx, cy) in cs:
        out.setdefault(cx, []).append(cy)
    import heapq
    key = [min(gpos[x] for x in c) for c in comps]
    heap = [(key[i], i) for i in range(len(comps)) if indeg[i] == 0]
    heapq.heapify(heap)
    order, proven = [], True
    deadline = time.time() + a.time_limit
    while heap:
        _, i = heapq.heappop(heap)
        comp = comps[i]
        if len(comp) > 1:
            cset = set(comp)
            carcs = {e: w for e, w in arcs.items() if e[0] in cset and e[1] in cset}
            start = sift(sorted(comp, key=gpos.get), carcs)
            ub = arc_cost(start, carcs)
            # the exact MaxSAT expands every weight into literals: only for small total weight
            if ub > 0 and len(comp) <= a.exact_max and sum(carcs.values()) <= getattr(a, "exact_weight_cap", 500):
                start, ub, p = exact_component(start, carcs, ub, a.kissat, deadline, workdir)
                proven = proven and p
            elif ub > 0:
                proven = False
            order.extend(start)
        else:
            order.extend(comp)
        for j in out.get(i, ()):
            indeg[j] -= 1
            if indeg[j] == 0:
                heapq.heappush(heap, (key[j], j))
    placed = set(order)
    it = iter(order)
    full = [next(it) if l in placed else l for l in gc2]
    return full, proven


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks"); ap.add_argument("outdir")
    ap.add_argument("--name", required=True)
    ap.add_argument("--chain-weight", type=int, default=1)
    ap.add_argument("--plan-weight", type=int, default=1)
    ap.add_argument("--exact-max", type=int, default=150)
    ap.add_argument("--time-limit", type=float, default=30)
    ap.add_argument("--kissat", default=os.environ.get("KISSAT", "kissat"))
    ap.add_argument("--workdir", required=True)
    a = ap.parse_args()
    os.makedirs(f"{a.outdir}/{a.name}", exist_ok=True)
    for t in [l.strip() for l in open(a.tasks) if l.strip()]:
        td = f"{a.dataset}/{t}"
        gc2 = [int(x) for x in open(f"{td}/gc2d_order.txt").read().split()]
        arcs = {}
        if a.chain_weight:
            for h in open(f"{td}/gc2d_hints.txt").read().split():
                x, y = map(int, h.split(">"))
                if x != y:
                    arcs[(x, y)] = arcs.get((x, y), 0) + a.chain_weight
        plan = ff_plan(td) if a.plan_weight else None
        if plan:
            for x, y in zip(plan, plan[1:]):
                if x != y:
                    arcs[(x, y)] = arcs.get((x, y), 0) + a.plan_weight
        t0 = time.time()
        with tempfile.TemporaryDirectory(dir=a.workdir) as wd:
            order, proven = merged(gc2, arcs, a, wd) if arcs else (gc2, True)
        assert sorted(order) == sorted(gc2)
        open(f"{a.outdir}/{a.name}/{t.lower()}.txt", "w").write("\n".join(map(str, order)) + "\n")
        print(json.dumps(dict(task=t, name=a.name, arcs=len(arcs), plan=plan is not None,
                              proven=proven, time=round(time.time() - t0, 2))), flush=True)


if __name__ == "__main__":
    main()
