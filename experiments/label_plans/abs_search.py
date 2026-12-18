#!/usr/bin/env python3
"""
Variant 2: local search on the abstractions' optimal horizons.

Objective  Phi(<) = sum over chains c of H*_<(Theta|X_c), the fewest steps of any plan of the chain's
abstraction under <, computed exactly by sweeps (chain_lab.Search.sweep_plan, Proposition 2 of the
paper). Moves: a label of a cyclic component of the chain graph is moved to another position within the
span of its component; a move is accepted if Phi decreases. Only chains whose product moves the label
are re-evaluated. Ends after --rounds rounds without improvement or the time limit.

Usage: abs_search.py DATASET TASKS OUT --chains DIR --base DIR [--time-limit 120] [--jobs 4]
"""
import argparse, collections, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "fts_dumps"))
from fts_lib import read_fts
import chain_lab as C


def work(args):
    t, a = args
    out = f"{a.out}/order/{t.lower()}.txt"
    cf = f"{a.chains}/{t.lower()}.json"; bf = f"{a.base}/{t.lower()}.txt"
    if os.path.exists(out) or not (os.path.exists(cf) and os.path.exists(bf)):
        return None
    t0 = time.time(); deadline = t0 + a.time_limit
    chains = json.load(open(cf))
    order = [int(x) for x in open(bf).read().split()]
    fts = read_fts(f"{a.dataset}/{t}/fts.txt.gz"); T = C.Task(fts)
    searches = [C.Search(T, c['factors']) for c in chains]
    uses = collections.defaultdict(list)       # label -> chains whose product it moves
    for j, S in enumerate(searches):
        for l in S.all_labels:
            uses[l].append(j)
    cap = a.max_states
    def h(j, rank):
        r = searches[j].sweep_plan(rank, cap, deadline)
        return r[1] if r is not None else 10 ** 6
    rank = {l: i for i, l in enumerate(order)}
    hs = [h(j, rank) for j in range(len(chains))]
    phi0 = sum(hs)
    # cyclic components of the chain graph
    W = collections.Counter()
    for c in chains:
        p = c['plan']
        for x, y in zip(p, p[1:]):
            if x != y:
                W[(x, y)] += 1
    succ = collections.defaultdict(list)
    for (x, y) in W:
        succ[x].append(y)
    V = sorted({l for c in chains for l in c['plan']})
    comps = [c for c in C.sccs(V, succ) if len(c) > 1]
    moves = 0; tried = 0; improved = True; rounds = 0
    while improved and time.time() < deadline and rounds < a.rounds:
        improved = False; rounds += 1
        for comp in comps:
            for l in sorted(comp):
                if time.time() > deadline:
                    break
                pos = sorted(order.index(x) for x in comp)
                cur = order.index(l)
                for p in pos:
                    if p == cur or time.time() > deadline:
                        continue
                    new = order[:cur] + order[cur + 1:]
                    new.insert(p if p < cur else p, l)
                    nr = {x: i for i, x in enumerate(new)}
                    tried += 1
                    nh = {j: h(j, nr) for j in uses[l]}
                    if sum(nh.values()) < sum(hs[j] for j in uses[l]):
                        order = new
                        for j, v in nh.items():
                            hs[j] = v
                        moves += 1; improved = True
                        cur = order.index(l)
    os.makedirs(f"{a.out}/order", exist_ok=True)
    open(out, "w").write("\n".join(map(str, order)) + "\n")
    return dict(task=t, phi0=phi0, phi=sum(hs), moves=moves, tried=tried, comps=len(comps),
                time=round(time.time() - t0, 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks"); ap.add_argument("out")
    ap.add_argument("--chains", required=True); ap.add_argument("--base", required=True)
    ap.add_argument("--time-limit", type=float, default=120)
    ap.add_argument("--max-states", type=int, default=100000)
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    tasks = [l.strip() for l in open(a.tasks) if l.strip()]
    import multiprocessing as mp
    with mp.Pool(a.jobs, maxtasksperchild=20) as pool, open(f"{a.out}/abs_search.jsonl", "a") as log:
        for r in pool.imap_unordered(work, [(t, a) for t in tasks]):
            if r:
                log.write(json.dumps(r) + "\n"); log.flush()


if __name__ == "__main__":
    main()
