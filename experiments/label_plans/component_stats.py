#!/usr/bin/env python3
"""
Sizes of the strongly connected components of the goal-chain precedence graph (chain labels, arc a->b
for every consecutive distinct pair of a chain), recomputed from the SIGMAHINTS chain pairs.

Usage: component_stats.py NAME=HINTDIR|dataset ... --tasks FILE --out JSONL
  'dataset' reads <dataset>/<task>/gc2d_hints.txt and the logged GOALCHAINS counters of gc2d.log.
"""
import argparse, json, os, re, sys
sys.setrecursionlimit(100000)


def sccs(pairs):
    g = {}
    for a, b in pairs:
        if a != b:
            g.setdefault(a, set()).add(b); g.setdefault(b, set())
    for a, b in pairs:
        g.setdefault(a, set()); g.setdefault(b, set())
    idx, low, on, st, out, c = {}, {}, set(), [], [], [0]
    for root in g:                                   # iterative Tarjan
        if root in idx: continue
        stack = [(root, iter(g[root]))]; idx[root] = low[root] = c[0]; c[0] += 1; st.append(root); on.add(root)
        while stack:
            v, it = stack[-1]
            nxt = next(it, None)
            if nxt is None:
                stack.pop()
                if stack: low[stack[-1][0]] = min(low[stack[-1][0]], low[v])
                if low[v] == idx[v]:
                    comp = []
                    while True:
                        w = st.pop(); on.discard(w); comp.append(w)
                        if w == v: break
                    out.append(len(comp))
            elif nxt not in idx:
                idx[nxt] = low[nxt] = c[0]; c[0] += 1; st.append(nxt); on.add(nxt); stack.append((nxt, iter(g[nxt])))
            elif nxt in on:
                low[v] = min(low[v], idx[nxt])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sources", nargs="+"); ap.add_argument("--tasks", required=True)
    ap.add_argument("--dataset", default="/home/gregor/data/label-plan-dataset/ipc")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    tasks = [l.strip() for l in open(a.tasks) if l.strip()]
    with open(a.out, "w") as fh:
        for src in a.sources:
            name, d = src.split("=", 1)
            for t in tasks:
                f = f"{a.dataset}/{t}/gc2d_hints.txt" if d == "dataset" else f"{d}/{t.lower()}.txt"
                if not os.path.exists(f): continue
                pairs = [tuple(map(int, p.split(">"))) for p in open(f).read().split()]
                sizes = sccs(pairs)
                rec = dict(variant=name, task=t, domain=t.split("__")[0], labels=len(sizes), sizes=sorted((s for s in sizes if s > 1), reverse=True))
                if d == "dataset":
                    log = f"{a.dataset}/{t}/gc2d.log"
                    m = re.search(r"GOALCHAINS .*", open(log).read()) if os.path.exists(log) else None
                    if m:
                        kv = m.group(0).split()[1:]
                        st = dict(zip(kv[::2], kv[1::2]))
                        rec["log"] = {k: int(float(st[k])) for k in ("sccs", "largest_scc", "exact_sccs", "proven", "heuristic_sccs", "violated") if k in st}
                fh.write(json.dumps(rec) + "\n")


if __name__ == "__main__":
    main()
