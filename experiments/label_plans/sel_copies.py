#!/usr/bin/env python3
"""
Selective label copies on top of a chain-lab order.

A copy of label l is a new label with l's transitions in every factor; it lets l fire twice in one
step. dup_dump.py copied every repeated occurrence in a goal chain (fewer steps, but +31% search time
from the extra labels). Here the copies are restricted:

  all    every 2nd..k-th occurrence of a label in any chain (goal or pair chain)
  crit   only repeats in critical chains: chains whose break count under the base order is maximal
         (the horizon bound of the paper is 1 + max_j br(c^j))
  crit1  as crit, but also chains within one break of the maximum

Each copy goes right after the base-order position of the chain label preceding the occurrence.
Output like dup_dump.py: OUT/<rule>/ds/<task>/fts.txt.gz (+copies.txt), OUT/<rule>/order/<task lower>.txt.
Usage: sel_copies.py DATASET TASKS OUT --chains DIR --base DIR --rules all crit crit1
"""
import argparse, collections, gzip, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "fts_dumps"))
from fts_lib import read_fts


def breaks(plan, rank):
    return sum(1 for a, b in zip(plan, plan[1:]) if a == b or rank[b] < rank[a])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks"); ap.add_argument("out")
    ap.add_argument("--chains", required=True); ap.add_argument("--base", required=True)
    ap.add_argument("--rules", nargs="+", default=["all", "crit", "crit1"])
    a = ap.parse_args()
    log = open(f"{a.out}/sel_copies.jsonl", "a") if os.path.isdir(a.out) else None
    os.makedirs(a.out, exist_ok=True)
    log = log or open(f"{a.out}/sel_copies.jsonl", "a")
    for t in [l.strip() for l in open(a.tasks) if l.strip()]:
        cf = f"{a.chains}/{t.lower()}.json"; bf = f"{a.base}/{t.lower()}.txt"
        if not (os.path.exists(cf) and os.path.exists(bf)):
            continue
        chains = [c['plan'] for c in json.load(open(cf))]
        base = [int(x) for x in open(bf).read().split()]
        rank = {l: i for i, l in enumerate(base)}
        br = [breaks(c, rank) for c in chains]
        M = max(br, default=0)
        fts = None
        for rule in a.rules:
            od = f"{a.out}/{rule}"
            if os.path.exists(f"{od}/order/{t.lower()}.txt"):
                continue
            if rule == "all":
                sel = range(len(chains))
            elif rule == "crit":
                sel = [j for j in range(len(chains)) if br[j] == M]
            else:
                sel = [j for j in range(len(chains)) if br[j] >= M - 1]
            after = collections.defaultdict(list)
            for j in sel:
                seen = collections.Counter()
                for i, l in enumerate(chains[j]):
                    seen[l] += 1
                    if seen[l] > 1:
                        anchor = rank[chains[j][i - 1]] if i > 0 else -1
                        # one copy per (anchor, label, occurrence index)
                        if (l, seen[l]) not in after[anchor]:
                            after[anchor].append((l, seen[l]))
            # dedupe: a label needs at most (max occurrences - 1) copies overall
            need = collections.Counter()
            for j in sel:
                for l, n in collections.Counter(chains[j]).items():
                    need[l] = max(need[l], n - 1)
            if fts is None:
                fts = read_fts(f"{a.dataset}/{t}/fts.txt.gz")
            made = collections.Counter(); copies = []; order = []
            def emit(idx):
                for l, k in after.get(idx, ()):
                    if made[l] < need[l]:
                        made[l] += 1
                        copies.append((fts.L + len(copies), l)); order.append(copies[-1][0])
            emit(-1)
            for i, l in enumerate(base):
                order.append(l); emit(i)
            os.makedirs(f"{od}/order", exist_ok=True)
            rec = dict(task=t, rule=rule, copies=len(copies), labels=fts.L, max_br=M, chains_sel=len(list(sel)))
            if copies:
                os.makedirs(f"{od}/ds/{t}", exist_ok=True)
                with gzip.open(f"{a.dataset}/{t}/fts.txt.gz", "rt") as src, gzip.open(f"{od}/ds/{t}/fts.txt.gz", "wt") as dst:
                    for line in src:
                        if line.startswith("fts "):
                            _, F, L = line.split()
                            line = f"fts {F} {int(L) + len(copies)}\n"
                        dst.write(line)
                    for c, l in copies:
                        dst.write(f"label {c} {fts.cost[l]}\n")
                    for f in range(fts.F):
                        for c, l in copies:
                            for s, u in fts.trans[f].get(l, ()):
                                dst.write(f"t {f} {c} {s} {u}\n")
                open(f"{od}/ds/{t}/copies.txt", "w").write("".join(f"{c} {l}\n" for c, l in copies))
            open(f"{od}/order/{t.lower()}.txt", "w").write("\n".join(map(str, order)) + "\n")
            log.write(json.dumps(rec) + "\n"); log.flush()


if __name__ == "__main__":
    main()
