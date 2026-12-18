#!/usr/bin/env python3
"""
Label orders of goal-chain variants (label_order_goal_chains options on top of GC2D), extracted
from the planner on the dump (sigma_sat(report_order=true), SIGMAORDER), for score_orders.py.
A variant that does not finish within --time-limit or --memory-mb is recorded and gets no file.

Usage: gc_variants.py DATASET TASKS OUTDIR --downward BIN --dummy-sas SAS --workdir DIR
       [--variants ...] [--jobs 2] [--time-limit 120]
"""
import argparse, gzip, json, os, resource, subprocess, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor

GC2D = ("ancestor_depth=2,goal_pairs=2,leftover_layer=true,state_budget=200000,max_states=20000,"
        "exact_time_limit=-1,exact_conflicts=20000,exact_max_calls=10")
CEGAR = "merge_strategy=cegar,merge_skip_too_big=true,shrink=exact,"
VARIANTS = {
    "cegar_m1": CEGAR + "max_merges=1",
    "cegar_m2": CEGAR + "max_merges=2",
    "cegar_m4": CEGAR + "max_merges=4",
    "cegar_inf": CEGAR + "max_merges=-1",
    "cegar_inf_pairs": "merge_strategy=cegar,merge_skip_too_big=true,shrink=pairs,max_merges=-1",
    "ranked_big": "merge_strategy=ranked,merge_other_goals=true,shrink=exact,goal_pairs=0,max_states=100000",
    "simulate": "chain_schedule=simulate",
    "global_add": "global_abstraction=add",
    # one-at-a-time parameter variations around GC2D (2026-11-13)
    "depth1": "ancestor_depth=1",
    "depth3": "ancestor_depth=3",
    "pairs0": "goal_pairs=0",
    "pairs1": "goal_pairs=1",
    "pairs4": "goal_pairs=4",
    "states5k": "max_states=5000",
    "states100k": "max_states=100000,state_budget=1000000",
    "noleftoverlayer": "leftover_layer=false",
    "leftoversupport": "leftover_layer=false,leftover_support=true",
    "tiebreak_pos": "chain_tiebreak=position",
    "conflicts2k": "exact_conflicts=2000",
    "conflicts200k": "exact_conflicts=200000,exact_max_calls=30",
    "states200k": "max_states=200000,state_budget=2000000",
    "states500k": "max_states=500000,state_budget=5000000",
    "s100k_reach_cpp": "reach:max_states=100000,state_budget=1000000",
    "d3_100k": "ancestor_depth=3,max_states=100000,state_budget=1000000",
    "d3_100k_reach": "reach:ancestor_depth=3,max_states=100000,state_budget=1000000",
    "gc2d_check": "chain_order=none",
    "agenda": "chain_order=agenda",
    "s100k_agenda": "max_states=100000,state_budget=1000000,chain_order=agenda",
    "s100k_agenda_reach": "reach:max_states=100000,state_budget=1000000,chain_order=agenda",
    "s100k_stepopt_reach": "reach:max_states=100000,state_budget=1000000,step_optimal_rounds=3",
    "s100k_stepopt": "max_states=100000,state_budget=1000000,step_optimal_rounds=3",
    "gc2d_reach": "reach:max_states=20000",
    "gc2d_reach_hadd": "reach:max_states=20000,leftover_hadd=true",
}
lock = threading.Lock()


def finder(opts):
    # "reach:<goal-chains options>" wraps the goal chains in label_order_reach (later, min_gain=1)
    if opts.startswith("reach:"):
        return f"label_order_reach(base={finder(opts[len('reach:'):])})"
    # later options override GC2D's (the option parser takes the last occurrence? no: build explicitly)
    base = dict(kv.split("=", 1) for kv in GC2D.split(","))
    for kv in opts.split(","):
        k, v = kv.split("=", 1)
        base[k] = v
    return "label_order_goal_chains(" + ",".join(f"{k}={v}" for k, v in base.items()) + ")"


def run(t, name, a):
    out = f"{a.outdir}/{name}/{t.lower()}.txt"
    if os.path.exists(out):
        return
    td = f"{a.dataset}/{t}"
    with tempfile.TemporaryDirectory(dir=a.workdir) as wd:
        f = f"{wd}/t.fts"
        with gzip.open(f"{td}/fts.txt.gz", "rb") as s, open(f, "wb") as d:
            d.write(s.read())
        cmd = [a.downward, "--transform", f"load_fts(filename={f})", "--search",
               f"sat(encoder=sigma_sat(report_order=true,label_order={finder(VARIANTS[name])}),"
               "length_strategy=one_by_one(maximum_length=1))"]
        t0 = time.time()
        with open(a.dummy_sas) as sas:
            p = subprocess.Popen(cmd, stdin=sas, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                 cwd=wd, preexec_fn=lambda: resource.setrlimit(
                                     resource.RLIMIT_AS, (a.memory_mb << 20, a.memory_mb << 20)))
            timer = threading.Timer(a.time_limit, p.kill); timer.start()
            order, gcline, hints = None, None, None
            try:
                for line in p.stdout:
                    if line.startswith("GOALCHAINS"):
                        gcline = line.strip()
                    if line.startswith("SIGMAORDER"):
                        order = [int(x) for x in line.split()[1:]]
                    if line.startswith("SIGMAHINTS"):
                        hints = line.split()[1:]
                        break
            finally:
                timer.cancel(); p.kill(); p.wait()
    rec = dict(task=t, variant=name, ok=order is not None, time=round(time.time() - t0, 1), goalchains=gcline)
    if order:
        open(out, "w").write("\n".join(map(str, order)) + "\n")
    if hints is not None:
        os.makedirs(f"{a.outdir}/{name}_hints", exist_ok=True)
        open(f"{a.outdir}/{name}_hints/{t.lower()}.txt", "w").write(" ".join(hints) + "\n")
    with lock, open(f"{a.outdir}/gc_variants.jsonl", "a") as fh:
        fh.write(json.dumps(rec) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks"); ap.add_argument("outdir")
    ap.add_argument("--downward", required=True); ap.add_argument("--dummy-sas", required=True)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--variants", nargs="+", default=list(VARIANTS))
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--time-limit", type=float, default=120)
    ap.add_argument("--memory-mb", type=int, default=1700)
    a = ap.parse_args()
    for v in a.variants:
        os.makedirs(f"{a.outdir}/{v}", exist_ok=True)
    tasks = [l.strip() for l in open(a.tasks) if l.strip()]
    jobs = [(t, v) for v in a.variants for t in tasks]
    with ThreadPoolExecutor(a.jobs) as ex:
        list(ex.map(lambda j: run(*j, a), jobs))


if __name__ == "__main__":
    main()
