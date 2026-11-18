#!/usr/bin/env python3
"""
Plan-optimal label orders for the label-plan dataset, and how the goal-chains order compares.

Under R2E (bdd_sat(one_step_only=false)) a label plan a_1..a_m fits into 1 + #breaks time steps,
a break being a consecutive pair that is not increasing in the label order (two equal consecutive
labels always are one). The order minimising the breaks of one plan is a minimum feedback arc set
of the multigraph of consecutive pairs (optimal_label_order.py). Here it is solved per strongly
connected component of that graph: arcs between components never need a break when the
components are placed in topological order, so only the arcs inside components count. A
component of at most --exact-max labels is solved exactly (MaxSAT as in optimal_label_order.py,
one kissat call per bound, within --time-limit per plan); a larger one, or one that runs out of
time, gets the first-occurrence order improved by sifting, and the plan is marked not optimal.

Per task (OUT/<task>/, next to plans.jsonl):
  gc2d_order.txt   the deterministic goal-chains v2 order (GC2D of the sigma cluster runs) of the
                   dump, from the planner (SIGMAORDER line); GOALCHAINS line in gc2d.log
  orders.jsonl     one line per distinct valid plan (same order as plans.jsonl):
                   length, distinct, fixed (equal consecutive labels), sccs, largest_scc,
                   breaks_first / breaks_gc2d / breaks_opt (horizon = 1 + breaks), optimal,
                   time, order (the plan's labels in an optimal order)
  orders_meta.json summary (min horizon over plans per order, ...)

Usage: optimal_orders.py DATASET [--tasks LIST] [--jobs 2] [--memory-mb 1800] ...
  DATASET: the ipc/ directory of the dataset (task dirs with plans.jsonl and fts.txt.gz)
"""
import argparse, gzip, json, os, resource, subprocess, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from optimal_label_order import CNF, solve

GC2D = ("label_order_goal_chains(ancestor_depth=2,goal_pairs=2,leftover_layer=true,state_budget=200000,"
        "max_states=20000,exact_time_limit=-1,exact_conflicts=20000,exact_max_calls=10)")


# --- plan-optimal orders -------------------------------------------------------------------------

def breaks_of(pos, plan):
    return sum(1 for a, b in zip(plan, plan[1:]) if a == b or pos[a] >= pos[b])


def sccs(nodes, succ):
    """Tarjan, iterative; components in reverse topological order."""
    index, low, on, st, out, cnt = {}, {}, set(), [], [], 0
    for root in nodes:
        if root in index:
            continue
        work = [(root, iter(succ.get(root, ())))]
        index[root] = low[root] = cnt; cnt += 1; st.append(root); on.add(root)
        while work:
            v, it = work[-1]
            for w in it:
                if w not in index:
                    index[w] = low[w] = cnt; cnt += 1; st.append(w); on.add(w)
                    work.append((w, iter(succ.get(w, ()))))
                    break
                if w in on:
                    low[v] = min(low[v], index[w])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[v])
                if low[v] == index[v]:
                    comp = []
                    while True:
                        w = st.pop(); on.discard(w); comp.append(w)
                        if w == v:
                            break
                    out.append(comp)
    return out


def arc_cost(order, arcs):
    pos = {l: i for i, l in enumerate(order)}
    return sum(w for (a, b), w in arcs.items() if pos[a] >= pos[b])


def sift(order, arcs, rounds=3):
    """Move each label to its best position, while that helps (local search for large components)."""
    out_w, in_w = {}, {}
    for (a, b), w in arcs.items():
        out_w.setdefault(a, {})[b] = w
        in_w.setdefault(b, {})[a] = w
    order = list(order)
    for _ in range(rounds):
        improved = False
        for l in list(order):
            rest = [x for x in order if x != l]
            # cost of l at position p: arcs l->x with x before p, plus arcs x->l with x at/after p
            outs, ins = out_w.get(l, {}), in_w.get(l, {})
            cost = sum(ins.values())          # p = 0: every x->l is backward
            best_p, best_c = 0, cost
            for p, x in enumerate(rest, 1):   # moving l past x
                cost += outs.get(x, 0) - ins.get(x, 0)
                if cost < best_c:
                    best_p, best_c = p, cost
            cur = order.index(l)
            cur_c = sum(ins.get(x, 0) for x in order[cur + 1:]) + sum(outs.get(x, 0) for x in order[:cur])
            if best_c < cur_c:
                order = rest[:best_p] + [l] + rest[best_p:]
                improved = True
        if not improved:
            break
    return order


def exact_component(comp_order, arcs, ub, kissat, deadline, workdir):
    """Minimum feedback arc set of one component; (order, cost, proven)."""
    labels = sorted(comp_order)
    n = len(labels)
    idx = {l: i for i, l in enumerate(labels)}
    cnf = CNF()
    var = {}
    for i in range(n):
        for j in range(i + 1, n):
            var[(i, j)] = cnf.var()

    def bef(x, y):
        i, j = idx[x], idx[y]
        return var[(i, j)] if i < j else -var[(j, i)]
    for i in range(n):
        for j in range(i + 1, n):
            for k in range(j + 1, n):
                ij, jk, ik = var[(i, j)], var[(j, k)], var[(i, k)]
                cnf.add(-ij, -jk, ik)
                cnf.add(ij, jk, -ik)
    lits = []
    for (a, b), w in arcs.items():
        lits.extend([-bef(a, b)] * w)
    outputs = cnf.totalizer(lits)
    best_order, best = comp_order, ub
    while best > 0:
        remaining = deadline - time.time()
        if remaining <= 0:
            return best_order, best, False
        sat, model = solve(kissat, cnf, [[-outputs[best - 1]]], remaining, workdir)
        if sat is None:
            return best_order, best, False
        if not sat:
            return best_order, best, True
        def is_true(lit):
            return model.get(abs(lit), False) == (lit > 0)
        order = sorted(labels, key=lambda l: sum(1 for m in labels if m != l and is_true(bef(m, l))))
        c = arc_cost(order, arcs)
        assert c <= best - 1
        best_order, best = order, c
    return best_order, best, True


def optimal_order(plan, a, workdir):
    t0 = time.time()
    deadline = t0 + a.time_limit
    first, seen = [], set()
    for l in plan:
        if l not in seen:
            seen.add(l); first.append(l)
    fpos = {l: i for i, l in enumerate(first)}
    fixed = sum(1 for x, y in zip(plan, plan[1:]) if x == y)
    arcs = {}
    for x, y in zip(plan, plan[1:]):
        if x != y:
            arcs[(x, y)] = arcs.get((x, y), 0) + 1
    succ = {}
    for (x, y) in arcs:
        succ.setdefault(x, []).append(y)
    comps = sccs(first, succ)[::-1]           # topological order
    order, proven, largest, nontriv = [], True, 1, 0
    for comp in comps:
        if len(comp) == 1:
            order.extend(comp); continue
        nontriv += 1
        largest = max(largest, len(comp))
        cs = set(comp)
        carcs = {(x, y): w for (x, y), w in arcs.items() if x in cs and y in cs}
        start = sorted(comp, key=fpos.get)
        start = sift(start, carcs)
        ub = arc_cost(start, carcs)
        if ub == 0:
            order.extend(start); continue
        if len(comp) <= a.exact_max:
            o, c, p = exact_component(start, carcs, ub, a.kissat, deadline, workdir)
        else:
            o, c, p = start, ub, False
        order.extend(o)
        proven = proven and p
    pos = {l: i for i, l in enumerate(order)}
    return dict(length=len(plan), distinct=len(first), fixed=fixed, sccs=nontriv, largest_scc=largest,
                breaks_first=breaks_of(fpos, plan), breaks_opt=breaks_of(pos, plan), optimal=proven,
                time=round(time.time() - t0, 3)), order


# --- goal-chains order ---------------------------------------------------------------------------

def gc2d_order(task_dir, a, workdir):
    path = f"{task_dir}/gc2d_order.txt"
    if os.path.exists(path):
        return [int(x) for x in open(path).read().split()]
    fts = f"{workdir}/t.fts"
    with gzip.open(f"{task_dir}/fts.txt.gz", "rb") as s, open(fts, "wb") as d:
        d.write(s.read())
    cmd = [a.downward, "--transform", f"load_fts(filename={fts})", "--search",
           f"sat(encoder=sigma_sat(report_order=true,label_order={GC2D}),"
           "length_strategy=one_by_one(maximum_length=1))"]
    order, log = None, []
    with open(a.dummy_sas) as sas:
        p = subprocess.Popen(cmd, stdin=sas, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             cwd=workdir, preexec_fn=lambda: limit(a.memory_mb))
        timer = threading.Timer(a.order_time_limit, p.kill)   # the planner may be silent for long
        timer.start()
        try:
            for line in p.stdout:
                if line.startswith("GOALCHAINS"):
                    log.append(line)
                if line.startswith("SIGMAORDER"):
                    order = [int(x) for x in line.split()[1:]]
                    break
        finally:
            timer.cancel(); p.kill(); p.wait()
    os.unlink(fts)
    if order is None:
        return None
    open(path, "w").write(" ".join(map(str, order)) + "\n")
    open(f"{task_dir}/gc2d.log", "w").write("".join(log))
    return order


def limit(mb):
    resource.setrlimit(resource.RLIMIT_AS, (mb << 20, mb << 20))


# --- per task ------------------------------------------------------------------------------------

def run_task(t, a):
    td = f"{a.dataset}/{t}"
    if os.path.exists(f"{td}/orders_meta.json"):
        return t, None
    t0 = time.time()
    with tempfile.TemporaryDirectory(dir=a.workdir) as wd:
        gc2 = gc2d_order(td, a, wd)
        gpos = {l: i for i, l in enumerate(gc2)} if gc2 else None
        recs = []
        for line in open(f"{td}/plans.jsonl"):
            r = json.loads(line)
            if not r["valid"]:
                continue
            plan = r["sequence"]
            st, order = optimal_order(plan, a, wd)
            st["breaks_gc2d"] = breaks_of(gpos, plan) if gpos else None
            st["order"] = order
            recs.append(st)
    with open(f"{td}/orders.jsonl.part", "w") as f:
        for st in recs:
            f.write(json.dumps(st) + "\n")
    os.replace(f"{td}/orders.jsonl.part", f"{td}/orders.jsonl")
    def mn(k):
        v = [s[k] for s in recs if s[k] is not None]
        return 1 + min(v) if v else None
    meta = dict(task=t, plans=len(recs), gc2d=gc2 is not None,
                all_optimal=all(s["optimal"] for s in recs),
                min_horizon_first=mn("breaks_first"), min_horizon_gc2d=mn("breaks_gc2d"),
                min_horizon_opt=mn("breaks_opt"), time=round(time.time() - t0, 1))
    json.dump(meta, open(f"{td}/orders_meta.json", "w"), indent=1)
    return t, meta


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dataset")
    ap.add_argument("--tasks", help="file with task names (default: every task with a valid plan)")
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--memory-mb", type=int, default=1800, help="address space of the planner")
    ap.add_argument("--exact-max", type=int, default=150, help="largest component solved exactly")
    ap.add_argument("--time-limit", type=float, default=30, help="seconds of exact solving per plan")
    ap.add_argument("--order-time-limit", type=float, default=120, help="seconds for the GC2D order")
    ap.add_argument("--kissat", default=os.environ.get("KISSAT", "kissat"))
    ap.add_argument("--downward", required=True, help="the downward binary (release64)")
    ap.add_argument("--dummy-sas", required=True, help="any output.sas (load_fts replaces the task)")
    ap.add_argument("--workdir", required=True, help="scratch on the data disk (not / or tmpfs)")
    a = ap.parse_args()
    if a.tasks:
        tasks = [l.strip() for l in open(a.tasks) if l.strip()]
    else:
        tasks = []
        for t in sorted(os.listdir(a.dataset)):
            m = f"{a.dataset}/{t}/meta.json"
            if os.path.exists(m) and json.load(open(m))["distinct_valid"] > 0:
                tasks.append(t)
    # few plans first
    tasks.sort(key=lambda t: os.path.getsize(f"{a.dataset}/{t}/plans.jsonl"))
    done = 0
    def job(t):
        try:
            return run_task(t, a)
        except Exception as e:
            return t, f"error {type(e).__name__}: {e}"
    with ThreadPoolExecutor(a.jobs) as ex:
        for t, m in ex.map(job, tasks):
            done += 1
            if m is not None:
                print(f"[{done}/{len(tasks)}] {t}: {m if isinstance(m, str) else json.dumps(m)}", flush=True)


if __name__ == "__main__":
    main()
