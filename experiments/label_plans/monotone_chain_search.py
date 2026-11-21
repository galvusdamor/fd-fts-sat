#!/usr/bin/env python3
"""Search small monotone FTS for goal-chain graphs whose every optimal WLO order needs >= 2 steps.
Factors binary, init 0 (all), labels: set of add factors, set of precondition factors.
Goal factors: a subset. Chains: BFS (labels in id order, first generated goal state) in the
product of goal factor + all causal ancestors, labels restricted to those moving a factor of X.
Pair chains optional. H*<=1 under order iff one pass of all labels in order reaches the goal."""
import itertools, random, sys, collections

def ancestors(g, labels, F):
    X={g}; changed=True
    while changed:
        changed=False
        for pre,add in labels:
            if add & X:
                for h in pre:
                    if h not in X: X.add(h); changed=True
    return X

def bfs(X, goals, labels):
    L=[i for i,(pre,add) in enumerate(labels) if add & X]
    init=frozenset()
    if goals <= init: return []
    parent={init:None}; q=collections.deque([init])
    while q:
        s=q.popleft()
        for i in L:
            pre,add=labels[i]
            if (pre & X) <= s:
                t=frozenset(s | (add & X))
                if t not in parent:
                    parent[t]=(s,i)
                    if goals <= t:
                        plan=[]; x=t
                        while parent[x]: x,l=parent[x]; plan.append(l)
                        return plan[::-1]
                    q.append(t)
    return None

def one_pass(order, labels, goals):
    s=set()
    for i in order:
        pre,add=labels[i]
        if pre <= s: s |= add
    return goals <= s

def wlo_dp(V, W, labels, goals):
    n=len(V); idx={v:i for i,v in enumerate(V)}
    # cost of placing v after set S: arcs v->u with u in S are violated
    out=[0]*n
    for (a,b),w in W.items(): pass
    INF=10**9
    best=[INF]*(1<<n); best[0]=0
    for S in range(1<<n):
        if best[S]==INF: continue
        for v in range(n):
            if S>>v&1: continue
            c=sum(w for (a,b),w in W.items() if a==V[v] and (S>>idx[b])&1)
            T=S|1<<v
            if best[S]+c<best[T]: best[T]=best[S]+c
    # suffix-optimal: rest[S] = min cost to add remaining to S
    full=(1<<n)-1
    rest=[INF]*(1<<n); rest[full]=0
    for S in range(full,-1,-1):
        if S==full: continue
        r=INF
        for v in range(n):
            if S>>v&1: continue
            c=sum(w for (a,b),w in W.items() if a==V[v] and (S>>idx[b])&1)
            r=min(r,c+rest[S|1<<v])
        rest[S]=r
    opt=rest[0]
    # search for an optimal order whose one-pass (chain labels only + all other labels never needed?) succeeds
    # one pass over chain labels only (other labels placed elsewhere could only help; we test the worst case below separately)
    found=[False]; bad=[None]
    def dfs(S,cost,state,order):
        if found[0] and bad[0]: return
        if S==full:
            if goals<=state: found[0]=True
            elif bad[0] is None: bad[0]=list(order)
            return
        for v in range(n):
            if S>>v&1: continue
            c=sum(w for (a,b),w in W.items() if a==V[v] and (S>>idx[b])&1)
            if cost+c+rest[S|1<<v]!=opt: continue
            pre,add=labels[V[v]]
            ns=state|add if pre<=state else state
            dfs(S|1<<v,cost+c,ns,order+[V[v]])
    dfs(0,0,frozenset(),[])
    return opt, found[0], bad[0]

def wlo_optima(V, W):
    best=None; opts=[]
    for perm in itertools.permutations(V):
        pos={v:k for k,v in enumerate(perm)}
        c=sum(w for (a,b),w in W.items() if pos[b]<pos[a])
        if best is None or c<best: best=c; opts=[perm]
        elif c==best: opts.append(perm)
    return best, opts

def trial(rng, nf, nl, ng, pairs):
    labels=[]
    for _ in range(nl):
        add=frozenset(rng.sample(range(nf), rng.randint(1,2)))
        cand=[f for f in range(nf) if f not in add]; pre=frozenset(rng.sample(cand, min(len(cand), rng.randint(0,2))))
        labels.append((pre,add))
    goals=rng.sample(range(nf), ng)
    if not one_pass(sorted(range(nl), key=lambda i:0), labels, set()) : pass
    # solvable?
    s=set(); ch=True
    while ch:
        ch=False
        for pre,add in labels:
            if pre<=s and not add<=s: s|=add; ch=True
    if not set(goals)<=s: return None
    chains=[]
    for g in goals:
        c=bfs(ancestors(g,labels,nf), frozenset([g]), labels)
        if c is None: return None
        chains.append(c)
    if pairs:
        for g,h in itertools.combinations(goals,2):
            X=ancestors(g,labels,nf)|ancestors(h,labels,nf)
            c=bfs(X, frozenset([g,h]), labels); chains.append(c)
    W=collections.Counter()
    for c in chains:
        for a,b in zip(c,c[1:]):
            if a!=b: W[(a,b)]+=1
    V=sorted({l for c in chains for l in c})
    if len(V)>11: return None
    best,ok,bad=wlo_dp(V,W,labels,frozenset(goals))
    if best==0: return None
    return dict(labels=labels, goals=goals, chains=chains, W=dict(W), best=best, nopt=1, nfail=0 if ok else 1, bad=bad)

rng=random.Random(int(sys.argv[1]) if len(sys.argv)>1 else 1)
found_some=found_all=0; cyc=0
for t in range(int(sys.argv[2]) if len(sys.argv)>2 else 200000):
    r=trial(rng, rng.randint(4,7), rng.randint(5,10), rng.randint(2,4), rng.random()<0.5)
    if r is None: continue
    cyc+=1
    if r['bad'] is not None:
        found_some+=1
        if found_some<=3: print("SOMEBAD", r); sys.stdout.flush()
    if r['nfail']>0:
        if r['nfail']==r['nopt']:
            found_all+=1
            print("ALL", r); sys.stdout.flush()
            if found_all>=3: break
        elif found_some<=2: print("SOME", r); sys.stdout.flush()
print("cyclic", cyc, "some", found_some, "all", found_all)
