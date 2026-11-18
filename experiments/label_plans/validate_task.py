#!/usr/bin/env python3
"""
End check of the label-plan dataset for one task: all its plans -- operator plans and logged label
plans from lab run archives (harvest_archives.py), and the FF plan of dump_and_ff.py -- replayed
on the task's -shr dump.

  operator plans  operators -> transformed labels via the label map (operator -> atomic label ->
                  label after each reduction step; -1: internal after the transformation, dropped),
                  then replayed as a sequence
  label plans     only meaningful where the run's label numbering is the dump's; replayed with a
                  search for the order inside each step (harvest.Replay.serialise)
  FF plan         label ids of the dump itself, replayed as a sequence

Writes OUT/<task>/plans.jsonl (one distinct valid label sequence per line with all its sources,
then one line per invalid plan with the reason) and OUT/<task>/meta.json.

Usage: validate_task.py TASK STEP1 RAW OUT [--budget 20000]
  STEP1: dump_and_ff.py output (shr/, labelmap/, ff/); RAW: harvest_archives.py output
"""
import argparse, gzip, json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harvest import Replay
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fts_dumps"))
from fts_lib import read_fts


def read_label_map(path):
    steps, names, mode = [], {}, None
    with gzip.open(path, "rt") as f:
        for line in f:
            line = line.rstrip("\n")
            if line.startswith("; step"):
                steps.append({}); mode = "map"; continue
            if line.startswith("; names"):
                mode = "names"; continue
            a, b = line.split(" ", 1)
            if mode == "map":
                steps[-1][int(a)] = int(b)
            elif mode == "names":
                names[b.strip().lower()] = int(a)
    def label(op):
        l = names.get(op.strip().lower())
        if l is None:
            return None
        for st in steps:
            l = st.get(l, -1)
            if l < 0:
                return -1
        return l
    return label


def transformation_of(algorithm):
    t = algorithm.rsplit("-", 1)[-1] if "-" in algorithm else "?"
    h2 = "h2pre" if "h2pre" in algorithm else ("h2info" if "h2info" in algorithm else "")
    return t, h2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("step1")
    ap.add_argument("raw")
    ap.add_argument("out")
    ap.add_argument("--budget", type=int, default=20000)
    a = ap.parse_args()
    t = a.task
    dump = f"{a.step1}/shr/{t}.fts.gz"
    lmap = f"{a.step1}/labelmap/{t}.txt.gz"
    od = f"{a.out}/{t}"
    os.makedirs(od, exist_ok=True)
    fts = read_fts(dump)
    rp = Replay(fts)
    label = read_label_map(lmap) if os.path.exists(lmap) else None
    valid = {}       # sequence -> record
    invalid = []
    def add(seq_steps, source, sequential):
        steps = [[l] for l in seq_steps] if sequential else seq_steps
        if any(not 0 <= l < fts.L for s in steps for l in s):
            # another numbering (e.g. a -ntr run): the replay would take unknown ids for no-ops
            invalid.append(dict(source, reason="label out of range", length=sum(len(s) for s in steps)))
            return
        seq, budget_hit = rp.serialise(steps, a.budget)
        if seq is None:
            invalid.append(dict(source, reason="search budget" if budget_hit else "replay fails",
                                length=sum(len(s) for s in steps)))
            return
        rec = valid.setdefault(tuple(seq), {"sequence": seq, "length": len(seq), "steps": None, "sources": []})
        if not sequential and (rec["steps"] is None or len(steps) < len(rec["steps"])):
            rec["steps"] = steps   # the step structure of a parallel plan (fewest steps kept)
        rec["sources"].append(source)
    # FF plan of dump_and_ff
    ff = f"{a.step1}/ff/{t}.txt"
    if os.path.exists(ff):
        seq = [int(x) for x in open(ff) if x.strip() and not x.startswith(";")]
        add(seq, {"kind": "ff_labels", "algorithm": "ff_pref", "transformation": "shr", "h2": ""}, True)
    # plans of the lab runs
    rawf = f"{a.raw}/{t}.jsonl"
    if os.path.exists(rawf):
        for line in open(rawf):
            r = json.loads(line)
            tr, h2 = transformation_of(r["algorithm"])
            src = {"archive": r["archive"], "run": r["run"], "algorithm": r["algorithm"],
                   "revision": r["revision"], "transformation": tr, "h2": h2}
            if r["operators"] and label:
                labels = [label(o) for o in r["operators"]]
                if any(l is None for l in labels):
                    invalid.append(dict(src, kind="operators", reason="operator not in the label map",
                                        length=len(labels)))
                else:
                    add([l for l in labels if l >= 0], dict(src, kind="operators"), True)
            if r["label_steps"]:
                add(r["label_steps"], dict(src, kind="label_steps"), False)
    with open(f"{od}/plans.jsonl", "w") as f:
        for rec in valid.values():
            f.write(json.dumps(dict(rec, valid=True)) + "\n")
        for rec in invalid:
            f.write(json.dumps(dict(rec, valid=False)) + "\n")
    kinds = {}
    for rec in valid.values():
        for s in rec["sources"]:
            kinds[s["kind"]] = kinds.get(s["kind"], 0) + 1
    meta = {"task": t, "factors": fts.F, "labels": fts.L, "distinct_valid": len(valid),
            "valid_plans": sum(len(r["sources"]) for r in valid.values()), "invalid_plans": len(invalid),
            "valid_by_kind": kinds,
            "invalid_label_steps": sum(1 for r in invalid if r.get("kind") == "label_steps"),
            "invalid_operators": sum(1 for r in invalid if r.get("kind") == "operators"),
            "min_length": min((r["length"] for r in valid.values()), default=None),
            "min_horizon": min((len(r["steps"]) for r in valid.values() if r["steps"]), default=None)}
    json.dump(meta, open(f"{od}/meta.json", "w"), indent=1)
    for name, src in [("fts.txt.gz", dump), ("labelmap.txt.gz", lmap)]:
        link = f"{od}/{name}"
        if os.path.exists(src) and not os.path.lexists(link):
            os.symlink(os.path.abspath(src), link)
    print(json.dumps(meta))


if __name__ == "__main__":
    main()
