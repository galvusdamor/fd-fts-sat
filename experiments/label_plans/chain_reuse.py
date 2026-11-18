#!/usr/bin/env python3
"""
Can label reuse be detected abstractly? Per goal factor, the shortest abstract plan in the product
of the factor and its strongest causal ancestors (depth <= 2, as GC2's chains; seq_chains.Task)
from the initial state; a label occurring k > 1 times in it occurs at least... in this chain. Per
task: number of chains, chains with a repeated label, the largest multiplicity in a chain, and for
comparison the multiplicity in the library plans (min over plans of the largest multiplicity: a
plan needs at least that many steps under any order with each label once).

Usage: chain_reuse.py DATASET TASKS [--jsonl OUT] [--max-states 20000] [--time-limit 20]
"""
import argparse, collections, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "fts_dumps"))
from fts_lib import read_fts
from seq_chains import Task


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks")
    ap.add_argument("--jsonl")
    ap.add_argument("--max-states", type=int, default=20000)
    ap.add_argument("--time-limit", type=float, default=20)
    a = ap.parse_args()
    out = open(a.jsonl, "a") if a.jsonl else None
    done = set()
    if a.jsonl and os.path.exists(a.jsonl):
        done = {json.loads(l)["task"] for l in open(a.jsonl)}
    for t in [l.strip() for l in open(a.tasks) if l.strip()]:
        if t in done:
            continue
        td = f"{a.dataset}/{t}"
        T = Task(read_fts(f"{td}/fts.txt.gz"))
        deadline = time.time() + a.time_limit
        chains = reps = maxmult = 0
        for g in T.goals:
            fac = T.product_factors(g, a.max_states)
            path, _ = T.bfs(fac, list(T.fts.init), g, a.max_states, deadline)
            if path is None:
                continue
            chains += 1
            m = max(collections.Counter(path).values(), default=0)
            reps += m > 1
            maxmult = max(maxmult, m)
        plans = [json.loads(l)["sequence"] for l in open(f"{td}/plans.jsonl") if '"valid": true' in l]
        pm = min((max(collections.Counter(p).values()) for p in plans), default=0)
        rec = dict(task=t, chains=chains, chains_with_repeat=reps, chain_max_mult=maxmult,
                   plan_min_max_mult=pm, goals=len(T.goals))
        if out:
            out.write(json.dumps(rec) + "\n"); out.flush()


if __name__ == "__main__":
    main()
