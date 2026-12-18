#!/usr/bin/env python3
"""Conjecture 1 with arbitrary shortest chains: search small monotone tasks for a choice of shortest plans
(one per goal factor and per goal pair, each a shortest plan of its causally closed abstraction) and an
optimal WLO order of the resulting chain graph under which one pass over the chain labels does not reach
the goal. monotone_chain_search.py only tried the lexicographically smallest BFS plan per chain.

Usage: monotone_anyplan_search.py SEED TRIALS [--lex]   (--lex: BFS-lexicographic chains, as the generator)
Prints counterexamples as JSON lines (prefix CEX) and a summary."""
import collections, itertools, json, random, sys


def closure(g, labels):
    X = {g}; ch = True
    while ch:
        ch = False
        for pre, add in labels:
            if add & X and not pre <= X:
                X |= pre; ch = True
    return X


def shortest_plans(X, goals, labels, cap=200):
    """all shortest plans (as label lists) of the abstraction to X, labels moving X, up to cap"""
    L = [i for i, (pre, add) in enumerate(labels) if add & X]
    init = frozenset()
    if goals <= init:
        return [[]]
    dist = {init: 0}; layer = [init]; preds = collections.defaultdict(list); goal_states = []
    while layer and not goal_states:
        nxt = []
        for s in layer:
            for i in L:
                pre, add = labels[i]
                if (pre & X) <= s:
                    t = frozenset(s | (add & X))
                    if t == s:
                        continue
                    if t not in dist:
                        dist[t] = dist[s] + 1; nxt.append(t)
                    if dist[t] == dist[s] + 1:
                        preds[t].append((s, i))
        layer = nxt
        goal_states = [t for t in layer if goals <= t]
    out = []
    def back(t, suffix):
        if len(out) >= cap:
            return
        if t == init:
            out.append(suffix[::-1]); return
        for s, i in preds[t]:
            back(s, suffix + [i])
    for t in goal_states:
        back(t, [])
    return out


def lex_plan(X, goals, labels):
    L = [i for i, (pre, add) in enumerate(labels) if add & X]
    init = frozenset()
    if goals <= init:
        return []
    parent = {init: None}; q = collections.deque([init])
    while q:
        s = q.popleft()
        for i in L:
            pre, add = labels[i]
            if (pre & X) <= s:
                t = frozenset(s | (add & X))
                if t not in parent:
                    parent[t] = (s, i)
                    if goals <= t:
                        plan = []; x = t
                        while parent[x]:
                            x, l = parent[x]; plan.append(l)
                        return plan[::-1]
                    q.append(t)
    return None


def deorder_cover(c, labels):
    """cover edges (as label pairs) of the deordering D_pi of a monotone chain: (a) consecutive movers
    (adders) of a fact, (b) the last adder of a fact before a label with that precondition"""
    n = len(c); E = set()
    last_adder = {}
    for i, l in enumerate(c):
        pre, add = labels[l]
        for f in pre:
            if f in last_adder:
                E.add((last_adder[f], i))
        for f in add:
            if f in last_adder:
                E.add((last_adder[f], i))
            last_adder[f] = i
    # transitive reduction
    reach = [set() for _ in range(n)]
    for i in range(n - 1, -1, -1):
        for (a, b) in E:
            if a == i:
                reach[i] |= {b} | reach[b]
    cover = [(a, b) for (a, b) in E if not any((a, m) in E and b in reach[m] for m in range(n) if m != b)]
    return [(c[a], c[b]) for a, b in cover]


def check(chains, labels, goals):
    """None if every optimal WLO order works, else a failing optimal order"""
    W = collections.Counter()
    for c in chains:
        if DEORDER:
            for a, b in deorder_cover(c, labels):
                W[(a, b)] += 1
            continue
        for a, b in zip(c, c[1:]):
            if a != b:
                W[(a, b)] += 1
    V = sorted({l for c in chains for l in c})
    n = len(V); idx = {v: i for i, v in enumerate(V)}
    outw = [[0] * n for _ in range(n)]
    for (a, b), w in W.items():
        outw[idx[a]][idx[b]] += w
    full = (1 << n) - 1
    # c(v, S) = weight of arcs v -> u with u in S (violated when v is placed after S)
    INF = 10 ** 9
    rest = [INF] * (1 << n); rest[full] = 0
    for S in range(full - 1, -1, -1):
        r = INF
        for v in range(n):
            if not S >> v & 1:
                c = sum(outw[v][u] for u in range(n) if S >> u & 1)
                r = min(r, c + rest[S | 1 << v])
        rest[S] = r
    opt = rest[0]
    if opt == 0:
        return None, 0
    if GEN:
        return check_gen(V, outw, labels, goals), opt
    bad = [None]
    def dfs(S, cost, state, order):
        if bad[0]:
            return
        if S == full:
            if not goals <= state:
                bad[0] = list(order)
            return
        for v in range(n):
            if S >> v & 1:
                continue
            c = sum(outw[v][u] for u in range(n) if S >> u & 1)
            if cost + c + rest[S | 1 << v] != opt:
                continue
            pre, add = labels[V[v]]
            ns = state | add if pre <= state else state
            dfs(S | 1 << v, cost + c, ns, order + [V[v]])
    dfs(0, 0, frozenset(), [])
    return bad[0], opt


STATS = {}
SIZES = collections.Counter()
GEN = "--gen" in sys.argv
BIG = "--big" in sys.argv
TARGET = "--target" in sys.argv
EXISTS = "--exists" in sys.argv
CONSISTENT = "--consistent" in sys.argv
DEORDER = "--deorder" in sys.argv


def check_gen(V, outw, labels, goals):
    """orders the generator can produce: SCCs contiguous, in a topological order of the condensation
    (any key), each cyclic SCC in an optimal inner order; returns a failing one or None"""
    n = len(V)
    succ = [[u for u in range(n) if outw[v][u] > 0] for v in range(n)]
    # Tarjan
    index = {}; low = {}; st = []; on = set(); comps = []; cnt = [0]
    def sc(v):
        index[v] = low[v] = cnt[0]; cnt[0] += 1; st.append(v); on.add(v)
        for u in succ[v]:
            if u not in index:
                sc(u); low[v] = min(low[v], low[u])
            elif u in on:
                low[v] = min(low[v], index[u])
        if low[v] == index[v]:
            c = []
            while True:
                u = st.pop(); on.discard(u); c.append(u)
                if u == v:
                    break
            comps.append(c)
    for v in range(n):
        if v not in index:
            sc(v)
    cid = {v: i for i, c in enumerate(comps) for v in c}
    STATS['maxcomp'] = max(len(c) for c in comps)
    inner = []
    for c in comps:
        best = None; opts = []
        for perm in itertools.permutations(c):
            pos = {v: k for k, v in enumerate(perm)}
            cost = sum(outw[a][b] for a in c for b in c if pos[b] < pos[a])
            if best is None or cost < best:
                best = cost; opts = [perm]
            elif cost == best:
                opts.append(perm)
        inner.append(opts)
    cpred = [set() for _ in comps]
    for v in range(n):
        for u in succ[v]:
            if cid[u] != cid[v]:
                cpred[cid[u]].add(cid[v])
    m = len(comps)
    if EXISTS:   # failing only if no generator order works: search for a working one
        def ok(done, state):
            if len(done) == m:
                return goals <= state
            for k in range(m):
                if k in done or not cpred[k] <= done:
                    continue
                for perm in inner[k]:
                    ns = state
                    for v in perm:
                        pre, add = labels[V[v]]
                        if pre <= ns:
                            ns = ns | add
                    if ok(done | {k}, ns):
                        return True
            return False
        return None if ok(frozenset(), frozenset()) else ["none-works"]
    def dfs(done, state):
        if len(done) == m:
            return None if goals <= state else []
        for k in range(m):
            if k in done or not cpred[k] <= done:
                continue
            for perm in inner[k]:
                ns = state
                for v in perm:
                    pre, add = labels[V[v]]
                    if pre <= ns:
                        ns = ns | add
                r = dfs(done | {k}, ns)
                if r is not None:
                    return [V[v] for v in perm] + r
        return None
    return dfs(frozenset(), frozenset())


def trial(rng, lex):
    if BIG:
        nf = rng.randint(5, 9); nl = rng.randint(6, 10); ng = rng.randint(2, 5)
    else:
        nf = rng.randint(4, 8); nl = rng.randint(4, 9); ng = rng.randint(2, 4)
    labels = []
    for _ in range(nl):
        add = frozenset(rng.sample(range(nf), rng.randint(1, 2)))
        cand = [f for f in range(nf) if f not in add]
        pre = frozenset(rng.sample(cand, min(len(cand), rng.choice([0, 0, 1, 1, 2]))))
        labels.append((pre, add))
    if TARGET:   # give precondition facts a second, precondition-free achiever with a side effect
        pres = sorted({f for p, _ in labels for f in p})
        for f in pres:
            if len(labels) < 14 and rng.random() < 0.7:
                labels.append((frozenset(), frozenset([f, rng.randrange(nf)])))
    goals = rng.sample(range(nf), ng)
    s = set(); ch = True
    while ch:
        ch = False
        for pre, add in labels:
            if pre <= s and not add <= s:
                s |= add; ch = True
    if not set(goals) <= s:
        return None
    sets = [(closure(g, labels), frozenset([g])) for g in goals]
    for g, h in itertools.combinations(goals, 2):
        sets.append((closure(g, labels) | closure(h, labels), frozenset([g, h])))
    if lex:
        options = [[lex_plan(X, G, labels)] for X, G in sets]
    else:
        options = [shortest_plans(X, G, labels) for X, G in sets]
    if any(not o for o in options):
        return None
    V = {l for o in options for p in o for l in p}
    if len(V) > (14 if BIG else 12):
        return None
    combos = 1
    for o in options:
        combos *= len(o)
    tries = [tuple(rng.choice(o) for o in options) for _ in range(min(combos, 30))]
    if CONSISTENT:   # keep only chain choices in which no two chains order two labels oppositely
        def consistent(chains):
            before = {}
            for c in chains:
                pos = {l: i for i, l in enumerate(c)}
                for a in c:
                    for b in c:
                        if pos[a] < pos[b]:
                            if before.get((b, a)):
                                return False
                            before[(a, b)] = True
            return True
        tries = [t for t in tries if consistent(t)]
    cyclic = 0
    for chains in tries:
        STATS['maxcomp'] = 0
        bad, opt = check([list(c) for c in chains], labels, frozenset(goals))
        if opt > 0:
            cyclic += 1
            SIZES[STATS.get('maxcomp', 0)] += 1
        if bad:
            return dict(labels=[(sorted(p), sorted(a)) for p, a in labels], goals=goals,
                        chains=[list(c) for c in chains], opt=opt, bad=bad)
    return "ok" if cyclic else None


def main():
    seed = int(sys.argv[1]); n = int(sys.argv[2]); lex = "--lex" in sys.argv
    rng = random.Random(seed); ok = cex = 0
    for _ in range(n):
        r = trial(rng, lex)
        if r is None:
            continue
        if r == "ok":
            ok += 1
            if ok % 500 == 0:
                print(f"progress {ok} cyclic tasks ok, {cex} counterexamples, largest cyclic component per check {dict(sorted(SIZES.items()))}"); sys.stdout.flush()
        else:
            cex += 1
            if cex <= 5:
                print("CEX", json.dumps(r)); sys.stdout.flush()
    print(f"checked {ok + cex} tasks with a cyclic chain graph, counterexamples {cex}, largest cyclic component per check {dict(sorted(SIZES.items()))}")


if __name__ == "__main__":
    main()
