#!/usr/bin/env python3
"""
Runs validate_task.py for every task with a dump, JOBS at a time, each in its own process with an
address-space limit (a task that does not fit is recorded and skipped). Resumable: tasks with a
meta.json are skipped. Writes OUT/index.csv and OUT/status.csv.

Usage: validate_all.py STEP1 RAW OUT [--jobs 2] [--memory-mb 2000]
"""
import argparse, csv, json, os, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("step1")
    ap.add_argument("raw")
    ap.add_argument("out")
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--memory-mb", type=int, default=2000)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    tasks = sorted(f[:-len(".fts.gz")] for f in os.listdir(f"{a.step1}/shr") if f.endswith(".fts.gz"))
    # small dumps first
    tasks.sort(key=lambda t: os.path.getsize(f"{a.step1}/shr/{t}.fts.gz"))
    status = open(f"{a.out}/status.csv", "a")

    def run(t):
        if os.path.exists(f"{a.out}/{t}/meta.json"):
            return
        t0 = time.time()
        r = subprocess.run(["prlimit", f"--as={a.memory_mb * 1024 * 1024}", sys.executable,
                            f"{HERE}/validate_task.py", t, a.step1, a.raw, a.out],
                           capture_output=True, text=True)
        state = "ok" if r.returncode == 0 else ("memory" if "MemoryError" in r.stderr else f"error {r.returncode}")
        status.write(f"{t},{state},{time.time() - t0:.1f}\n")
        status.flush()
        if state != "ok":
            print(t, state, r.stderr.strip().splitlines()[-1:] if r.stderr else "", flush=True)

    with ThreadPoolExecutor(a.jobs) as ex:
        list(ex.map(run, tasks))
    rows = []
    for t in sorted(os.listdir(a.out)):
        m = f"{a.out}/{t}/meta.json"
        if os.path.exists(m):
            meta = json.load(open(m))
            meta["valid_by_kind"] = json.dumps(meta["valid_by_kind"])
            rows.append(meta)
    if rows:
        with open(f"{a.out}/index.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    print("tasks", len(tasks), "validated", len(rows))


if __name__ == "__main__":
    main()
