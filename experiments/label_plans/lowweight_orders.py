#!/usr/bin/env python3
"""
GC2D with weak plan evidence as tie-breaker: a weighted minimum feedback arc set over

  GC2's chain pairs (gc2d_hints.txt)          weight --chain-weight (dominant)
  GC2D's consecutive pairs                    weight --gc2d-weight (0: off)
  the plateau paths' consecutive pairs        weight round(--plan-weight * share of paths with the pair)

solved by merged_orders.merged (exact per component up to --exact-max labels, else sifting; ties and
the labels without arcs by GC2D). Writes OUTDIR/<name>/<task lower>.txt, OUTDIR/<name>.jsonl.

Usage: lowweight_orders.py DATASET TASKS FRONTIER OUTDIR --name N --kissat BIN --workdir DIR
       [--chain-weight 1000] [--gc2d-weight 0] [--plan-weight 10]
"""
import argparse, json, os, sys, tempfile, time, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from merged_orders import merged
from plateau_orders import read_paths


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks"); ap.add_argument("frontier"); ap.add_argument("outdir")
    ap.add_argument("--name", required=True)
    ap.add_argument("--kissat", required=True); ap.add_argument("--workdir", required=True)
    ap.add_argument("--chain-weight", type=int, default=1000)
    ap.add_argument("--gc2d-weight", type=int, default=0)
    ap.add_argument("--plan-weight", type=float, default=10)
    ap.add_argument("--exact-max", type=int, default=80)
    ap.add_argument("--time-limit", type=float, default=15)
    a = ap.parse_args()
    os.makedirs(f"{a.outdir}/{a.name}", exist_ok=True)
    log = open(f"{a.outdir}/{a.name}.jsonl", "a")
    for t in [l.strip() for l in open(a.tasks) if l.strip()]:
        td = f"{a.dataset}/{t}"
        if os.path.exists(f"{a.outdir}/{a.name}/{t.lower()}.txt"):
            continue
        gc2 = [int(x) for x in open(f"{td}/gc2d_order.txt").read().split()]
        arcs = {}
        def add(x, y, w):
            if x != y and w > 0:
                arcs[(x, y)] = arcs.get((x, y), 0) + w
        for h in open(f"{td}/gc2d_hints.txt").read().split():
            x, y = map(int, h.split(">"))
            add(x, y, a.chain_weight)
        if a.gc2d_weight:
            for x, y in zip(gc2, gc2[1:]):
                add(x, y, a.gc2d_weight)
        paths = read_paths(a.frontier, t)
        share = {}
        for p in paths:
            for e in set(zip(p, p[1:])):
                share[e] = share.get(e, 0) + 1
        for (x, y), n in share.items():
            add(x, y, int(round(a.plan_weight * n / len(paths))))
        t0 = time.time()
        with tempfile.TemporaryDirectory(dir=a.workdir) as wd:
            order, proven = merged(gc2, arcs, types.SimpleNamespace(
                time_limit=a.time_limit, exact_max=a.exact_max, kissat=a.kissat), wd) if arcs else (gc2, True)
        open(f"{a.outdir}/{a.name}/{t.lower()}.txt", "w").write("\n".join(map(str, order)) + "\n")
        log.write(json.dumps(dict(task=t, paths=len(paths), arcs=len(arcs), proven=proven,
                                  changed=order != gc2, time=round(time.time() - t0, 2))) + "\n")
        log.flush()


if __name__ == "__main__":
    main()
