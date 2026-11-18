#!/usr/bin/env python3
"""
Label orders from several partial plans at once: the paths to all lowest-h nodes of a time-limited
FF search (frontier_run.py's <task>.plateau; a solved run's plan counts as the only path).

  1. distinct paths, at most --max-paths (the longest first: more evidence per path)
  2. aggregate: weighted arc graph over all their consecutive pairs (weight = number of paths with
     the pair), minimum feedback arc set per strongly connected component (merged_orders.merged:
     exact up to --exact-max labels, ties and placement by GC2D)
  3. refine: sifting that minimises the sum over the paths of their deordered horizon (deorder.py)
  4. other labels keep GC2D's slots; the order is used only if the paths' summed horizon under it is
     at most 1/--ratio of theirs under GC2D (else GC2D) -- the same rule as for single plans

Writes OUTDIR/plateau/<task lower>.txt and OUTDIR/plateau.jsonl.
Usage: plateau_orders.py DATASET TASKS FRONTIER OUTDIR --kissat BIN --workdir DIR [--ratio 2.5]
"""
import argparse, json, os, sys, tempfile, time, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "fts_dumps"))
from deorder import deorder, horizon
from fts_lib import read_fts
from merged_orders import merged


def read_paths(frontier, t):
    p = f"{frontier}/{t}.plateau"
    paths, cur = [], None
    if os.path.exists(p):
        for line in open(p):
            if line.startswith("; path"):
                cur = []; paths.append(cur)
            elif not line.startswith(";") and line.strip() and cur is not None:
                cur.append(int(line))
    f = f"{frontier}/{t}.txt"
    if os.path.exists(f) and open(f).readline().startswith("; plan"):
        paths = [[int(l) for l in open(f) if l.strip() and not l.startswith(";")]]
    out, seen = [], set()
    for q in paths:
        if len(q) >= 2 and tuple(q) not in seen:
            seen.add(tuple(q)); out.append(q)
    return out


def total(order, paths, preds):
    return sum(horizon(order, p, pr) for p, pr in zip(paths, preds))


def sift(order, labels, paths, preds, deadline):
    best = total(order, paths, preds)
    improved = True
    while improved and time.time() < deadline:
        improved = False
        for l in labels:
            if time.time() >= deadline:
                break
            rest = [x for x in order if x != l]
            cand = None
            for p in range(len(rest) + 1):
                if time.time() >= deadline:
                    break
                o = rest[:p] + [l] + rest[p:]
                c = total(o, paths, preds)
                if c < best:
                    best, cand = c, o
            if cand is not None:
                order, improved = cand, True
    return order, best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks"); ap.add_argument("frontier"); ap.add_argument("outdir")
    ap.add_argument("--kissat", required=True); ap.add_argument("--workdir", required=True)
    ap.add_argument("--max-paths", type=int, default=50)
    ap.add_argument("--ratio", type=float, default=2.5)
    ap.add_argument("--time-limit", type=float, default=20)
    ap.add_argument("--exact-max", type=int, default=80)
    ap.add_argument("--sift-paths", type=int, default=15, help="paths the sifting evaluates (longest first)")
    a = ap.parse_args()
    os.makedirs(f"{a.outdir}/plateau", exist_ok=True)
    log = open(f"{a.outdir}/plateau.jsonl", "a")
    for t in [l.strip() for l in open(a.tasks) if l.strip()]:
        td = f"{a.dataset}/{t}"
        if os.path.exists(f"{a.outdir}/plateau/{t.lower()}.txt"):
            continue
        gc2 = [int(x) for x in open(f"{td}/gc2d_order.txt").read().split()]
        paths = sorted(read_paths(a.frontier, t), key=len, reverse=True)[:a.max_paths]
        rec = {"task": t, "paths": len(paths)}
        order = gc2
        if paths:
            fts = read_fts(f"{td}/fts.txt.gz")
            preds = [deorder(fts, p) for p in paths]
            arcs = {}
            for p in paths:
                for x, y in set(zip(p, p[1:])):
                    if x != y:
                        arcs[(x, y)] = arcs.get((x, y), 0) + 1
            t0 = time.time()
            with tempfile.TemporaryDirectory(dir=a.workdir) as wd:
                agg, proven = merged(gc2, arcs, types.SimpleNamespace(
                    time_limit=a.time_limit, exact_max=a.exact_max, kissat=a.kissat), wd) if arcs else (gc2, True)
            labels = sorted({l for p in paths for l in p}, key={l: i for i, l in enumerate(agg)}.get)
            k = a.sift_paths
            refined, _ = sift(agg, labels, paths[:k], preds[:k], time.time() + a.time_limit)
            h = total(refined, paths, preds)
            h_gc2 = total(gc2, paths, preds)
            rec.update(h_paths=h, h_paths_gc2d=h_gc2, h_paths_agg=total(agg, paths, preds),
                       chosen=a.ratio * h <= h_gc2, time=round(time.time() - t0, 2), proven=proven)
            if rec["chosen"]:
                order = refined
        open(f"{a.outdir}/plateau/{t.lower()}.txt", "w").write("\n".join(map(str, order)) + "\n")
        log.write(json.dumps(rec) + "\n"); log.flush()


if __name__ == "__main__":
    main()
