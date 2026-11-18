#!/usr/bin/env python3
"""
Plan-informed label orders: the method's own plan (the FF plan of dump_and_ff.py; no other dataset
plan is used), deordered (deorder.py), and an order for its labels that minimises the greedy
horizon of the deordered plan:

  start   the minimum feedback arc set order of the plan *sequence* (orders.jsonl entry of the FF plan)
  search  sifting: move one label to its best position among the plan's labels, keep if the horizon
          of the deordered plan drops (ties: fewer sequence breaks), until no move helps or
          --time-limit per task

The remaining labels come from GC2D, either after the plan labels ("first") or with the plan labels
written into GC2D's positions of the plan labels ("slot"). Tasks without an FF plan get GC2D.

With --evidence DIR the evidence is DIR/<task>.txt (label ids, ';' comments; e.g. frontier_run.py's
plans or frontier plans) instead of the dataset's FF plan; the start order is then computed here
(optimal_orders.optimal_order, needs --kissat). Prefix "ev" instead of "ff" in the variant names.

Variants written: ffseq_first, ffdec_first, ffdec_slot (OUTDIR/<variant>/<task lower>.txt)
Usage: plan_orders.py DATASET TASKS OUTDIR [--time-limit 10] [--evidence DIR --kissat BIN --workdir DIR]
"""
import argparse, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "fts_dumps"))
from deorder import deorder, horizon
from fts_lib import read_fts


def seq_breaks(order, plan):
    pos = {l: i for i, l in enumerate(order)}
    return sum(1 for a, b in zip(plan, plan[1:]) if a == b or pos[a] >= pos[b])


def sift(order, plan, preds, deadline):
    best = (horizon(order, plan, preds), seq_breaks(order, plan))
    improved = True
    while improved and time.time() < deadline:
        improved = False
        for l in list(order):
            if time.time() >= deadline:
                break
            rest = [x for x in order if x != l]
            cand_best, cand_order = best, None
            for p in range(len(rest) + 1):
                o = rest[:p] + [l] + rest[p:]
                c = (horizon(o, plan, preds), seq_breaks(o, plan))
                if c < cand_best:
                    cand_best, cand_order = c, o
            if cand_order is not None:
                order, best, improved = cand_order, cand_best, True
    return order, best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks"); ap.add_argument("outdir")
    ap.add_argument("--time-limit", type=float, default=10)
    ap.add_argument("--max-length", type=int, default=2000)
    ap.add_argument("--evidence")
    ap.add_argument("--kissat", default=os.environ.get("KISSAT", "kissat"))
    ap.add_argument("--workdir")
    a = ap.parse_args()
    pre = "ev" if a.evidence else "ff"
    names = [pre + "seq_first", pre + "dec_first", pre + "dec_slot"]
    for n in names:
        os.makedirs(f"{a.outdir}/{n}", exist_ok=True)
    log = open(f"{a.outdir}/plan_orders.jsonl", "a")
    for t in [l.strip() for l in open(a.tasks) if l.strip()]:
        td = f"{a.dataset}/{t}"
        if os.path.exists(f"{a.outdir}/{names[2]}/{t.lower()}.txt"):
            continue
        gc2 = [int(x) for x in open(f"{td}/gc2d_order.txt").read().split()]
        if a.evidence:
            ev = f"{a.evidence}/{t}.txt"
            seq = [int(l) for l in open(ev) if l.strip() and not l.startswith(";")] if os.path.exists(ev) else []
            ff = []
            if len(seq) >= 2:
                import tempfile, types
                from optimal_orders import optimal_order
                with tempfile.TemporaryDirectory(dir=a.workdir) as wd:
                    st, order = optimal_order(seq, types.SimpleNamespace(time_limit=a.time_limit, exact_max=150,
                                                                         kissat=a.kissat), wd)
                ff = [(seq, dict(order=order, breaks_opt=st["breaks_opt"]))]
        else:
            plans = [json.loads(l) for l in open(f"{td}/plans.jsonl")]
            plans = [p for p in plans if p["valid"]]
            ords = [json.loads(l) for l in open(f"{td}/orders.jsonl")]
            ff = [(p["sequence"], o) for p, o in zip(plans, ords) if any(s["kind"] == "ff_labels" for s in p["sources"])]
        out = {n: gc2 for n in names}
        rec = {"task": t, "ff": bool(ff)}
        if ff and len(ff[0][0]) <= a.max_length:
            plan, o = ff[0]
            fts = read_fts(f"{td}/fts.txt.gz")
            preds = deorder(fts, plan)
            t0 = time.time()
            seq_order = o["order"]
            dec_order, best = sift(list(seq_order), plan, preds, t0 + a.time_limit)
            rec.update(length=len(plan), distinct=len(seq_order), h_seq=1 + o["breaks_opt"],
                       h_seq_dec=horizon(seq_order, plan, preds), h_dec=best[0], time=round(time.time() - t0, 2))
            s = set(seq_order)
            rest = [l for l in gc2 if l not in s]
            rec["h_gc2d"] = horizon(gc2, plan, preds)
            out[names[0]] = seq_order + rest
            out[names[1]] = dec_order + rest
            it = iter(dec_order)
            out[names[2]] = [next(it) if l in s else l for l in gc2]
        for n in names:
            open(f"{a.outdir}/{n}/{t.lower()}.txt", "w").write("\n".join(map(str, out[n])) + "\n")
        log.write(json.dumps(rec) + "\n"); log.flush()


if __name__ == "__main__":
    main()
