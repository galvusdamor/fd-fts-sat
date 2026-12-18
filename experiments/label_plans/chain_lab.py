#!/usr/bin/env python3
"""
Chain lab: a Python reimplementation of the goal-chain generator (GC2D) as a base for order variants.

  ancestors A_d(roots)        level by level, strength = #labels moving the previous level with a
                              precondition on the factor, ties by index (as label_order_goal_chains)
  abstract plan               BFS in the product of roots + a prefix of A_d, labels moving a product
                              factor, in identifier order; "too big" once more than N non-goal states
                              are generated; prefix by bisection; all goal factors in the product
                              must reach their goals
  chains                      goal chains (depth d within budget B, else depth 1), pair chains
                              (p partners by shared ancestors, budgeted)
  WLO                         per strongly connected component, exact by RC2 (PySAT) up to 150
                              labels, Kahn's algorithm with the chain key over the condensation
  placement                   layer insertion (relaxed layers as in label_order_relaxed) or
                              reachability placement (as reach_placement.py, later-only)

Variants (see VARIANTS) hook into the chain computation, the evidence, the key and the placement.
Usage: chain_lab.py DATASET TASKS OUTDIR --variants v1 v2 ... [--jobs 4] [--time-limit 300]
Writes OUTDIR/<variant>/<task lower>.txt, OUTDIR/<variant>_chains/<task lower>.json, OUTDIR/lab.jsonl.
"""
import argparse, collections, heapq, json, os, sys, time, itertools, bisect

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "fts_dumps"))
from fts_lib import read_fts

INF = 1 << 30


class TooBig(Exception):
    pass


class Task:
    def __init__(self, fts):
        self.fts = fts
        F, L = fts.F, fts.L
        self.F, self.L = F, L
        # per factor: label -> {src: [targets]} for labels listed in the factor (others: no-op)
        self.succ = [dict() for _ in range(F)]
        self.moving = [[] for _ in range(F)]          # labels with a non-self-loop transition
        self.prefac = [[] for _ in range(L)]          # factors a label has a precondition on
        self.app = [dict() for _ in range(F)]         # label -> set of applicable states (if not all)
        for f in range(F):
            for l, tr in fts.trans[f].items():
                d = collections.defaultdict(list)
                mv = False
                for s, t in tr:
                    d[s].append(t)
                    if s != t:
                        mv = True
                self.succ[f][l] = d
                if mv:
                    self.moving[f].append(l)
                if len(d) < fts.size[f]:
                    self.prefac[l].append(f)
                    self.app[f][l] = set(d)
        for f in range(F):
            self.moving[f].sort()
        self.goal_factors = [f for f in range(F) if len(fts.goals[f]) < fts.size[f]]
        self._parents = {}

    def parent_strength(self, level):
        """factors h with #labels moving a factor of `level` that have a precondition on h"""
        st = collections.Counter()
        for a in level:                                # per (frontier factor, label), as in C++
            for l in self.moving[a]:
                for h in self.prefac[l]:
                    st[h] += 1
        return st

    def ancestors(self, roots, depth):
        inn = set(roots)
        anc = []
        frontier = list(roots)
        d = 0
        while (depth < 0 or d < depth) and frontier:
            st = self.parent_strength(frontier)
            level = [h for h in sorted(st) if h not in inn]
            level.sort(key=lambda h: -st[h])           # stable: ties by index
            for h in level:
                inn.add(h); anc.append(h)
            frontier = level
            d += 1
        return anc


class Search:
    """explicit product search over a factor list"""
    def __init__(self, T, factors):
        self.T = T
        self.fac = list(factors)
        fts = T.fts
        labs = set()
        for f in self.fac:
            labs.update(T.moving[f])
        self.labels = sorted(labs)
        k = len(self.fac)
        # per label: list of (i, succ dict) for constrained factors
        self.lt = {}
        for l in self.labels:
            cons = []
            for i, f in enumerate(self.fac):
                d = T.succ[f].get(l)
                if d is not None:
                    # a label listed with only self-loops at every state is a no-op
                    if len(d) == fts.size[f] and all(v == [s] for s, v in d.items()):
                        continue
                    cons.append((i, d))
            self.lt[l] = cons
        # labels acting identically on the product: only the smallest id can be first to generate
        # a state in identifier order, so the others are dropped (they never appear in a plan)
        seen = {}
        keep = []
        self.members = {}
        for l in self.labels:
            sig = tuple((i, tuple(sorted((s, tuple(sorted(ts))) for s, ts in d.items()))) for i, d in self.lt[l])
            if sig in seen:
                self.members[seen[sig]].append(l)
                continue
            seen[sig] = l; keep.append(l); self.members[l] = [l]
        self.rep = {m: r for r, ms in self.members.items() for m in ms}
        self.all_labels = self.labels
        self.labels = keep
        self.lt = {l: self.lt[l] for l in keep}
        # applicability bitmasks: bit b <-> self.labels[b] (increasing id)
        nb = len(self.labels)
        self.allmask = (1 << nb) - 1
        self.notcons = [self.allmask] * k                 # labels unconstrained in factor i
        self.atmask = [collections.defaultdict(int) for _ in range(k)]
        self.det = {}
        for b, l in enumerate(self.labels):
            for i, d in self.lt[l]:
                self.notcons[i] &= ~(1 << b)
                for s in d:
                    self.atmask[i][s] |= 1 << b
            self.det[l] = all(len(ts) == 1 for _, d in self.lt[l] for ts in d.values())
        self.goal_ok = []
        for f in self.fac:
            g = fts.goals[f]
            self.goal_ok.append(None if len(g) == fts.size[f] else g)
        self.init = tuple(fts.init[f] for f in self.fac)

    def is_goal(self, st):
        return all(g is None or s in g for s, g in zip(st, self.goal_ok))

    def successors(self, st, l):
        if self.det[l]:
            r = list(st)
            for i, d in self.lt[l]:
                ts = d.get(st[i])
                if not ts:
                    return []
                r[i] = ts[0]
            return [tuple(r)]
        res = [list(st)]
        for i, d in self.lt[l]:
            ts = d.get(st[i])
            if not ts:
                return []
            if len(ts) == 1:
                for r in res:
                    r[i] = ts[0]
            else:
                res = [r[:i] + [t] + r[i + 1:] for r in res for t in ts]
        return [tuple(r) for r in res]

    def candidates(self, st):
        m = self.allmask
        for i, s in enumerate(st):
            m &= self.atmask[i].get(s, 0) | self.notcons[i]
            if not m:
                return []
        out = []
        labels = self.labels
        while m:
            low = m & -m
            out.append(labels[low.bit_length() - 1])
            m ^= low
        return out

    def bfs(self, max_states, counter, heur=None):
        """shortest plan; heur: per-factor-index dict state->goal distance (A*)"""
        if self.is_goal(self.init):
            return []
        parent = {self.init: None}
        if heur is None:
            q = collections.deque([self.init])
            while q:
                st = q.popleft()
                for l in self.candidates(st):
                    for n in self.successors(st, l):
                        if n in parent:
                            continue
                        parent[n] = (st, l)
                        if self.is_goal(n):
                            counter[0] += len(parent)
                            return self._path(parent, n)
                        if len(parent) > max_states:
                            counter[0] += len(parent)
                            raise TooBig()
                        q.append(n)
            counter[0] += len(parent)
            return None
        # A*: consistent heuristic, tie-break by generation order
        if callable(heur):
            h = heur
        else:
            def h(st):
                m = 0
                for i, s in enumerate(st):
                    hv = heur[i].get(s, INF) if heur[i] is not None else 0
                    if hv > m:
                        m = hv
                return m
        g = {self.init: 0}
        gen = itertools.count()
        pq = [(h(self.init), next(gen), self.init)]
        closed = set()
        while pq:
            fv, _, st = heapq.heappop(pq)
            if st in closed:
                continue
            if self.is_goal(st):
                counter[0] += len(parent)
                return self._path(parent, st)
            closed.add(st)
            for l in self.candidates(st):
                for n in self.successors(st, l):
                    gn = g[st] + 1
                    if n not in g or gn < g[n]:
                        if n not in g:
                            if len(g) >= max_states + 1 and not self.is_goal(n):
                                counter[0] += len(g)
                                raise TooBig()
                        g[n] = gn; parent[n] = (st, l)
                        hn = h(n)
                        if hn >= INF:
                            continue
                        heapq.heappush(pq, (gn + hn, next(gen), n))
        counter[0] += len(parent)
        return None

    def _path(self, parent, n):
        path = []
        while parent[n] is not None:
            n, l = parent[n]
            path.append(l)
        return path[::-1]

    def sweep_plan(self, rank, max_states, deadline=None):
        """plan with the fewest steps under the order `rank` (label -> position): one sweep visits the
        labels in increasing rank and applies each to every state reached so far (including states
        reached earlier in the same sweep). Returns (plan, steps) or None."""
        if self.is_goal(self.init):
            return [], 0
        labels = sorted(self.all_labels, key=lambda l: rank.get(l, INF))
        parent = {self.init: None}
        k = len(self.fac)
        bucket = [collections.defaultdict(list) for _ in range(k)]
        allst = [self.init]
        for i, s in enumerate(self.init):
            bucket[i][s].append(self.init)
        steps = 0
        while True:
            steps += 1
            grew = False
            if deadline and time.time() > deadline:
                return None
            for l in labels:
                cons = self.lt[self.rep[l]]
                if cons:
                    i, d = cons[0]
                    src = [st for s in list(d) for st in list(bucket[i].get(s, ()))]
                else:
                    src = list(allst)
                for st in src:
                    for n in self.successors(st, self.rep[l]):
                        if n in parent:
                            continue
                        parent[n] = (st, l)
                        grew = True
                        if self.is_goal(n):
                            return self._path(parent, n), steps
                        allst.append(n)
                        for j, s in enumerate(n):
                            bucket[j][s].append(n)
                        if len(parent) > max_states:
                            return None
            if not grew:
                return None


def goal_distances(T, f):
    """distance to the goal states of factor f over its non-self-loop transitions (None if no goal)"""
    fts = T.fts
    g = fts.goals[f]
    if len(g) == fts.size[f]:
        return None
    rev = collections.defaultdict(set)
    for l, d in T.succ[f].items():
        for s, ts in d.items():
            for t in ts:
                if s != t:
                    rev[t].add(s)
    dist = {s: 0 for s in g}
    q = collections.deque(g)
    while q:
        v = q.popleft()
        for u in rev[v]:
            if u not in dist:
                dist[u] = dist[v] + 1; q.append(u)
    return dist


def pair_distances(T, f, g, cap=50000):
    """exact goal distances in the product of factors f and g (goal: both factors' goal states),
    over the labels moving f or g; None if the product exceeds cap"""
    fts = T.fts
    if fts.size[f] * fts.size[g] > cap:
        return None
    S = Search(T, [f, g])
    # forward-reachable part, reverse graph
    rev = collections.defaultdict(set)
    seen = {S.init}; q = collections.deque([S.init])
    while q:
        st = q.popleft()
        for l in S.candidates(st):
            for n in S.successors(st, l):
                if n != st:
                    rev[n].add(st)
                if n not in seen:
                    seen.add(n); q.append(n)
    goal = [st for st in seen if S.is_goal(st)]
    dist = {st: 0 for st in goal}
    q = collections.deque(goal)
    while q:
        v = q.popleft()
        for u in rev[v]:
            if u not in dist:
                dist[u] = dist[v] + 1; q.append(u)
    return dist


def pair_heuristic(T, fac, gd, pd):
    """max over single goal factors and over pairs (goal factor, other product factor) of exact
    distances; admissible and consistent (maximum of projections)"""
    fts = T.fts
    singles = []
    pairs = []
    for i, f in enumerate(fac):
        if len(fts.goals[f]) == fts.size[f]:
            continue
        if f not in gd:
            gd[f] = goal_distances(T, f)
        singles.append((i, gd[f]))
        for j, g in enumerate(fac):
            if j == i:
                continue
            key = (f, g)
            if key not in pd:
                pd[key] = pair_distances(T, f, g)
            if pd[key] is not None:
                pairs.append((i, j, pd[key]))
    def h(st):
        m = 0
        for i, d in singles:
            v = d.get(st[i], INF)
            if v > m: m = v
        for i, j, d in pairs:
            v = d.get((st[i], st[j]), INF)
            if v > m: m = v
        return m
    return h


class Chains:
    def __init__(self, T, d=2, N=20000, B=200000, p=2, astar=False, deadline=None, group=2):
        self.T, self.d, self.N, self.B, self.p, self.astar = T, d, N, B, p, astar
        self.group = group
        self.counter = [0]
        self.deadline = deadline
        self.chains = []           # dicts: plan, factors, roots, kind
        self.stats = collections.Counter()
        self._gd = {}
        self._pd = {}

    def heur(self, fac):
        if not self.astar:
            return None
        if self.astar == 'pair':
            return pair_heuristic(self.T, fac, self._gd, self._pd)
        out = []
        for f in fac:
            if f not in self._gd:
                self._gd[f] = goal_distances(self.T, f)
            out.append(self._gd[f])
        return out

    def attempt(self, roots, anc, n):
        fac = list(roots) + anc[:n]
        S = Search(self.T, fac)
        return S.bfs(self.N, self.counter, self.heur(fac)), fac

    def solve(self, roots, depth, budgeted):
        if budgeted and self.counter[0] >= self.B:
            self.stats['skipped_budget'] += 1
            return None
        if self.deadline and time.time() > self.deadline:
            self.stats['deadline'] += 1
            return None
        anc = self.T.ancestors(roots, depth)
        best = None
        try:
            plan, fac = self.attempt(roots, anc, len(anc))
            if plan is None:
                self.stats['no_plan'] += 1
                return None
            return plan, fac
        except TooBig:
            pass
        lo, hi = 0, len(anc) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            self.stats['bisect'] += 1
            try:
                plan, fac = self.attempt(roots, anc, mid)
                if plan is None:
                    break
                best = (plan, fac); lo = mid + 1
            except TooBig:
                hi = mid - 1
        if best is None:
            self.stats['too_big_alone'] += 1
        return best

    def compute(self, pair_select=None, triples=0):
        T = self.T
        for g in T.goal_factors:
            r = None
            if self.d > 1:
                r = self.solve([g], self.d, True)
                if r is None:
                    self.stats['deep_fallbacks'] += 1
            if r is None:
                r = self.solve([g], 1, False)
            if r is None or not r[0]:
                continue
            self.chains.append(dict(plan=r[0], factors=r[1], roots=[g], kind='goal'))
        if self.p > 0:
            goals = T.goal_factors
            anc = {g: set(T.ancestors([g], self.d)) for g in goals}
            done = set()
            pairs = []
            if pair_select is not None:
                pairs = pair_select(self, goals, anc)
            else:
                for i, g in enumerate(goals):
                    partners = []
                    for j, h in enumerate(goals):
                        if j == i:
                            continue
                        sh = len(anc[g] & anc[h])
                        if sh > 0:
                            partners.append((-sh, j))
                    partners.sort()
                    for _, j in partners[:self.p]:
                        key = (min(i, j), max(i, j))
                        if key in done:
                            continue
                        done.add(key)
                        pairs.append([goals[key[0]], goals[key[1]]])
            for roots in pairs:
                r = self.solve(roots, self.d, True)
                if r is None or not r[0]:
                    continue
                self.chains.append(dict(plan=r[0], factors=r[1], roots=roots, kind='pair'))
        return self.chains


# ---------------------------------------------------------------- WLO, key, placement

def sccs(V, succ):
    index = {}; low = {}; st = []; on = set(); out = []; c = [0]
    for root in V:
        if root in index:
            continue
        stack = [(root, iter(succ.get(root, ())))]
        index[root] = low[root] = c[0]; c[0] += 1; st.append(root); on.add(root)
        while stack:
            v, it = stack[-1]
            w = next(it, None)
            if w is None:
                stack.pop()
                if stack:
                    low[stack[-1][0]] = min(low[stack[-1][0]], low[v])
                if low[v] == index[v]:
                    comp = []
                    while True:
                        x = st.pop(); on.discard(x); comp.append(x)
                        if x == v:
                            break
                    out.append(comp)
            elif w not in index:
                index[w] = low[w] = c[0]; c[0] += 1; st.append(w); on.add(w)
                stack.append((w, iter(succ.get(w, ()))))
            elif w in on:
                low[v] = min(low[v], index[w])
    return out


def els_order(comp, W):
    """Eades-Lin-Smyth for large components"""
    rem = set(comp); left = []; right = []
    wout = collections.Counter(); win = collections.Counter()
    for (a, b), w in W.items():
        if a in rem and b in rem:
            wout[a] += w; win[b] += w
    def remove(v):
        rem.discard(v)
        for (a, b), w in W.items():
            if a == v and b in rem: win[b] -= w
            if b == v and a in rem: wout[a] -= w
    while rem:
        ch = True
        while ch:
            ch = False
            for v in sorted(rem):
                if wout[v] == 0:
                    right.append(v); remove(v); ch = True
            for v in sorted(rem):
                if win[v] == 0:
                    left.append(v); remove(v); ch = True
        if rem:
            v = max(sorted(rem), key=lambda v: wout[v] - win[v])
            left.append(v); remove(v)
    return left + right[::-1]


def wlo_component(comp, W, exact_max=150, time_limit=None):
    """optimal order of one component by RC2 (transitivity formulation)"""
    comp = sorted(comp)
    if len(comp) > exact_max:
        return els_order(comp, W), False
    from pysat.formula import WCNF
    from pysat.examples.rc2 import RC2
    n = len(comp); idx = {v: i for i, v in enumerate(comp)}
    var = {}
    k = 0
    for i in range(n):
        for j in range(i + 1, n):
            k += 1; var[(i, j)] = k
    def before(a, b):
        i, j = idx[a], idx[b]
        return var[(i, j)] if i < j else -var[(j, i)]
    w = WCNF()
    for i in range(n):
        for j in range(i + 1, n):
            for h in range(j + 1, n):
                w.append([-var[(i, j)], -var[(j, h)], var[(i, h)]])
                w.append([var[(i, j)], var[(j, h)], -var[(i, h)]])
    for (a, b), wt in W.items():
        if a in idx and b in idx:
            w.append([before(a, b)], weight=wt)
    with RC2(w) as r:
        m = r.compute()
    val = {abs(x): x > 0 for x in m}
    def cmp(a, b):
        if a == b:
            return 0
        x = before(a, b)
        t = val.get(abs(x), False) if x > 0 else not val.get(abs(x), False)
        return -1 if t else 1
    import functools
    return sorted(comp, key=functools.cmp_to_key(cmp)), True


def order_evidence(chains_plans, key, W_extra=None, weights=None):
    """WLO over the evidence, SCCs, Kahn with key. Returns order of V and stats."""
    W = collections.Counter()
    for j, c in enumerate(chains_plans):
        wt = weights[j] if weights else 1
        if not wt:
            continue
        for a, b in zip(c, c[1:]):
            if a != b:
                W[(a, b)] += wt
    if W_extra:
        for e, wt in W_extra.items():
            W[e] += wt
    V = sorted({l for c in chains_plans for l in c} | {l for e in W for l in e})
    succ = collections.defaultdict(list)
    for (a, b) in W:
        succ[a].append(b)
    comps = sccs(V, succ)
    comp_of = {}
    for ci, c in enumerate(comps):
        for v in c:
            comp_of[v] = ci
    inner = []
    st = collections.Counter()
    for c in comps:
        if len(c) == 1:
            inner.append(c)
        else:
            o, exact = wlo_component(c, W)
            inner.append(o); st['cyclic'] += 1; st['largest'] = max(st['largest'], len(c))
    csucc = collections.defaultdict(set); indeg = collections.Counter()
    for (a, b) in W:
        ca, cb = comp_of[a], comp_of[b]
        if ca != cb and cb not in csucc[ca]:
            csucc[ca].add(cb); indeg[cb] += 1
    prio = {ci: min(key.get(v, INF) for v in c) for ci, c in enumerate(comps)}
    ready = [(prio[ci], ci) for ci in range(len(comps)) if indeg[ci] == 0]
    heapq.heapify(ready)
    order = []
    while ready:
        _, ci = heapq.heappop(ready)
        order.extend(inner[ci])
        for cj in csucc[ci]:
            indeg[cj] -= 1
            if indeg[cj] == 0:
                heapq.heappush(ready, (prio[cj], cj))
    cost = sum(w for (a, b), w in W.items() if order.index(b) < order.index(a)) if len(order) < 3000 else -1
    st['wlo_cost'] = cost
    return order, W, st


def chain_key(plans):
    M = max((len(c) for c in plans), default=1)
    key = {}
    for j, c in enumerate(plans):
        for i, l in enumerate(c):
            key.setdefault(l, j * M + i)
    return key


def relaxed_layers(T):
    fts = T.fts
    reached = [{fts.init[f]} for f in range(T.F)]
    layer = [-1] * T.L
    applicable = [False] * T.L
    lay = 0
    while True:
        newly = []
        for l in range(T.L):
            if applicable[l]:
                continue
            ok = True
            for f in T.prefac[l]:
                if not (T.app[f][l] & reached[f]):
                    ok = False; break
            if ok:
                applicable[l] = True; newly.append(l)
        for l in newly:
            layer[l] = lay
        grew = False
        for l in range(T.L):
            if not applicable[l]:
                continue
            for f in range(T.F):
                d = T.succ[f].get(l)
                if d is None:
                    continue
                for s, ts in d.items():
                    if s in reached[f]:
                        for t in ts:
                            if t not in reached[f]:
                                reached[f].add(t); grew = True
        if newly:
            lay += 1
        if not newly and not grew:
            break
    return layer


def layer_insert(T, vorder, layers):
    placed = set(vorder)
    lay = lambda l: INF if layers[l] < 0 else layers[l]
    pending = collections.defaultdict(list)
    for l in sorted(range(T.L), key=lambda l: (lay(l), l)):
        if l not in placed:
            pending[lay(l)].append(l)
    keys = sorted(pending)
    res = []
    ki = 0
    for c in vorder:
        while ki < len(keys) and keys[ki] < lay(c) and keys[ki] != INF:
            res.extend(pending[keys[ki]]); ki += 1
        res.append(c)
    while ki < len(keys):
        res.extend(pending[keys[ki]]); ki += 1
    return res


def reach_place(T, order, chain_labels, max_factor=3000, replay=None):
    """reachability placement (later-only, min_gain 1); chain_labels = V_R"""
    fts = T.fts
    corder = [l for l in order if l in chain_labels]
    if not corder:
        return order
    gpos = {l: i for i, l in enumerate(order)}
    cpos = [gpos[l] for l in corder]
    graph = [collections.defaultdict(set) for _ in range(T.F)]
    for f in range(T.F):
        for l, d in T.succ[f].items():
            for s, ts in d.items():
                for t in ts:
                    if s != t:
                        graph[f][s].add(t)
    cur = [{fts.init[f]} for f in range(T.F)]
    snaps = [list(cur)]
    for c in corder:
        nxt = list(cur)
        for f in range(T.F):
            d = T.succ[f].get(c)
            if d is None:
                continue
            s2 = set()
            for s in cur[f]:
                s2.update(d.get(s, ()))
            if s2:
                nxt[f] = s2
        cur = nxt
        snaps.append(list(cur))
    cache = {}
    def dist(f, S):
        key = (f, frozenset(S))
        if key not in cache:
            dd = {s: 0 for s in S}
            q = collections.deque(S)
            while q:
                v = q.popleft()
                for w in graph[f].get(v, ()):
                    if w not in dd:
                        dd[w] = dd[v] + 1; q.append(w)
            cache[key] = dd
        return cache[key]
    placed = collections.defaultdict(list)
    for l in order:
        if l in chain_labels:
            continue
        fs = [f for f in T.prefac[l] if fts.size[f] <= max_factor]
        home = bisect.bisect_left(cpos, gpos[l])
        best = None
        for p in range(home, len(snaps)):
            c = 0
            for f in fs:
                d = dist(f, snaps[p][f])
                c += min((d.get(s, INF) for s in T.app[f][l]), default=INF)
                if best is not None and c > best[0][0]:
                    break
            key = (c, p - home)
            if best is None or key < best[0]:
                best = (key, p)
        placed[best[1]].append(l)
    res = []
    for p in range(len(corder) + 1):
        res.extend(placed.get(p, ()))
        if p < len(corder):
            res.append(corder[p])
    return res


# ---------------------------------------------------------------- plan checks

def is_plan(T, seq, goals=None):
    """per-factor set semantics (exact, since validity decomposes)"""
    fts = T.fts
    cur = [{fts.init[f]} for f in range(T.F)]
    for l in seq:
        for f in range(T.F):
            d = T.succ[f].get(l)
            if d is None:
                continue
            s2 = set()
            for s in cur[f]:
                s2.update(d.get(s, ()))
            if not s2:
                return False
            cur[f] = s2
    gs = T.goal_factors if goals is None else goals
    return all(cur[f] & fts.goals[f] for f in gs)


# ---------------------------------------------------------------- relaxed plan (variant 5a)

def relaxed_plan(T):
    """FF-style relaxed plan: best supporters from the relaxed analysis, extracted backwards from the
    goals, ordered by the time their supported state was first reached."""
    fts = T.fts
    t_reach = [dict() for _ in range(T.F)]           # f -> state -> time
    sup = [dict() for _ in range(T.F)]               # f -> state -> (label, src)
    for f in range(T.F):
        t_reach[f][fts.init[f]] = 0
    applied = set(); time_ = 0; lab_time = {}
    while True:
        time_ += 1
        grew = False
        for l in range(T.L):
            if any(not (T.app[f][l] & t_reach[f].keys()) for f in T.prefac[l]):
                continue
            if l not in lab_time:
                lab_time[l] = time_
            for f in range(T.F):
                d = T.succ[f].get(l)
                if d is None:
                    continue
                for s, ts in d.items():
                    if s in t_reach[f]:
                        for t in ts:
                            if t not in t_reach[f]:
                                t_reach[f][t] = time_; sup[f][t] = (l, s); grew = True
        if not grew:
            break
    need = []
    for f in T.goal_factors:
        gs = [s for s in fts.goals[f] if s in t_reach[f]]
        if not gs:
            return []
        need.append((f, min(gs, key=lambda s: (t_reach[f][s], s))))
    done = set(); plan = set(); stack = list(need)
    while stack:
        f, s = stack.pop()
        if (f, s) in done or s == fts.init[f]:
            continue
        done.add((f, s))
        l, src = sup[f][s]
        plan.add(l)
        stack.append((f, src))
        for g in T.prefac[l]:
            cand = [x for x in T.app[g][l] if x in t_reach[g]]
            stack.append((g, min(cand, key=lambda x: (t_reach[g][x], x))))
    return sorted(plan, key=lambda l: (lab_time.get(l, INF), l))


# ---------------------------------------------------------------- serialisation (variant 3, 6)

def serialises(T, plans, goals_of, factors=None):
    seq = [l for p in plans for l in p]
    return is_plan_restricted(T, seq, factors, [g for gs in goals_of for g in gs])


def is_plan_restricted(T, seq, factors, goals):
    fts = T.fts
    fs = range(T.F) if factors is None else factors
    cur = {f: {fts.init[f]} for f in fs}
    for l in seq:
        for f in fs:
            d = T.succ[f].get(l)
            if d is None:
                continue
            s2 = set()
            for s in cur[f]:
                s2.update(d.get(s, ()))
            if not s2:
                return False
            cur[f] = s2
    return all(cur[f] & fts.goals[f] for f in goals if f in cur)


def serial_order(T, gchains):
    """greedy goal order whose concatenated chains form a plan of the task, or None"""
    fts = T.fts
    rest = list(range(len(gchains)))
    seq = []; out = []
    while rest:
        found = None
        for i in rest:
            if is_plan_restricted(T, seq + gchains[i]['plan'], None, []):
                trial = seq + gchains[i]['plan']
                # keep goals already served
                served = [r for c in [gchains[j] for j in out] + [gchains[i]] for r in c['roots']]
                if is_plan_restricted(T, trial, None, served):
                    found = i; break
        if found is None:
            return None
        out.append(found); seq += gchains[found]['plan']; rest.remove(found)
    return out


# ---------------------------------------------------------------- driver

VARIANTS = {
    # name: dict of settings
    "py_gc2d":        dict(d=2, N=20000, B=200000, p=2, place="layer"),
    "py_100k_reach":  dict(d=2, N=100000, B=1000000, p=2, place="reach"),
    "py_gc2d_reach":  dict(d=2, N=20000, B=200000, p=2, place="reach"),
    "py_gc2d_reach_deo": dict(d=2, N=20000, B=200000, p=2, place="reach", deorder=True),
    "v1_stepopt":     dict(d=2, N=100000, B=1000000, p=2, place="reach", stepopt=3),
    "v3_serial":      dict(d=2, N=100000, B=1000000, p=2, place="reach", serial=True),
    "v4_astar":       dict(d=2, N=100000, B=1000000, p=2, place="reach", astar=True),
    "v4_astar_20k":   dict(d=2, N=20000, B=200000, p=2, place="reach", astar=True),
    "v5a_relaxed":    dict(d=2, N=100000, B=1000000, p=2, place="reach", relaxed_w=1, chain_w=10),
    "v5b_reachall":   dict(d=2, N=100000, B=1000000, p=2, place="reach_all"),
    "v6_interact":    dict(d=2, N=100000, B=1000000, p=2, place="reach", pairs="interact"),
    "v6_triples":     dict(d=2, N=100000, B=1000000, p=2, place="reach", pairs="interact", triples=1),
    "v4_pair":        dict(d=2, N=100000, B=1000000, p=2, place="reach", astar='pair'),
    "v14_combo":      dict(d=2, N=100000, B=1000000, p=2, place="reach", astar=True, stepopt=3),
}


def interact_pairs(p, triples):
    def select(ch, goals, anc):
        T = ch.T
        by = {c['roots'][0]: c for c in ch.chains if c['kind'] == 'goal'}
        out = []; done = set()
        for i, g in enumerate(goals):
            cand = []
            for j, h in enumerate(goals):
                if j == i or g not in by or h not in by:
                    continue
                sh = len(anc[g] & anc[h])
                if sh == 0:
                    continue
                fs = sorted(set(by[g]['factors']) | set(by[h]['factors']))
                ser = (is_plan_restricted(T, by[g]['plan'] + by[h]['plan'], fs, [g, h]) or
                       is_plan_restricted(T, by[h]['plan'] + by[g]['plan'], fs, [g, h]))
                cand.append((ser, -sh, j))
            cand.sort()
            chosen = [j for ser, _, j in cand if not ser][:p] or [j for _, _, j in cand][:p]
            for j in chosen:
                key = (min(i, j), max(i, j))
                if key not in done:
                    done.add(key); out.append([goals[key[0]], goals[key[1]]])
            if triples and len(chosen) >= 2:
                tri = tuple(sorted([i] + chosen[:2]))
                if tri not in done:
                    done.add(tri); out.append([goals[x] for x in tri])
        return out
    return select


def steps_of(plan, rank):
    if not plan:
        return 0
    br = sum(1 for a, b in zip(plan, plan[1:]) if a == b or rank.get(b, INF) < rank.get(a, INF))
    return 1 + br


CHAIN_KEYS = ('d', 'N', 'B', 'p', 'astar', 'pairs', 'triples')


class _Restricted:
    """FTS view with the factors outside X emptied, for deordering an abstract plan"""
    def __init__(self, fts, X):
        self.F = fts.F; self.size = fts.size
        self.trans = [fts.trans[f] if f in X else {} for f in range(fts.F)]


def deorder_cover(T, plan, factors):
    """label pairs (a, b), a != b, of the cover edges of the deordering D_pi of plan over the factors"""
    from deorder import deorder
    preds = deorder(_Restricted(T.fts, set(factors)), plan)
    n = len(plan)
    anc = [0] * n                       # bitset of all predecessors
    for i in range(n):
        m = 0
        for j in preds[i]:
            m |= anc[j] | (1 << j)
        anc[i] = m
    out = []
    for i in range(n):
        red = 0
        for j in preds[i]:
            red |= anc[j]
        for j in preds[i]:
            if not (red >> j) & 1 and plan[j] != plan[i]:
                out.append((plan[j], plan[i]))
    return out


def build(T, cfg, layers, deadline, cache=None):
    ck = tuple(cfg.get(k) for k in CHAIN_KEYS)
    if cache is not None and ck in cache:
        chains, info = cache[ck]
        chains = list(chains); info = dict(info); info['cached'] = 1
    else:
        ch = Chains(T, d=cfg['d'], N=cfg['N'], B=cfg['B'], p=cfg['p'], astar=cfg.get('astar', False),
                    deadline=deadline)
        sel = interact_pairs(cfg['p'], cfg.get('triples', 0)) if cfg.get('pairs') == 'interact' else None
        chains = ch.compute(pair_select=sel)
        info = dict(ch.stats); info['explored'] = ch.counter[0]; info['chains'] = len(chains)
        if cache is not None and not ch.stats.get('deadline'):
            cache[ck] = (list(chains), dict(info))
    goal_ch = [c for c in chains if c['kind'] == 'goal']
    other = [c for c in chains if c['kind'] != 'goal']
    if cfg.get('serial'):
        so = serial_order(T, goal_ch)
        info['serialised'] = so is not None
        if so is not None:
            goal_ch = [goal_ch[i] for i in so]
    chains = goal_ch + other

    def make(chains):
        plans = [c['plan'] for c in chains]
        key = chain_key(plans)
        extra = None; weights = None
        if cfg.get('relaxed_w'):
            rp = relaxed_plan(T)
            weights = [cfg['chain_w']] * len(plans)
            extra = collections.Counter()
            for a, b in zip(rp, rp[1:]):
                if a != b:
                    extra[(a, b)] += cfg['relaxed_w']
            for i, l in enumerate(rp):
                key.setdefault(l, INF // 2 + i)
        if cfg.get('deorder'):   # evidence: cover edges of each chain's deordering instead of consecutive pairs
            extra = extra or collections.Counter()
            for c in chains:
                for e in deorder_cover(T, c['plan'], c['factors']):
                    extra[e] += 1
            weights = [0] * len(plans)
        vorder, W, st = order_evidence(plans, key, W_extra=extra, weights=weights)
        full = layer_insert(T, vorder, layers)
        if cfg['place'] in ('reach', 'reach_all'):
            if cfg['place'] == 'reach':
                VR = {l for p in plans for a, b in zip(p, p[1:]) if a != b for l in (a, b)}
            else:
                VR = {l for p in plans for l in p}
            full = reach_place(T, full, VR)
        return full, st

    full, st = make(chains)
    info.update({k: v for k, v in st.items()})
    for it in range(cfg.get('stepopt', 0)):
        if time.time() > deadline:
            info['stepopt_deadline'] = 1; break
        rank = {l: i for i, l in enumerate(full)}
        changed = 0
        new = []
        for c in chains:
            S = Search(T, c['factors'])
            r = S.sweep_plan(rank, cfg['N'], deadline)
            if r is not None and r[1] < steps_of(c['plan'], rank):
                new.append(dict(c, plan=r[0])); changed += 1
            else:
                new.append(c)
        info[f'stepopt_changed_{it}'] = changed
        if not changed:
            break
        chains = new
        full, st = make(chains)
    return full, chains, info


def work(args):
    task, a = args
    td = f"{a.dataset}/{task}"
    res = {}
    t_task = time.time()
    try:
        fts = read_fts(f"{td}/fts.txt.gz")
        T = Task(fts)
        layers = relaxed_layers(T)
    except Exception as e:
        return dict(task=task, error=repr(e))
    cache = {}
    for v in a.variants:
        out = f"{a.outdir}/{v}/{task.lower()}.txt"
        if os.path.exists(out):
            continue
        t0 = time.time()
        try:
            full, chains, info = build(T, VARIANTS[v], layers, t0 + a.time_limit, cache)
        except Exception as e:
            res[v] = dict(error=repr(e)); continue
        assert sorted(full) == list(range(T.L)), (v, task)
        os.makedirs(f"{a.outdir}/{v}", exist_ok=True)
        os.makedirs(f"{a.outdir}/{v}_chains", exist_ok=True)
        open(out, "w").write("\n".join(map(str, full)) + "\n")
        json.dump([dict(plan=c['plan'], factors=c['factors'], roots=c['roots'], kind=c['kind']) for c in chains],
                  open(f"{a.outdir}/{v}_chains/{task.lower()}.json", "w"))
        info['time'] = round(time.time() - t0, 2)
        res[v] = info
    return dict(task=task, res=res, total=round(time.time() - t_task, 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks"); ap.add_argument("outdir")
    ap.add_argument("--variants", nargs="+", required=True)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--time-limit", type=float, default=600)
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    tasks = [l.strip() for l in open(a.tasks) if l.strip()]
    import multiprocessing as mp
    with mp.Pool(a.jobs, maxtasksperchild=20) as pool, open(f"{a.outdir}/lab.jsonl", "a") as log:
        for r in pool.imap_unordered(work, [(t, a) for t in tasks]):
            log.write(json.dumps(r) + "\n"); log.flush()


if __name__ == "__main__":
    main()
