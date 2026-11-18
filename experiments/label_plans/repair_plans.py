#!/usr/bin/env python3
"""
Plan-level CEGAR on the FTS: a label sequence is repaired factor by factor.

A label sequence is a plan iff in every factor it is executable from the initial state (a label the
factor does not mention is a self-loop there; a nondeterministic label may take any of its
transitions) and ends in a goal state of the factor. So it can be checked, and repaired, per factor.

  start    a shortest path of the first goal factor alone (labels as edges)
  check    replay the sequence in each factor as a set of states: the first factor where a label is
           inapplicable or (goal factors) the end misses the goal is the flaw
  repair   minimum-cost edit of the sequence such that it works in that factor: shortest path over
           nodes (position i, state s) with
             keep    label i via one of its transitions s -> t (or s -> s if not mentioned)   cost 0
             delete  label i, s -> s                                     cost 1 + #other factors l touches
             insert  a label l with a transition s -> t in the factor     cost 1 + #other factors l touches
           (Dijkstra; target: end of the sequence in a goal state, any state for non-goal factors)
  clusters if repairing (cluster of) f breaks g after repairing g had broken f, f and g are merged
           and repaired together in their product from then on (CEGAR's refinement step, used
           only where repair alone oscillates), up to --max-product states
  loop     until no factor refutes the sequence (a real plan) or --max-repairs; kept: the version
           with the fewest refuted goal factors, then fewest refuting factors (ties: the later)

Output OUT/<task>.txt: the sequence (label ids) with a header; OUT/repair.jsonl per task.
Usage: repair_plans.py DATASET TASKS OUT [--max-repairs 20] [--max-states 5000] [--time-limit 30]
"""
import argparse, collections, heapq, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "fts_dumps"))
from fts_lib import read_fts


class Task:
    def __init__(self, fts):
        self.fts = fts
        self.trans = []          # f -> l -> s -> [t]
        for f in range(fts.F):
            d = collections.defaultdict(lambda: collections.defaultdict(list))
            for l, tr in fts.trans[f].items():
                for s, t in tr:
                    d[l][s].append(t)
            self.trans.append(d)
        self.touch = collections.Counter()      # l -> number of factors where l is not a pure no-op
        for f in range(fts.F):
            for l, tr in fts.trans[f].items():
                if any(s != t for s, t in tr) or len({s for s, _ in tr}) < fts.size[f]:
                    self.touch[l] += 1
        self.goal_factors = [f for f in range(fts.F) if fts.goals[f] and len(fts.goals[f]) < fts.size[f]]

    def mentions(self, f, l):
        return l in self.trans[f]

    def check(self, f, seq):
        """None if seq works in f, else the position of the flaw (len(seq) = goal missed)"""
        cur = {self.fts.init[f]}
        for i, l in enumerate(seq):
            if not self.mentions(f, l):
                continue
            nxt = set()
            for s in cur:
                nxt.update(self.trans[f][l].get(s, ()))
            if not nxt:
                return i
            cur = nxt
        if f in self.goal_factors and not (cur & self.fts.goals[f]):
            return len(seq)
        return None

    def failing(self, seq):
        return [f for f in range(self.fts.F) if self.check(f, seq) is not None]

    def step(self, cluster, state, l):
        """successor state tuples of `state` (over cluster) under l; [] if inapplicable"""
        options = []
        for f, s in zip(cluster, state):
            if not self.mentions(f, l):
                options.append((s,))
            else:
                ts = self.trans[f][l].get(s)
                if not ts:
                    return []
                options.append(tuple(ts))
        out = [()]
        for o in options:
            out = [x + (t,) for x in out for t in o]
        return out

    def cost(self, l):
        return 1 + max(0, self.touch[l] - 1)

    def repair(self, cluster, seq, max_nodes):
        """minimum-cost edit of seq that works in every factor of cluster (their product);
        None if impossible or beyond max_nodes"""
        fts = self.fts
        n = len(seq)
        goals = [fts.goals[f] if f in self.goal_factors else None for f in cluster]
        labels = sorted({l for f in cluster for l in self.trans[f]})
        start = (0, tuple(fts.init[f] for f in cluster))
        dist = {start: 0}
        prev = {}
        heap = [(0, 0, start)]
        tie = 0
        while heap:
            c, _, node = heapq.heappop(heap)
            if dist.get(node) != c:
                continue
            i, st = node
            if i == n and all(g is None or x in g for g, x in zip(goals, st)):
                edits = []
                while node != start:
                    node, e = prev[node]
                    edits.append(e)
                edits.reverse()
                return [l for kind, l in edits if kind != "del"], c
            if len(dist) > max_nodes:
                return None
            cand = []
            if i < n:
                l = seq[i]
                for t in self.step(cluster, st, l):
                    cand.append(((i + 1, t), 0, ("keep", l)))
                cand.append(((i + 1, st), self.cost(l), ("del", l)))
            for l in labels:
                for t in self.step(cluster, st, l):
                    if t != st:
                        cand.append(((i, t), self.cost(l), ("ins", l)))
            for nb, w, e in cand:
                nc = c + w
                if nc < dist.get(nb, 1 << 60):
                    dist[nb] = nc; prev[nb] = (node, e)
                    tie += 1
                    heapq.heappush(heap, (nc, tie, nb))
        return None


def run(task, a):
    T = task
    if not T.goal_factors:
        return [], dict(status="no_goal")
    t0 = time.time()
    seq = []
    cluster_of = {f: (f,) for f in range(T.fts.F)}     # factor -> its cluster (sorted tuple)
    broke = {}                                         # (f, g): repairing f broke g
    def quality(fail):
        return (sum(1 for f in fail if f in T.goal_factors), len(fail))
    best, best_q = [], quality(T.failing([]))
    repairs = merges = 0
    history = []
    while True:
        fail = T.failing(seq)
        q = quality(fail)
        history.append(len(fail))
        if q <= best_q:
            best, best_q = list(seq), q
        if not fail:
            return seq, dict(status="plan", repairs=repairs, merges=merges, history=history,
                             time=round(time.time() - t0, 2))
        if repairs >= a.max_repairs or time.time() - t0 > a.time_limit:
            break
        gf = [f for f in fail if f in T.goal_factors]
        f = gf[0] if gf else fail[0]
        cluster = cluster_of[f]
        before = set(fail)
        r = T.repair(list(cluster), seq, a.max_nodes)
        repairs += 1
        if r is None:
            break
        seq = r[0]
        after = set(T.failing(seq))
        for g in after - before:                      # factors this repair broke
            if (cluster_of[g], cluster) in broke:     # ... which had broken this cluster before
                merged = tuple(sorted(set(cluster) | set(cluster_of[g])))
                size = 1
                for x in merged:
                    size *= T.fts.size[x]
                if size <= a.max_product:
                    for x in merged:
                        cluster_of[x] = merged
                    merges += 1
            broke[(cluster, cluster_of[g])] = True
    return best, dict(status="partial", repairs=repairs, merges=merges, failing=best_q[1],
                      failing_goals=best_q[0], goal_factors=len(T.goal_factors), factors=T.fts.F,
                      history=history, time=round(time.time() - t0, 2))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks"); ap.add_argument("out")
    ap.add_argument("--max-repairs", type=int, default=20)
    ap.add_argument("--max-nodes", type=int, default=2000000)
    ap.add_argument("--max-product", type=int, default=5000, help="largest cluster product")
    ap.add_argument("--time-limit", type=float, default=30)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    log = open(f"{a.out}/repair.jsonl", "a")
    for t in [l.strip() for l in open(a.tasks) if l.strip()]:
        if os.path.exists(f"{a.out}/{t}.txt"):
            continue
        fts = read_fts(f"{a.dataset}/{t}/fts.txt.gz")
        seq, rec = run(Task(fts), a)
        rec = dict(task=t, length=len(seq), **rec)
        open(f"{a.out}/{t}.txt", "w").write(f"; {rec['status']} {json.dumps(rec)}\n" + "".join(f"{l}\n" for l in seq))
        log.write(json.dumps(rec) + "\n"); log.flush()


if __name__ == "__main__":
    main()
