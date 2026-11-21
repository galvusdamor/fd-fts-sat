#!/usr/bin/env python3
"""Reproducible evidence for the monotone conjecture. Samples small monotone FTS, computes goal (and,
with probability 1/2, pair) chains as lexicographically smallest shortest plans of the causally closed
abstraction (= BFS with labels in identifier order), keeps tasks whose chain graph is cyclic, and checks
EVERY optimal WLO order: one pass over the chain labels in that order (precondition test per label,
adds applied) must reach all goals. Reports counts, component sizes, number of optimal orders.
Usage: stats.py SEED TRIALS [targeted]"""
import itertools, random, sys, collections, json
sys.setrecursionlimit(10000)

def closure(goalset, labels):
    X=set(goalset); ch=True
    while ch:
        ch=False
        for pre,add in labels:
            if add & X:
                for h in pre:
                    if h not in X: X.add(h); ch=True
    return X

def bfs(X, goals, labels):
    L=[i for i,(pre,add) in enumerate(labels) if add & X]
    init=frozenset()
    if goals<=init: return []
    parent={init:None}; q=collections.deque([init])
    while q:
        s=q.popleft()
        for i in L:
            pre,add=labels[i]
            if (pre & X)<=s:
                t=frozenset(s|(add&X))
                if t not in parent:
                    parent[t]=(s,i)
                    if goals<=t:
                        plan=[]; x=t
                        while parent[x]: x,l=parent[x]; plan.append(l)
                        return plan[::-1]
                    q.append(t)
    return None

def sccs(V, arcs):
    idx={}; low={}; st=[]; on=set(); out=[]; c=[0]
    adj=collections.defaultdict(list)
    for a,b in arcs: adj[a].append(b)
    def go(v):
        idx[v]=low[v]=c[0]; c[0]+=1; st.append(v); on.add(v)
        for w in adj[v]:
            if w not in idx: go(w); low[v]=min(low[v],low[w])
            elif w in on: low[v]=min(low[v],idx[w])
        if low[v]==idx[v]:
            comp=[]
            while True:
                w=st.pop(); on.discard(w); comp.append(w)
                if w==v: break
            out.append(comp)
    for v in V:
        if v not in idx: go(v)
    return out

def check(V, W, labels, goals):
    n=len(V); pos={v:i for i,v in enumerate(V)}
    succ=[[(pos[b],w) for (a,b),w in W.items() if a==v] for v in V]
    full=(1<<n)-1
    def add_cost(S,v): return sum(w for b,w in succ[v] if S>>b&1)
    rest=[0]*(1<<n); cnt=[0]*(1<<n); cnt[full]=1
    for S in range(full-1,-1,-1):
        best=None; c=0
        for v in range(n):
            if S>>v&1: continue
            T=S|1<<v; x=add_cost(S,v)+rest[T]
            if best is None or x<best: best=x; c=cnt[T]
            elif x==best: c+=cnt[T]
        rest[S]=best; cnt[S]=c
    opt=rest[0]; bad=[None]; nchecked=[0]
    def dfs(S,cost,state,order):
        if bad[0] is not None: return
        if S==full:
            nchecked[0]+=1
            if not goals<=state: bad[0]=list(order)
            return
        for v in range(n):
            if S>>v&1: continue
            c=add_cost(S,v)
            if cost+c+rest[S|1<<v]!=opt: continue
            pre,add=labels[V[v]]
            dfs(S|1<<v,cost+c,state|add if pre<=state else state,order+[V[v]])
    dfs(0,0,frozenset(),[])
    return opt, cnt[0], bad[0], nchecked[0]

def sample(rng, targeted):
    nf=rng.randint(4,8 if targeted else 7); nl=rng.randint(4,8) if targeted else rng.randint(5,10)
    ng=min(nf, rng.randint(2,5 if targeted else 4))
    labels=[]
    for _ in range(nl):
        add=frozenset(rng.sample(range(nf), rng.randint(1,2)))
        cand=[f for f in range(nf) if f not in add]
        labels.append((frozenset(rng.sample(cand, min(len(cand), rng.randint(0,2)))), add))
    if targeted:
        for f in {f for pre,_ in labels for f in pre}:
            ach=[i for i,(pre,add) in enumerate(labels) if f in add]
            while len(ach)<2:
                labels.append((frozenset(), frozenset({f, rng.randrange(nf)}))); ach.append(len(labels)-1)
        rng.shuffle(labels)
    return nf, labels, rng.sample(range(nf), ng), rng.random()<0.5

def main():
    seed=int(sys.argv[1]); trials=int(sys.argv[2]); targeted=len(sys.argv)>3
    rng=random.Random(seed)
    st=collections.Counter(); sizes=collections.Counter(); nopt=[]; nfacts=[]; nlab=[]; examples=[]
    for _ in range(trials):
        st['sampled']+=1
        nf,labels,goals,pairs=sample(rng,targeted)
        s=set(); ch=True
        while ch:
            ch=False
            for pre,add in labels:
                if pre<=s and not add<=s: s|=add; ch=True
        if not set(goals)<=s: continue
        st['solvable']+=1
        chains=[bfs(closure({g},labels),frozenset([g]),labels) for g in goals]
        if pairs:
            chains+= [bfs(closure({g,h},labels),frozenset([g,h]),labels) for g,h in itertools.combinations(goals,2)]
        W=collections.Counter()
        for c in chains:
            for a,b in zip(c,c[1:]): W[(a,b)]+=1
        V=sorted({l for c in chains for l in c})
        comps=[c for c in sccs(V, W) if len(c)>1]
        if not comps: continue
        st['cyclic']+=1
        if len(V)>12: st['too_large']+=1; continue
        opt,n,bad,checked=check(V,W,labels,frozenset(goals))
        st['checked']+=1; st['with_pairs']+=pairs
        for c in comps: sizes[len(c)]+=1
        st['max_comp_ge3']+= max(len(c) for c in comps)>=3
        nopt.append(n); nfacts.append(nf); nlab.append(len(labels))
        if bad is not None:
            st['counterexample']+=1
            examples.append(dict(labels=[(sorted(p),sorted(a)) for p,a in labels], goals=goals, chains=chains, order=bad))
    nopt.sort()
    print(json.dumps(dict(stats=st, comp_sizes=dict(sorted(sizes.items())),
        optimal_orders=dict(min=nopt[0], median=nopt[len(nopt)//2], max=nopt[-1]) if nopt else None,
        factors=[min(nfacts),max(nfacts)] if nfacts else None, labels=[min(nlab),max(nlab)] if nlab else None,
        counterexamples=examples[:3])))

if __name__=='__main__':
    main()
