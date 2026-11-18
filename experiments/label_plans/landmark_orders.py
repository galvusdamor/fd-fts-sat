#!/usr/bin/env python3
"""
Landmark orderings on the FTS as label orders.

Landmarks are (factor, set of states) that every plan reaches, with orderings that hold in every
plan (greedy-necessary in the sense of Hoffmann, Porteous, Sebastia 2004):

  factor landmarks   in factor f, every state that all paths from the initial state to the goal set
                     pass through (dominators); ordered along the paths (by BFS distance)
  backchaining       for a landmark (f, S) not true initially, its achievers are the labels with a
                     transition s -> t, s not in S, t in S. If every achiever has a precondition in
                     factor g, the union X of their source states in g is a landmark (g, X) ordered
                     before (f, S); the dominators of X in g are landmarks ordered before (g, X).
                     (RHW-style; budget --max-landmarks)

Each landmark gets a level (longest path in the ordering graph, cycles condensed); a label's level
is the smallest level of a landmark it achieves. Orders written (OUTDIR/<variant>/<task lower>.txt):

  lm_sort   GC2D stably sorted by level; a label without a level takes the level of the closest
            label before it in GC2D that has one (it stays with its GC2D neighbourhood)
  lm_merge  weighted MFAS: GC2's chain pairs (1000), GC2D's consecutive pairs (5), and for every
            direct landmark ordering A < B the pairs (achiever of A, achiever of B) with weight 10
            (pairs capped by --max-pairs per ordering), solved by merged_orders.merged

Usage: landmark_orders.py DATASET TASKS OUTDIR --kissat BIN --workdir DIR [--variants lm_sort lm_merge]
"""
import argparse, collections, json, os, sys, tempfile, time, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "fts_dumps"))
from fts_lib import read_fts


def factor_graph(fts, f):
    succ = collections.defaultdict(set)
    for l, tr in fts.trans[f].items():
        for s, t in tr:
            if s != t:
                succ[s].add(t)
    return succ


def reach(succ, start, banned=None):
    seen = {start}
    st = [start]
    while st:
        v = st.pop()
        for w in succ.get(v, ()):
            if w not in seen and w != banned:
                seen.add(w); st.append(w)
    return seen


def bfs_dist(succ, start):
    d = {start: 0}
    q = collections.deque([start])
    while q:
        v = q.popleft()
        for w in succ.get(v, ()):
            if w not in d:
                d[w] = d[v] + 1; q.append(w)
    return d


def dominators(succ, init, targets, max_states):
    """states (besides init) every path from init into targets passes through, in path order:
    the immediate-dominator chain of a virtual node behind the targets (Cooper, Harvey, Kennedy)"""
    if init in targets:
        return []
    SINK = object()
    order, seen = [], {init}
    st = [(init, iter(succ.get(init, ())))]
    while st:                                   # iterative DFS postorder
        v, it = st[-1]
        for w in it:
            if w not in seen:
                seen.add(w); st.append((w, iter(succ.get(w, ()))))
                break
        else:
            st.pop(); order.append(v)
    if not (seen & targets) or len(seen) > max_states:
        return []
    order.reverse()                             # reverse postorder
    order.append(SINK)
    num = {v: i for i, v in enumerate(order)}
    preds = collections.defaultdict(list)
    for v in seen:
        for w in succ.get(v, ()):
            preds[w].append(v)
        if v in targets:
            preds[SINK].append(v)
    idom = {init: init}
    def intersect(a, b):
        while a is not b and a != b:
            while num[a] > num[b]:
                a = idom[a]
            while num[b] > num[a]:
                b = idom[b]
        return a
    changed = True
    while changed:
        changed = False
        for v in order[1:]:
            ps = [p for p in preds[v] if p in idom]
            if not ps:
                continue
            new = ps[0]
            for p in ps[1:]:
                new = intersect(p, new)
            if idom.get(v) != new:
                idom[v] = new; changed = True
    chain, v = [], idom.get(SINK)
    while v is not None and v != init:
        chain.append(v); v = idom[v]
    return chain[::-1]


class Landmarks:
    def __init__(self, fts, max_landmarks, max_states):
        self.fts = fts
        self.nodes = []            # (f, frozenset S)
        self.index = {}
        self.edges = set()         # (i, j): node i before node j
        self.graphs = {}
        self.max_landmarks = max_landmarks
        self.max_states = max_states
        # label -> factor -> (sources, has precondition)
        self.pre = collections.defaultdict(dict)
        for f in range(fts.F):
            for l, tr in fts.trans[f].items():
                src = {s for s, _ in tr}
                if len(src) < fts.size[f]:
                    self.pre[l][f] = src
        self.into = collections.defaultdict(list)   # (f, t) -> labels moving into t in f
        for f in range(fts.F):
            for l, tr in fts.trans[f].items():
                for s, t in tr:
                    if s != t:
                        self.into[(f, t)].append((l, s))

    def graph(self, f):
        if f not in self.graphs:
            self.graphs[f] = factor_graph(self.fts, f)
        return self.graphs[f]

    def node(self, f, S):
        k = (f, frozenset(S))
        if k not in self.index:
            if len(self.nodes) >= self.max_landmarks:
                return None
            self.index[k] = len(self.nodes)
            self.nodes.append(k)
            self.todo.append(self.index[k])
        return self.index[k]

    def chain(self, f, targets, before):
        """dominators of targets in f as landmarks, ordered, all before node `before`"""
        prev = None
        for d in dominators(self.graph(f), self.fts.init[f], set(targets), self.max_states):
            if d in targets:
                continue
            i = self.node(f, {d})
            if i is None:
                return
            if prev is not None:
                self.edges.add((prev, i))
            prev = i
        if prev is not None and before is not None:
            self.edges.add((prev, before))

    def achievers(self, i):
        f, S = self.nodes[i]
        out = set()
        for t in S:
            for l, s in self.into.get((f, t), ()):
                if s not in S:
                    out.add(l)
        return out

    def build(self):
        self.todo = []
        fts = self.fts
        for f in range(fts.F):
            G = fts.goals[f]
            if not G or len(G) == fts.size[f] or fts.init[f] in G:
                continue
            g = self.node(f, G)
            if g is None:
                break
            self.chain(f, G, g)
        while self.todo:
            i = self.todo.pop()
            f, S = self.nodes[i]
            if fts.init[f] in S:
                continue
            A = self.achievers(i)
            if not A:
                continue
            for g in range(fts.F):
                if g == f:
                    continue
                X = set()
                for l in A:
                    p = self.pre[l].get(g)
                    if p is None:
                        X = None; break
                    X |= p
                if not X or fts.init[g] in X:
                    continue
                j = self.node(g, X)
                if j is None:
                    return
                self.edges.add((j, i))
                self.chain(g, X, j)

    def levels(self):
        n = len(self.nodes)
        succ = collections.defaultdict(list)
        indeg = [0] * n
        for a, b in self.edges:
            succ[a].append(b); indeg[b] += 1
        lvl = [0] * n
        q = collections.deque(i for i in range(n) if indeg[i] == 0)
        seen = 0
        while q:
            v = q.popleft(); seen += 1
            for w in succ[v]:
                lvl[w] = max(lvl[w], lvl[v] + 1)
                indeg[w] -= 1
                if indeg[w] == 0:
                    q.append(w)
        # nodes on cycles (never reached indegree 0) keep the level of their best predecessor
        return lvl


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks"); ap.add_argument("outdir")
    ap.add_argument("--kissat", required=True); ap.add_argument("--workdir", required=True)
    ap.add_argument("--variants", nargs="+", default=["lm_sort", "lm_merge"])
    ap.add_argument("--max-landmarks", type=int, default=3000)
    ap.add_argument("--max-states", type=int, default=3000)
    ap.add_argument("--max-pairs", type=int, default=400)
    ap.add_argument("--time-limit", type=float, default=15)
    a = ap.parse_args()
    for v in a.variants:
        os.makedirs(f"{a.outdir}/{v}", exist_ok=True)
    log = open(f"{a.outdir}/landmarks.jsonl", "a")
    for t in [l.strip() for l in open(a.tasks) if l.strip()]:
        td = f"{a.dataset}/{t}"
        if all(os.path.exists(f"{a.outdir}/{v}/{t.lower()}.txt") for v in a.variants):
            continue
        t0 = time.time()
        gc2 = [int(x) for x in open(f"{td}/gc2d_order.txt").read().split()]
        fts = read_fts(f"{td}/fts.txt.gz")
        lm = Landmarks(fts, a.max_landmarks, a.max_states)
        lm.build()
        lvl = lm.levels()
        label_lvl = {}
        ach = [lm.achievers(i) for i in range(len(lm.nodes))]
        for i, A in enumerate(ach):
            for l in A:
                label_lvl[l] = min(label_lvl.get(l, 1 << 30), lvl[i])
        rec = dict(task=t, landmarks=len(lm.nodes), orderings=len(lm.edges), labels_with_level=len(label_lvl),
                   max_level=max(lvl) if lvl else 0)
        if "lm_sort" in a.variants:
            key, cur = {}, 0
            for l in gc2:
                if l in label_lvl:
                    cur = label_lvl[l]
                key[l] = cur
            order = sorted(gc2, key=lambda l: key[l])        # stable: GC2D order within a level
            open(f"{a.outdir}/lm_sort/{t.lower()}.txt", "w").write("\n".join(map(str, order)) + "\n")
        if "lm_merge" in a.variants:
            from merged_orders import merged
            arcs = {}
            def add(x, y, w):
                if x != y:
                    arcs[(x, y)] = arcs.get((x, y), 0) + w
            hints = f"{td}/gc2d_hints.txt"
            if os.path.exists(hints):
                for h in open(hints).read().split():
                    x, y = map(int, h.split(">"))
                    add(x, y, 1000)
            for x, y in zip(gc2, gc2[1:]):
                add(x, y, 5)
            for i, j in lm.edges:
                n = 0
                for x in ach[i]:
                    for y in ach[j]:
                        if n >= a.max_pairs:
                            break
                        add(x, y, 10); n += 1
            with tempfile.TemporaryDirectory(dir=a.workdir) as wd:
                order, _ = merged(gc2, arcs, types.SimpleNamespace(time_limit=a.time_limit, exact_max=80,
                                                                   kissat=a.kissat), wd)
            open(f"{a.outdir}/lm_merge/{t.lower()}.txt", "w").write("\n".join(map(str, order)) + "\n")
        rec["time"] = round(time.time() - t0, 2)
        log.write(json.dumps(rec) + "\n"); log.flush()


if __name__ == "__main__":
    main()
