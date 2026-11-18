#!/usr/bin/env python3
"""
Adds operator plans of a separate planner run (e.g. the laptop LAMA run, PLANS/<task>/sas_plan.N)
to the harvested raw plans (RAW/<task>.jsonl, the format of harvest_archives.py), so that
validate_task.py maps them to label plans and checks them on the dump. Already imported plans
(same archive and run) are skipped. Prints the tasks that got new plans (rerun validate_task.py on
them after removing their meta.json).

Usage: import_plans.py PLANS RAW --archive NAME --algorithm NAME
"""
import argparse, json, os


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plans")
    ap.add_argument("raw")
    ap.add_argument("--archive", required=True)
    ap.add_argument("--algorithm", required=True)
    a = ap.parse_args()
    for t in sorted(os.listdir(a.plans)):
        rawf = f"{a.raw}/{t}.jsonl"
        seen = set()
        if os.path.exists(rawf):
            for line in open(rawf):
                r = json.loads(line)
                seen.add((r["archive"], r["run"]))
        new = []
        for p in sorted(os.listdir(f"{a.plans}/{t}")):
            if (a.archive, p) in seen:
                continue
            ops = [l.strip()[1:-1] for l in open(f"{a.plans}/{t}/{p}") if l.startswith("(")]
            new.append({"archive": a.archive, "run": p, "algorithm": a.algorithm, "revision": "",
                        "label_steps": None, "operators": ops})
        if new:
            with open(rawf, "a") as f:
                for r in new:
                    f.write(json.dumps(r) + "\n")
            print(t)


if __name__ == "__main__":
    main()
