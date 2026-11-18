#!/usr/bin/env python3
"""
Per task of the label-plan dataset, the label orders the planner computes on the -shr dump
(load_fts, no transformation), with what it knows about them:

  gc2d_hints.txt         GC2D's chain pairs (SIGMAHINTS "a>b": a directly before b in a goal chain)
  sigma_bs_order.txt     the final order of sigma with the best block method (blocks + shift,
                         commute_order=3), i.e. GC2D after the shift; under sigma (exact blocks)
                         the horizon of a plan is its R2E horizon under this order
  capture.log            GOALCHAINS / SIGMAGROUPS lines

Usage: capture_orders.py DATASET TASKS --downward BIN --dummy-sas SAS [--jobs 1] [--time-limit 120]
"""
import argparse, gzip, os, resource, subprocess, tempfile, threading
from concurrent.futures import ThreadPoolExecutor

GC2D = ("label_order_goal_chains(ancestor_depth=2,goal_pairs=2,leftover_layer=true,state_budget=200000,"
        "max_states=20000,exact_time_limit=-1,exact_conflicts=20000,exact_max_calls=10)")
BLOCKS = "factor_groups=true,factor_groups_exact=true,group_compact=true,group_max=1000,"
CONFIGS = {"gc2d": f"sigma_sat(report_order=true,label_order={GC2D})",
           "sigma_bs": f"sigma_sat(commute_order=3,{BLOCKS}report_order=true,label_order={GC2D})"}


def planner(a, fts, enc, workdir):
    cmd = [a.downward, "--transform", f"load_fts(filename={fts})", "--search",
           f"sat(encoder={enc},length_strategy=one_by_one(maximum_length=1))"]
    lines = {}
    with open(a.dummy_sas) as sas:
        p = subprocess.Popen(cmd, stdin=sas, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             cwd=workdir, preexec_fn=lambda: resource.setrlimit(
                                 resource.RLIMIT_AS, (a.memory_mb << 20, a.memory_mb << 20)))
        timer = threading.Timer(a.time_limit, p.kill)
        timer.start()
        try:
            for line in p.stdout:
                for key in ("GOALCHAINS", "SIGMAGROUPS", "SIGMAORDER", "SIGMAHINTS"):
                    if line.startswith(key):
                        lines[key] = line.rstrip("\n")
                if "SIGMAHINTS" in lines:
                    break
        finally:
            timer.cancel(); p.kill(); p.wait()
    return lines


def run(t, a):
    td = f"{a.dataset}/{t}"
    if os.path.exists(f"{td}/sigma_bs_order.txt"):
        return t, "done"
    with tempfile.TemporaryDirectory(dir=a.workdir) as wd:
        fts = f"{wd}/t.fts"
        with gzip.open(f"{td}/fts.txt.gz", "rb") as s, open(fts, "wb") as d:
            d.write(s.read())
        g = planner(a, fts, CONFIGS["gc2d"], wd)
        s = planner(a, fts, CONFIGS["sigma_bs"], wd)
    if "SIGMAHINTS" not in g or "SIGMAORDER" not in s:
        return t, "failed"
    open(f"{td}/gc2d_hints.txt", "w").write(" ".join(g["SIGMAHINTS"].split()[1:]) + "\n")
    open(f"{td}/capture.log", "w").write("\n".join(v for k, v in sorted(g.items()) if k != "SIGMAORDER") + "\n"
                                         + s.get("SIGMAGROUPS", "") + "\n")
    open(f"{td}/sigma_bs_order.txt", "w").write(" ".join(s["SIGMAORDER"].split()[1:]) + "\n")
    return t, "ok"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks")
    ap.add_argument("--downward", required=True); ap.add_argument("--dummy-sas", required=True)
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--time-limit", type=float, default=120)
    ap.add_argument("--memory-mb", type=int, default=1500)
    ap.add_argument("--workdir", required=True, help="scratch on the data disk")
    a = ap.parse_args()
    tasks = [l.strip() for l in open(a.tasks) if l.strip()]
    with ThreadPoolExecutor(a.jobs) as ex:
        for i, (t, st) in enumerate(ex.map(lambda t: run(t, a), tasks), 1):
            print(f"[{i}/{len(tasks)}] {t} {st}", flush=True)


if __name__ == "__main__":
    main()
