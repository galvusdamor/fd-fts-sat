#!/usr/bin/env python3
"""
Sequential goal chains: per-goal abstract plans that continue where the previous one ended.

GC2's chains all start in the initial state, so goals sharing a resource (one truck, one board) get
chains that contradict each other. Here the goals are served one after another: from the current
state (one state per factor, initially the initial state), every open goal factor g gets a
shortest abstract plan in the product of g and its strongest causal ancestors (depth <= 2, product
<= --max-states states); the shortest one is appended, the factors of its product take its end
state, and the other factors replay its labels where they are applicable. A goal undone by a later
chain is reopened (at most --rounds passes). The concatenation is used as plan-shaped evidence
(plan_orders.py --evidence): never a guaranteed plan, since factors outside a product are not
constrained.

Output OUT/<task>.txt (label ids, '; ...' header), OUT/seq_chains.jsonl.
Usage: seq_chains.py DATASET TASKS OUT [--max-states 20000] [--time-limit 30]
"""
import argparse, collections, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "fts_dumps"))
from fts_lib import read_fts


class Task:
    def __init__(self, fts):
        self.fts = fts
        F = fts.F
        self.succ = [collections.defaultdict(lambda: collections.defaultdict(list)) for _ in range(F)]
        self.pre = [set() for _ in range(F)]       # labels with a precondition on f
        self.mov = [set() for _ in range(F)]       # labels moving f
        for f in range(F):
            for l, tr in fts.trans[f].items():
                for s, t in tr:
                    self.succ[f][l][s].append(t)
                    if s != t:
                        self.mov[f].add(l)
                if len({s for s, _ in tr}) < fts.size[f]:
                    self.pre[f].add(l)
        self.goals = [f for f in range(F) if fts.goals[f] and len(fts.goals[f]) < fts.size[f]]

    def parents(self, f):
        """causal parents of f, strongest first: factors the labels moving f have preconditions on"""
        c = collections.Counter()
        for g in range(self.fts.F):
            if g != f:
                c[g] = len(self.mov[f] & self.pre[g])
        return [g for g, n in c.most_common() if n > 0]

    def product_factors(self, g, max_states):
        fac = [g]
        size = self.fts.size[g]
        level = [g]
        for _ in range(2):
            nxt = []
            for f in level:
                for p in self.parents(f):
                    if p not in fac and size * self.fts.size[p] <= max_states:
                        fac.append(p); size *= self.fts.size[p]; nxt.append(p)
            level = nxt
        return fac

    def bfs(self, fac, start, goal_factor, max_states, deadline):
        """shortest label path in the product of fac from start into goal_factor's goal"""
        fts = self.fts
        labels = sorted(set().union(*(self.mov[f] for f in fac)))
        gi = fac.index(goal_factor)
        goal = fts.goals[goal_factor]
        start = tuple(start[f] for f in fac)
        if start[gi] in goal:
            return [], start
        parent = {start: None}
        q = collections.deque([start])
        while q:
            if time.time() > deadline or len(parent) > max_states:
                return None, None
            st = q.popleft()
            for l in labels:
                nxt = [()]
                for f, s in zip(fac, st):
                    if l not in fts.trans[f]:
                        nxt = [x + (s,) for x in nxt]
                    else:
                        ts = self.succ[f][l].get(s)
                        if not ts:
                            nxt = None; break
                        nxt = [x + (t,) for x in nxt for t in ts]
                if not nxt:
                    continue
                for n in nxt:
                    if n not in parent:
                        parent[n] = (st, l)
                        if n[gi] in goal:
                            path = []
                            v = n
                            while parent[v] is not None:
                                v, lab = parent[v]
                                path.append(lab)
                            return path[::-1], n
                        q.append(n)
        return None, None


def run(T, a):
    fts = T.fts
    t0 = time.time()
    deadline = t0 + a.time_limit
    state = list(fts.init)
    seq = []
    served = 0
    fac_cache = {}
    for _ in range(a.rounds * max(1, len(T.goals))):
        open_goals = [g for g in T.goals if state[g] not in fts.goals[g]]
        if not open_goals or time.time() > deadline:
            break
        best = None
        for g in open_goals:
            fac = fac_cache.setdefault(g, T.product_factors(g, a.max_states))
            path, end = T.bfs(fac, state, g, a.max_states, deadline)
            if path is not None and (best is None or len(path) < len(best[0])):
                best = (path, end, fac)
        if best is None:
            break
        path, end, fac = best
        for f, s in zip(fac, end):
            state[f] = s
        inside = set(fac)
        for l in path:                       # replay on the other factors where applicable
            for f in range(fts.F):
                if f in inside or l not in fts.trans[f]:
                    continue
                ts = T.succ[f][l].get(state[f])
                if ts:
                    state[f] = ts[0]
        seq.extend(path)
        served += 1
    open_goals = [g for g in T.goals if state[g] not in fts.goals[g]]
    return seq, dict(served=served, open_goals=len(open_goals), goals=len(T.goals),
                     time=round(time.time() - t0, 2))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks"); ap.add_argument("out")
    ap.add_argument("--max-states", type=int, default=20000)
    ap.add_argument("--time-limit", type=float, default=30)
    ap.add_argument("--rounds", type=int, default=2)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    log = open(f"{a.out}/seq_chains.jsonl", "a")
    for t in [l.strip() for l in open(a.tasks) if l.strip()]:
        if os.path.exists(f"{a.out}/{t}.txt"):
            continue
        T = Task(read_fts(f"{a.dataset}/{t}/fts.txt.gz"))
        seq, rec = run(T, a)
        rec = dict(task=t, length=len(seq), **rec)
        open(f"{a.out}/{t}.txt", "w").write(f"; seq {json.dumps(rec)}\n" + "".join(f"{l}\n" for l in seq))
        log.write(json.dumps(rec) + "\n"); log.flush()


if __name__ == "__main__":
    main()
