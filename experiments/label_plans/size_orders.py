#!/usr/bin/env python3
"""
Compactness of the sigma encoding under a label order: encodes one time step (one_by_one with
maximum_length=1) on the -shr dump and records clauses and variables of that step, the sigma layer
variables (SIGMASTAT) and the number of blocks (SIGMAGROUPS). Same order sources as eval_orders.py.

  sigma      plain sigma
  sigma_bs   sigma with blocks + shift (the best block method)

Usage: size_orders.py DATASET TASKS OUT --orders gc2d NAME=DIR ... [--encoders sigma_bs]
       --downward BIN --dummy-sas SAS [--time-limit 120] [--memory-mb 1700]
"""
import argparse, gzip, json, os, re, resource, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from eval_orders import ENCODERS, order_file


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks"); ap.add_argument("out")
    ap.add_argument("--orders", nargs="+", required=True)
    ap.add_argument("--encoders", nargs="+", default=["sigma_bs"])
    ap.add_argument("--downward", required=True); ap.add_argument("--dummy-sas", required=True)
    ap.add_argument("--time-limit", type=int, default=120)
    ap.add_argument("--memory-mb", type=int, default=1700)
    a = ap.parse_args()
    for d in ("work", "gc2d_orders"):
        os.makedirs(f"{a.out}/{d}", exist_ok=True)
    res = f"{a.out}/sizes.jsonl"
    done = set()
    if os.path.exists(res):
        for l in open(res):
            r = json.loads(l); done.add((r["task"], r["order"], r["encoder"]))
    srcs = [(o.split("=", 1) + [None])[:2] for o in a.orders]
    for t in [l.strip() for l in open(a.tasks) if l.strip()]:
        for name, src in srcs:
            for enc in a.encoders:
                if (t, name, enc) in done:
                    continue
                of = order_file(a, name, src, t)
                rec = dict(task=t, order=name, encoder=enc)
                if not os.path.exists(of):
                    rec["missing"] = True
                else:
                    fts = f"{a.out}/work/{t}.fts"
                    with gzip.open(f"{a.dataset}/{t}/fts.txt.gz", "rb") as s, open(fts, "wb") as d:
                        d.write(s.read())
                    lo = f"label_order_file(filename={of},leftover=label_order_linear())"
                    cmd = [a.downward, "--transform", f"load_fts(filename={fts})", "--search",
                           f"sat(encoder={ENCODERS[enc].format(o=lo)},length_strategy=one_by_one(maximum_length=1))"]
                    def lim():
                        resource.setrlimit(resource.RLIMIT_AS, (a.memory_mb << 20, a.memory_mb << 20))
                        resource.setrlimit(resource.RLIMIT_CPU, (a.time_limit, a.time_limit + 5))
                    with open(a.dummy_sas) as sas:
                        r = subprocess.run(cmd, stdin=sas, capture_output=True, text=True, cwd=f"{a.out}/work",
                                           preexec_fn=lim)
                    os.unlink(fts)
                    log = r.stdout
                    m = re.search(r"STEP 0 length 1 \w+ time \S+ clauses (\d+) vars (\d+)", log)
                    if m:
                        rec["clauses"], rec["vars"] = int(m[1]), int(m[2])
                    m = re.search(r"SIGMASTAT sigma_vars_per_step (\d+)", log)
                    if m:
                        rec["sigma_vars"] = int(m[1])
                    m = re.search(r"SIGMAGROUPS groups (\d+)", log)
                    if m:
                        rec["groups"] = int(m[1])
                    m = re.search(r"SIGMAGROUPS factor_blocks (\d+) label_factor_entries (\d+)", log)
                    if m:
                        rec["factor_blocks"], rec["label_factor_entries"] = int(m[1]), int(m[2])
                    rec["rc"] = r.returncode
                with open(res, "a") as f:
                    f.write(json.dumps(rec) + "\n")


if __name__ == "__main__":
    main()
