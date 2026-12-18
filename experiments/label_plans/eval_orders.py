#!/usr/bin/env python3
"""
Runs label orders (complete order files, one per task) on the -shr dumps of the label-plan
dataset with sigma_sat and one_by_one(), i.e. measures the exact horizon each order allows:

  sigma      plain sigma: its horizons equal R2E's (bdd_sat full) under the same order
  sigma_bs   sigma with the best block method (blocks + shift, commute_order=3)

Order sources: NAME=DIR, DIR/<task lower-case>.txt; "gc2d" = the dataset's gc2d_order.txt.
Resumable: one result line per (task, order, encoder) in OUT/results.jsonl.

Usage: eval_orders.py DATASET TASKS OUT --orders gc2d merged=DIR ... [--encoders sigma sigma_bs]
       --downward BIN --dummy-sas SAS [--jobs 2] [--time-limit 60] [--memory-mb 1700]
"""
import argparse, gzip, json, os, re, resource, subprocess, threading, time
from concurrent.futures import ThreadPoolExecutor

BLOCKS = "factor_groups=true,factor_groups_exact=true,group_compact=true,group_max=1000,"
ENCODERS = {"sigma": "sigma_sat(label_order={o})",
            "sigma_bs": "sigma_sat(commute_order=3," + BLOCKS + "label_order={o})",
            "sigma_shift": "sigma_sat(commute_order=3,label_order={o})",
            "sigma_b": "sigma_sat(" + BLOCKS + "label_order={o})"}
lock = threading.Lock()


def order_file(a, name, src, task):
    if name == "gc2d":
        f = f"{a.out}/gc2d_orders/{task.lower()}.txt"
        if not os.path.exists(f):
            order = open(f"{a.dataset}/{task}/gc2d_order.txt").read().split()
            open(f, "w").write("\n".join(order) + "\n")
        return f
    return f"{src}/{task.lower()}.txt"


def run(task, name, src, enc, a):
    of = order_file(a, name, src, task)
    if not os.path.exists(of):
        return dict(task=task, order=name, encoder=enc, horizon=None, missing=True)
    # lower case: the planner's option parser lower-cases the whole --transform string
    fts = f"{a.out}/work/{task}.{name}.{enc}.fts".lower()
    with gzip.open(f"{a.dataset}/{task}/fts.txt.gz", "rb") as s, open(fts, "wb") as d:
        d.write(s.read())
    lo = f"label_order_file(filename={of},leftover=label_order_linear())"
    cmd = [a.downward, "--transform", f"load_fts(filename={fts})", "--search",
           f"sat(encoder={ENCODERS[enc].format(o=lo)},length_strategy=one_by_one())"]
    def lim():
        resource.setrlimit(resource.RLIMIT_AS, (a.memory_mb << 20, a.memory_mb << 20))
        resource.setrlimit(resource.RLIMIT_CPU, (a.time_limit, a.time_limit + 5))
    t0 = time.time()
    with open(a.dummy_sas) as sas:
        r = subprocess.run(cmd, stdin=sas, capture_output=True, text=True, cwd=f"{a.out}/work", preexec_fn=lim)
    os.unlink(fts)
    log = r.stdout
    sat = re.findall(r"STEP \d+ length (\d+) SAT", log)
    unsat = re.findall(r"STEP \d+ length (\d+) UNSAT", log)
    st = re.findall(r"STEP \d+ length \d+ \w+ time (\S+)s", log)
    steps = [dict(length=int(m[0]), result=m[1], time=float(m[2]), clauses=int(m[3]), encode=float(m[4]),
                  solve=float(m[5]), conflicts=int(m[6]))
             for m in re.findall(r"STEP \d+ length (\d+) (\w+) time (\S+)s clauses (\d+) vars \d+.*? encode_time (\S+) "
                                 r"solve_time (\S+) conflicts (\d+)", log)]
    return dict(task=task, order=name, encoder=enc, horizon=int(sat[-1]) if sat else None, steps=steps,
                max_unsat=max(map(int, unsat)) if unsat else 0, rc=r.returncode,
                search_time=round(sum(float(x) for x in st), 3), wall=round(time.time() - t0, 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks"); ap.add_argument("out")
    ap.add_argument("--orders", nargs="+", required=True)
    ap.add_argument("--encoders", nargs="+", default=["sigma", "sigma_bs"])
    ap.add_argument("--downward", required=True); ap.add_argument("--dummy-sas", required=True)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--time-limit", type=int, default=60)
    ap.add_argument("--memory-mb", type=int, default=1700)
    a = ap.parse_args()
    for d in ("work", "gc2d_orders"):
        os.makedirs(f"{a.out}/{d}", exist_ok=True)
    res = f"{a.out}/results.jsonl"
    done = set()
    if os.path.exists(res):
        for l in open(res):
            r = json.loads(l); done.add((r["task"], r["order"], r["encoder"]))
    srcs = [(o.split("=", 1) + [None])[:2] for o in a.orders]
    tasks = [l.strip() for l in open(a.tasks) if l.strip()]
    jobs = [(t, n, s, e) for t in tasks for n, s in srcs for e in a.encoders if (t, n, e) not in done]
    def job(j):
        r = run(*j, a)
        with lock, open(res, "a") as f:
            f.write(json.dumps(r) + "\n")
    with ThreadPoolExecutor(a.jobs) as ex:
        list(ex.map(job, jobs))


if __name__ == "__main__":
    main()
