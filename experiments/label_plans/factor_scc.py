#!/usr/bin/env python3
"""
Precedences from factors that are not strongly connected.

In factor f (states reachable from the initial state, non-self-loop transitions), the SCCs form a
DAG that every plan traverses forwards. A label is *pinned* in f if all its transitions there
(self-loops included) lie inside one SCC A -- it can only fire while f is in A -- or all of them
cross from one SCC A to one SCC B. For pinned labels a, b of the same factor, a must precede b in
every plan (all occurrences) if

    a inside A,  b inside C:      A != C and A reaches C
    a crosses A->B, b inside C:   B reaches C (B = C allowed)
    a inside A,  b crosses C->D:  A reaches C (A = C allowed)
    a crosses A->B, b crosses C->D: B reaches C

Per task: factors with >= 2 reachable SCCs (goal factors among them), pinned labels, precedence
pairs, the pairs GC2D inverts, and as a soundness check the pairs any library plan inverts
(must be 0). Factors with more than --max-pinned pinned labels are skipped.

Usage: factor_scc.py DATASET TASKS [--jsonl OUT] [--pairs-dir DIR]
  --pairs-dir writes the pairs per task (DIR/<task lower>.txt, "a b" per line) for order repair
"""
import argparse, collections, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "fts_dumps"))
from fts_lib import read_fts
from optimal_orders import sccs


def factor_pairs(fts, f, max_pinned):
    init = fts.init[f]
    succ = collections.defaultdict(set)
    for l, tr in fts.trans[f].items():
        for s, t in tr:
            if s != t:
                succ[s].add(t)
    seen, st = {init}, [init]
    while st:
        v = st.pop()
        for w in succ.get(v, ()):
            if w not in seen:
                seen.add(w); st.append(w)
    comps = sccs(sorted(seen), {s: [t for t in succ[s] if t in seen] for s in seen})
    if len(comps) < 2:
        return None
    comp = {s: i for i, c in enumerate(comps) for s in c}
    # reachability between components (comps come in reverse topological order)
    reach = [set([i]) for i in range(len(comps))]
    for i in range(len(comps)):          # i reverse-topological: successors have smaller index
        for s in comps[i]:
            for t in succ[s]:
                if t in comp and comp[t] != i:
                    reach[i] |= reach[comp[t]]
    pinned = {}
    for l, tr in fts.trans[f].items():
        tr = [(s, t) for s, t in tr if s in seen]
        if not tr:
            continue
        inside = {comp[s] for s, t in tr if comp[s] == comp[t]}
        cross = {(comp[s], comp[t]) for s, t in tr if comp[s] != comp[t]}
        if inside and not cross and len(inside) == 1:
            A = inside.pop(); pinned[l] = (A, A, False)
        elif cross and not inside and len(cross) == 1:
            A, B = cross.pop(); pinned[l] = (A, B, True)
    if len(pinned) > max_pinned:
        return "skip"
    pairs = []
    items = list(pinned.items())
    for a, (A, B, ca) in items:
        for b, (C, D, cb) in items:
            if a == b:
                continue
            src = B if ca else A                 # where a ends
            if not ca and not cb:
                ok = A != C and C in reach[A]
            else:
                ok = C in reach[src]
            if ok:
                pairs.append((a, b))
    return len(comps), len(pinned), pairs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks")
    ap.add_argument("--jsonl")
    ap.add_argument("--pairs-dir")
    ap.add_argument("--max-pinned", type=int, default=1500)
    a = ap.parse_args()
    out = open(a.jsonl, "w") if a.jsonl else None
    if a.pairs_dir:
        os.makedirs(a.pairs_dir, exist_ok=True)
    for t in [l.strip() for l in open(a.tasks) if l.strip()]:
        td = f"{a.dataset}/{t}"
        fts = read_fts(f"{td}/fts.txt.gz")
        goal = {f for f in range(fts.F) if fts.goals[f] and len(fts.goals[f]) < fts.size[f]}
        rec = collections.Counter(task_factors=fts.F)
        allpairs = set()
        for f in range(fts.F):
            r = factor_pairs(fts, f, a.max_pinned)
            if r is None:
                continue
            if r == "skip":
                rec["skipped_factors"] += 1; continue
            ncomp, npin, pairs = r
            rec["acyclic_factors"] += 1
            rec["acyclic_goal_factors"] += f in goal
            rec["pinned"] += npin
            allpairs.update(pairs)
        rec["pairs"] = len(allpairs)
        gpos = {l: i for i, l in enumerate(int(x) for x in open(f"{td}/gc2d_order.txt").read().split())} \
            if os.path.exists(f"{td}/gc2d_order.txt") else None
        if gpos:
            rec["gc2d_inverted"] = sum(1 for x, y in allpairs if gpos[x] > gpos[y])
        # soundness: no occurrence of b before an occurrence of a in any valid library plan
        viol = 0
        for line in open(f"{td}/plans.jsonl"):
            p = json.loads(line)
            if not p["valid"]:
                continue
            first = {}; last = {}
            for i, l in enumerate(p["sequence"]):
                first.setdefault(l, i); last[l] = i
            viol += sum(1 for x, y in allpairs if x in last and y in first and first[y] < last[x])
        rec["plan_violations"] = viol
        if a.pairs_dir:
            open(f"{a.pairs_dir}/{t.lower()}.txt", "w").write("".join(f"{x} {y}\n" for x, y in sorted(allpairs)))
        if out:
            out.write(json.dumps(dict(task=t, **rec)) + "\n"); out.flush()


if __name__ == "__main__":
    main()
