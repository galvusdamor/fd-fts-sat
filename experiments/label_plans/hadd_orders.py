#!/usr/bin/env python3
"""Relaxed orders from the planner: label_order_relaxed(hadd=true) (h^add of each label's precondition, unit costs) and,
for checking, the default layers. Writes OUT/<name>/<task lower-case>.txt and OUT/<name>.jsonl (task, ok, time).
With --check, also recomputes h^add in Python from the dump and checks that the planner order sorts by it.
Usage: hadd_orders.py DATASET TASKS OUT --downward BIN --dummy-sas SAS --workdir DIR [--names relaxed_hadd relaxed]
       [--check] [--jobs 4] [--cpus 0,1,2,3]"""
import argparse, gzip, json, os, shutil, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "fts_dumps"))
from baseline_orders import planner_order
from fts_lib import read_fts
FINDER = {"relaxed_hadd": "label_order_relaxed(hadd=true)", "relaxed": "label_order_relaxed()"}
INF = float("inf")

def hadd_py(fts):
    cost = [[INF] * fts.size[f] for f in range(fts.F)]
    for f in range(fts.F): cost[f][fts.init[f]] = 0
    lab = [INF] * fts.L
    while True:
        part = [[0] * fts.F for _ in range(fts.L)]
        for l in range(fts.L):
            s = 0
            for f in range(fts.F):
                tr = fts.trans[f].get(l)
                b = 0 if tr is None else min((cost[f][a] for a, _ in tr), default=INF)
                part[l][f] = b; s += b
            lab[l] = s
        ch = False
        for l in range(fts.L):
            if lab[l] == INF: continue
            for f in range(fts.F):
                for a, b in fts.trans[f].get(l, ()):
                    c = 1 + cost[f][a] + lab[l] - part[l][f]
                    if c < cost[f][b]: cost[f][b] = c; ch = True
        if not ch: return lab

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks"); ap.add_argument("out")
    ap.add_argument("--downward", required=True); ap.add_argument("--dummy-sas", required=True); ap.add_argument("--workdir", required=True)
    ap.add_argument("--names", nargs="+", default=["relaxed_hadd"]); ap.add_argument("--check", action="store_true")
    ap.add_argument("--cpus", default="0,1,2,3")
    a = ap.parse_args()
    tasks = [l.strip() for l in open(a.tasks) if l.strip()]
    free = [int(x) for x in a.cpus.split(",")]; lock = threading.Lock()
    for n in a.names: os.makedirs(f"{a.out}/{n}", exist_ok=True)
    def one(job):
        t, n = job
        of = f"{a.out}/{n}/{t.lower()}.txt"
        if os.path.exists(of): return None
        with lock: cpu = free.pop()
        try:
            wd = f"{a.workdir}/{n}_{cpu}".lower(); os.makedirs(wd, exist_ok=True)
            f = f"{wd}/t.fts"
            with gzip.open(f"{a.dataset}/{t}/fts.txt.gz", "rb") as s, open(f, "wb") as d: shutil.copyfileobj(s, d)
            class A: pass
            aa = A(); aa.downward = ["taskset", "-c", str(cpu), a.downward]; aa.dummy_sas = a.dummy_sas
            t0 = time.time()
            order = planner_order_cpu(aa, f, FINDER[n], wd)
            rec = dict(task=t, order=n, ok=order is not None, time=round(time.time() - t0, 2))
            if order is not None:
                open(of, "w").write("\n".join(map(str, order)) + "\n")
                if a.check and n == "relaxed_hadd":
                    c = hadd_py(read_fts(f"{a.dataset}/{t}/fts.txt.gz"))
                    rec["check"] = all(c[x] <= c[y] for x, y in zip(order, order[1:])) and sorted(order) == list(range(len(c)))
            return rec
        finally:
            with lock: free.append(cpu)
    def planner_order_cpu(aa, f, finder, wd):
        import baseline_orders as bo
        class B: pass
        b = B(); b.downward = aa.downward[-1]; b.dummy_sas = aa.dummy_sas
        return bo.planner_order(b, f, finder, wd)
    jobs = [(t, n) for n in a.names for t in tasks]
    with ThreadPoolExecutor(len(free)) as ex, open(f"{a.out}/orders.jsonl", "a") as log:
        for r in ex.map(one, jobs):
            if r: log.write(json.dumps(r) + "\n"); log.flush()
main()
