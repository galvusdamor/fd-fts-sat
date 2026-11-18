#!/usr/bin/env python3
"""
Pilot: R2E (bdd_sat full, one_by_one) on the -shr dumps of the label-plan dataset with label orders
built from the dataset, against GC2D. Runs the planner on the dump directly (load_fts), so no
transformation is repeated. Resumable (one result line per task and order).

Orders (all complete; written to OUT/orders/<i>_<name>.txt, lower-case paths for the option parser):
  gc2d         the dataset's gc2d_order.txt
  ffopt_gc2d   the FF plan's optimal order (orders.jsonl), then the other labels in GC2D order
  gc2d_ffslot  GC2D, with the FF plan's labels permuted into their optimal relative order inside
               the positions GC2D gives them

Usage: order_pilot.py DATASET TASKS OUT --downward BIN --dummy-sas SAS [--jobs 2] [--time-limit 60]
"""
import argparse, gzip, json, os, re, resource, subprocess, threading, time
from concurrent.futures import ThreadPoolExecutor

BDD = ("bdd_sat(one_step_only=false,combinebdds=false,impltseitsin=true,omitforcedvariables=true,"
       "forcedvariablesthreshold=1,bdd_size_limit=-1,cutbdds=false,label_order={order},"
       "bdd_init_time_limit=600,bdd_node_limit=60000000,cudd_init_nodes=100000,cudd_cache_size=1000000)")
lock = threading.Lock()


def ff_order(td):
    plans = [json.loads(l) for l in open(f"{td}/plans.jsonl")]
    plans = [p for p in plans if p["valid"]]
    ords = [json.loads(l) for l in open(f"{td}/orders.jsonl")]
    for p, o in zip(plans, ords):
        if any(s["kind"] == "ff_labels" for s in p["sources"]):
            return o
    return None


def orders_for(td):
    gc2 = [int(x) for x in open(f"{td}/gc2d_order.txt").read().split()]
    ff = ff_order(td)
    out = {"gc2d": gc2}
    if ff:
        fo = ff["order"]
        fs = set(fo)
        out["ffopt_gc2d"] = fo + [l for l in gc2 if l not in fs]
        it = iter(fo)
        out["gc2d_ffslot"] = [next(it) if l in fs else l for l in gc2]
        out["_ff_bound"] = 1 + ff["breaks_opt"]
    return out


def run(i, task, name, order, a):
    of = f"{a.out}/orders/{i}_{name}.txt"
    open(of, "w").write("\n".join(map(str, order)) + "\n")
    fts = f"{a.out}/work/{i}_{name}.fts"
    with gzip.open(f"{a.dataset}/{task}/fts.txt.gz", "rb") as s, open(fts, "wb") as d:
        d.write(s.read())
    lo = f"label_order_file(filename={of},leftover=label_order_linear())"
    cmd = [a.downward, "--transform", f"load_fts(filename={fts})", "--search",
           f"sat(encoder={BDD.format(order=lo)},length_strategy=one_by_one())"]
    def lim():
        resource.setrlimit(resource.RLIMIT_AS, (a.memory_mb << 20, a.memory_mb << 20))
        resource.setrlimit(resource.RLIMIT_CPU, (a.time_limit, a.time_limit + 5))
    t0 = time.time()
    with open(a.dummy_sas) as sas:
        r = subprocess.run(cmd, stdin=sas, capture_output=True, text=True, cwd=f"{a.out}/work", preexec_fn=lim)
    os.unlink(fts)
    log = r.stdout
    sat = re.findall(r"STEP \d+ length (\d+) SAT", log)
    steps = re.findall(r"STEP \d+ length (\d+) (?:UNSAT|TIMEOUT)", log)
    st = re.findall(r"STEP \d+ length \d+ \w+ time (\S+)s", log)
    return dict(task=task, order=name, horizon=int(sat[-1]) if sat else None,
                max_unsat=max(map(int, steps)) if steps else 0, rc=r.returncode,
                search_time=round(sum(float(x) for x in st), 3), wall=round(time.time() - t0, 1),
                bdd_failed="construction_failed" in log)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks"); ap.add_argument("out")
    ap.add_argument("--downward", required=True); ap.add_argument("--dummy-sas", required=True)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--time-limit", type=int, default=60)
    ap.add_argument("--memory-mb", type=int, default=1700)
    a = ap.parse_args()
    for d in ("orders", "work"):
        os.makedirs(f"{a.out}/{d}", exist_ok=True)
    res = f"{a.out}/results.jsonl"
    done = set()
    if os.path.exists(res):
        for l in open(res):
            r = json.loads(l); done.add((r["task"], r["order"]))
    tasks = [l.strip() for l in open(a.tasks) if l.strip()]
    jobs = []
    for i, t in enumerate(tasks):
        os_ = orders_for(f"{a.dataset}/{t}")
        bound = os_.pop("_ff_bound", None)
        with lock, open(f"{a.out}/bounds.jsonl", "a") as f:
            f.write(json.dumps({"task": t, "ff_bound": bound}) + "\n")
        for name, order in os_.items():
            if (t, name) not in done:
                jobs.append((i, t, name, order))
    def job(j):
        r = run(*j, a)
        with lock, open(res, "a") as f:
            f.write(json.dumps(r) + "\n")
        print(json.dumps(r), flush=True)
    with ThreadPoolExecutor(a.jobs) as ex:
        list(ex.map(job, jobs))


if __name__ == "__main__":
    main()
