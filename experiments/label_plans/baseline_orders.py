#!/usr/bin/env python3
"""
Baseline label orders for comparison (OUTDIR/<name>/<task lower>.txt):

  input, input_rev        label ids ascending (= label_order_linear) / descending (label_order_reverse)
  random                  a fixed random permutation (seed --seed)
  disabling, disabling_rev  Rintanen's exists-step order: a disables b if, in some factor, a moves
                          from a state where b is applicable there to one where it is not; then b
                          must come before a. Topological order of the condensation of
                          "b before a" (SCC members by id), ties by label id; and its reverse
  tsort, tsort_rev        Balyo's topological ranking (label_order_tsort), from the planner
  relaxed                 label_order_relaxed, from the planner
  gc1                     goal chains v1 (label_order_goal_chains() defaults), from the planner

Planner orders come from sigma_sat(report_order=true, label_order=X) on the dump (load_fts).
Usage: baseline_orders.py DATASET TASKS OUTDIR --downward BIN --dummy-sas SAS --workdir DIR
"""
import argparse, collections, gzip, heapq, os, random, resource, subprocess, sys, tempfile, threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "fts_dumps"))
from fts_lib import read_fts
from optimal_orders import sccs

PLANNER = {"tsort": "label_order_tsort()", "relaxed": "label_order_relaxed()", "gc1": "label_order_goal_chains()"}


def planner_order(a, fts_file, finder, wd):
    cmd = [a.downward, "--transform", f"load_fts(filename={fts_file})", "--search",
           f"sat(encoder=sigma_sat(report_order=true,label_order={finder}),"
           "length_strategy=one_by_one(maximum_length=1))"]
    with open(a.dummy_sas) as sas:
        p = subprocess.Popen(cmd, stdin=sas, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=wd,
                             preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_AS, (1200 << 20, 1200 << 20)))
        timer = threading.Timer(120, p.kill); timer.start()
        order = None
        try:
            for line in p.stdout:
                if line.startswith("SIGMAORDER"):
                    order = [int(x) for x in line.split()[1:]]
                    break
        finally:
            timer.cancel(); p.kill(); p.wait()
    return order


def disabling_order(fts):
    L = fts.L
    before = collections.defaultdict(set)      # b -> {a}: b before a
    for f in range(fts.F):
        app = collections.defaultdict(set)     # state -> labels with a precondition there, applicable
        cond = set()
        for l, tr in fts.trans[f].items():
            src = {s for s, _ in tr}
            if len(src) < fts.size[f]:
                cond.add(l)
                for s in src:
                    app[s].add(l)
        for a_, tr in fts.trans[f].items():
            for s, t in tr:
                if s != t:
                    for b in app[s] - app[t]:
                        if b != a_:
                            before[b].add(a_)
    nodes = list(range(L))
    comps = sccs(nodes, {b: list(v) for b, v in before.items()})[::-1]
    comp_of = {x: i for i, c in enumerate(comps) for x in c}
    out = collections.defaultdict(set); indeg = [0] * len(comps)
    for b, As in before.items():
        for a_ in As:
            cb, ca = comp_of[b], comp_of[a_]
            if cb != ca and ca not in out[cb]:
                out[cb].add(ca); indeg[ca] += 1
    heap = [(min(comps[i]), i) for i in range(len(comps)) if indeg[i] == 0]
    heapq.heapify(heap); order = []
    while heap:
        _, i = heapq.heappop(heap)
        order.extend(sorted(comps[i]))
        for j in out[i]:
            indeg[j] -= 1
            if indeg[j] == 0:
                heapq.heappush(heap, (min(comps[j]), j))
    return order


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks"); ap.add_argument("outdir")
    ap.add_argument("--downward", required=True); ap.add_argument("--dummy-sas", required=True)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    names = ["input", "input_rev", "random", "disabling", "disabling_rev", "tsort", "tsort_rev", "relaxed", "gc1"]
    for n in names:
        os.makedirs(f"{a.outdir}/{n}", exist_ok=True)
    for t in [l.strip() for l in open(a.tasks) if l.strip()]:
        low = t.lower()
        if os.path.exists(f"{a.outdir}/gc1/{low}.txt"):
            continue
        td = f"{a.dataset}/{t}"
        fts = read_fts(f"{td}/fts.txt.gz")
        o = {"input": list(range(fts.L))}
        o["input_rev"] = o["input"][::-1]
        r = list(range(fts.L)); random.Random(a.seed).shuffle(r); o["random"] = r
        # the disabling graph has up to |L|^2 edges: tasks with many labels get the input order
        o["disabling"] = disabling_order(fts) if fts.L <= 20000 else o["input"]
        o["disabling_rev"] = o["disabling"][::-1]
        with tempfile.TemporaryDirectory(dir=a.workdir) as wd:
            f = f"{wd}/t.fts"
            with gzip.open(f"{td}/fts.txt.gz", "rb") as s, open(f, "wb") as d:
                d.write(s.read())
            for n, finder in PLANNER.items():
                po = planner_order(a, f, finder, wd)
                o[n] = po if po else o["input"]
        o["tsort_rev"] = o["tsort"][::-1]
        for n in names:
            open(f"{a.outdir}/{n}/{low}.txt", "w").write("\n".join(map(str, o[n])) + "\n")


if __name__ == "__main__":
    main()
