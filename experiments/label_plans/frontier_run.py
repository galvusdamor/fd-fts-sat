#!/usr/bin/env python3
"""
FF + preferred operators (lazy greedy) for a few seconds on the -shr dump of each task. If it finds
a plan, the plan is kept; otherwise the planner's frontier plan: the path to the evaluated node with
the lowest FF value (ties: larger g), written by the lazy search on its time limit (branch
label-orders). Output OUT/<task>.txt (label ids, header line with kind/h/g), OUT/runs.jsonl, and
OUT/<task>.plateau: the paths to *all* evaluated nodes with the lowest h (at most 1000; '; path N' lines).

Usage: frontier_run.py DATASET TASKS OUT --downward BIN --dummy-sas SAS [--max-time 10] [--jobs 2]
"""
import argparse, gzip, json, os, re, resource, subprocess, tempfile, threading
from concurrent.futures import ThreadPoolExecutor

lock = threading.Lock()


def run(t, a):
    out = f"{a.out}/{t}.txt"
    if os.path.exists(out):
        return
    with tempfile.TemporaryDirectory(dir=a.workdir) as wd:
        fts = f"{wd}/t.fts"
        with gzip.open(f"{a.dataset}/{t}/fts.txt.gz", "rb") as s, open(fts, "wb") as d:
            d.write(s.read())
        cmd = [a.downward, "--internal-fts-plan-file", f"{wd}/plan.txt",
               "--transform", f"load_fts(filename={fts})",
               "--heuristic", "hff=ff(cost_type=one)",
               "--search", f"lazy_greedy([hff],preferred=[hff],cost_type=one,max_time={a.max_time})"]
        def lim():
            resource.setrlimit(resource.RLIMIT_AS, (a.memory_mb << 20, a.memory_mb << 20))
            resource.setrlimit(resource.RLIMIT_CPU, (int(a.max_time) + 120, int(a.max_time) + 125))
        with open(a.dummy_sas) as sas:
            r = subprocess.run(cmd, stdin=sas, capture_output=True, text=True, cwd=wd, preexec_fn=lim)
        rec = {"task": t, "rc": r.returncode}
        m = re.search(r"Search time: (\S+)s", r.stdout)
        rec["search_time"] = float(m[1]) if m else None
        src = None
        if os.path.exists(f"{wd}/plan.txt"):
            src, rec["kind"] = f"{wd}/plan.txt", "plan"
        elif os.path.exists(f"{wd}/plan.txt.frontier"):
            src, rec["kind"] = f"{wd}/plan.txt.frontier", "frontier"
            hdr = open(src).readline()
            m = re.search(r"h (\d+) g (\d+)", hdr)
            if m:
                rec["h"], rec["g"] = int(m[1]), int(m[2])
        else:
            rec["kind"] = "none"
        if os.path.exists(f"{wd}/plan.txt.plateau"):
            import shutil
            shutil.copy(f"{wd}/plan.txt.plateau", f"{a.out}/{t}.plateau")
            rec["plateau"] = sum(1 for l in open(f"{wd}/plan.txt.plateau") if l.startswith("; path"))
        if src:
            labels = [l.strip() for l in open(src) if l.strip() and not l.startswith(";")]
            rec["length"] = len(labels)
            open(out, "w").write(f"; {rec['kind']} {json.dumps(rec)}\n" + "\n".join(labels) + "\n")
        else:
            open(out, "w").write(f"; none {json.dumps(rec)}\n")
    with lock, open(f"{a.out}/runs.jsonl", "a") as f:
        f.write(json.dumps(rec) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset"); ap.add_argument("tasks"); ap.add_argument("out")
    ap.add_argument("--downward", required=True); ap.add_argument("--dummy-sas", required=True)
    ap.add_argument("--max-time", type=float, default=10)
    ap.add_argument("--memory-mb", type=int, default=1700)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--workdir", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    tasks = [l.strip() for l in open(a.tasks) if l.strip()]
    with ThreadPoolExecutor(a.jobs) as ex:
        list(ex.map(lambda t: run(t, a), tasks))


if __name__ == "__main__":
    main()
