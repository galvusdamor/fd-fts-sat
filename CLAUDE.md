# CLAUDE.md — fd-fts-sat

Guidance for Claude Code (and humans) working in this repository.

## What this project is

A fork of **Fast Downward** that does **not** plan on the finite-domain (SAS+)
representation. Instead, `downward` reads `output.sas`, builds an atomic
**Factored Transition System (FTS)** from it, optionally runs a **task
transformation** (merge-and-shrink style: label reduction, shrinking, merging,
transition pruning), and then hands the resulting `FTSTask` to a search engine.
Plans are found on the transformed FTS and mapped back to the original task via
`g_plan_reconstruction`.

The research focus of this fork is **SAT-based planning on FTS**: encoding
bounded-length planning over a set of transition systems + labels into CNF and
solving it with kissat (Rintanen-style parallel length scheduling).

Key consequences for anyone working here:

* There is **no `SearchEngine` that works on FDR/`TaskProxy` in the usual FD
  sense**. Everything in `src/search/sat/` and the SAT engines works on
  `task_representation::FTSTask` (`fts->get_ts(i)`, `fts->get_num_labels()`,
  `TransitionSystem::get_transitions_with_label(l)`, `.src`/`.target`,
  `get_init_state()`, `get_goal_states()`, `is_relevant_label`,
  `is_selfloop_everywhere`, `isAlwaysSelfLoop`).
* A **`--transform` step is effectively mandatory** before search. Without it
  you get the atomic FTS (one factor per SAS+ variable), which is what the
  FTS benchmarks already are.
* The global `g_main_task` (`globals.h`) holds the *transformed* FTS; the
  `SATEncodingFactory` base ctor reads it directly.

## Repository layout (the parts that matter)

```
fast-downward.py, driver/         Python driver. --transform is *not* parsed here; it
                                  is passed through to the C++ binary. driver/aliases.py
                                  has FTS aliases (seq-agl-fts-ff, seq-opt-fts-sbd, ...).
build.py, build_configs.py        Build configs. DEFAULT = release64, DEBUG = debug64.
src/translate/                    Standard FD translator (PDDL -> output.sas).
src/search/planner.cc             main(): output.sas -> atomic FTS -> --transform -> search.
src/search/options/option_parser.cc  parses --transform / --search / --heuristic.
src/search/task_representation/   FTSTask, TransitionSystem, Labels, LabelEquivalenceRelation.
src/search/task_transformation/   Merge-and-shrink machinery used as a *transformation*
                                  (transform_merge_and_shrink, shrink_*, label reduction,
                                  plan_reconstruction).
src/search/sat/                   All SAT encodings + solver glue (see below).
src/search/search_engines/        sat_search, incremental_sat_search, rintanen_search
                                  (+ plugin_*.cc registering "sat", "incremental_sat",
                                  "rintanen").
src/search/task_utils/label_order_finder.*  Plugin type LabelOrderFinder
                                  (label_order_linear / _reverse / _random).
src/search/symbolic/, symbolic_pdbs/  Symbolic (BDD) search engines. Only these
                                  currently pull in CUDD.
src/search/cudd-3.0.0/            Vendored CUDD, built via ExternalProject in
                                  src/search/CMakeLists.txt.
experiments/                      Downward Lab experiment scripts (dated), parsers
                                  (sat_parser.py, fts_parser.py), cluster envs
                                  (snellius.py). Not part of the build.
Apptainer.*                       Container recipes used for IPC-style runs.
```

## Building

```bash
./build.py                 # release64 (default)
./build.py debug64         # debug; enables DEBUG(...) blocks and variable-name registry
./build.py release64 -j8
```

Things to know before building:

* **kissat is required and is NOT vendored.** `build_configs.py` passes
  `-DUSE_KISSAT=ON -DUSE_CUSTOM_KISSAT=ON -DSAT_DIR=<path> -DSAT_LIB=kissat`.
  The default `SAT_DIR` is a hard-coded developer path
  (`/home/alvaro/projects/joao/kissat-p/build`), so on any other machine you
  must override it. `build.py` already takes flags for this — do not edit
  `build_configs.py`:

  ```bash
  # the patched solver, needed for rintanen
  git clone -b p https://github.com/galvusdamor/kissat-p   # NOTE: branch 'p',
  cd kissat-p && ./configure && make                       # master has no patch
  ./build.py release64 -s/abs/path/to/kissat-p/build --custom-kissat -j8

  # stock kissat is enough for sat() and incremental_sat()
  ./build.py release64 -s/abs/path/to/kissat/build --kissat -j8
  ```

  `-s<dir>` sets `SAT_DIR`, `--custom-kissat` / `--kissat` set
  `USE_CUSTOM_KISSAT` on/off. Note the repo provides its own IPASIR shim in
  `sat/kissat.cpp` over kissat's native API, so the solver does not need to
  export `ipasir_*` itself.

  `rintanen_search.cc` calls `kissat_set_external_scheduler(...)`, which only
  exists on the `p` branch of the fork. With `--kissat`, `sat/kissat_dummy.cc`
  provides a stub that prints an explanation and exits, so `sat()` still works
  but `rintanen(...)` does not. Rintanen's threads are **cooperatively**
  scheduled (`run_mutex` in `SAT_Call_Data`): at most one runs at a time, so
  "parallel calls" means interleaved, not concurrent.
* The SAT plugin is `PLUGIN_SAT_SEARCH` (engines) and `SAT_SEARCH`
  (dependency-only library) in `src/search/DownwardFiles.cmake`. Add new
  encoding source files to the `SAT_SEARCH` `SOURCES` list; the extension `.cc`
  is implied.
* **CUDD is built whenever `PLUGIN_SYMBOLIC_ENABLED` *or*
  `PLUGIN_SAT_SEARCH_ENABLED` is set** (`src/search/CMakeLists.txt`, the
  `USE_CUDD` block). `bdd_sat` needs `cuddObj.hh`, and `SAT_SEARCH` does not
  depend on `SYMBOLIC`, so the stock `release64` config — which sets
  `-DPLUGIN_SYMBOLIC_SEARCH_ENGINE_ENABLED=FALSE` — used to leave the headers
  off the include path. The `ExternalProject` builds in-source under
  `src/search/cudd-3.0.0/` (gitignored) and needs `automake`/`autoconf`
  (`aclocal && autoheader && automake --add-missing && autoconf`). It adds
  roughly a minute to a clean build.
* Header include guards are hand-written and **collide**:
  `SEARCH_ALGORITHMS_SAT_SEARCH` is still used by both
  `sat/label_based_encoding.h` and `search_engines/sat_search.h`. Including
  both in one TU silently drops the second. (`sat/bdd_encoding.h` was moved off
  it to `SAT_BDD_ENCODING_H`.) Use unique guards in anything you touch.
* `enum encoding_type {SEQUENTIAL, SELF_LOOP_PARALLEL, CHAINS_PARALLEL}` is
  defined in both `sat/label_based_encoding.h` and
  `search_engines/rintanen_search.h`, inside `namespace sat_search`. Do not
  include both in the same TU.

## Running

Every run needs (1) a task, (2) a `--transform`, (3) a `--search`.

Canonical debug invocation used for development:

```bash
./fast-downward.py --debug \
  ../../domains/classical-domains/classical/parcprinter-08-strips/p01.pddl \
  --transform "transform_merge_and_shrink(shrink_strategy=shrink_weak_bisimulation(ignore_irrelevant_tau_groups=false),label_reduction=exact(max_time=300,atomic_fts=true,before_shrinking=true,before_merging=false),shrink_atomic_fts=true,run_main_loop=false,max_time=900,cost_type=one,prune_transitions_from_goal=true)" \
  --search "rintanen(encoder=label_sat(encoding=CHAINS_PARALLEL,use_self_loop_optimisation=true,use_label_group=false,use_empty_pillars=true,use_empty_rows=true,use_empty_cols=true,use_positive_one=true,use_ones_in_last_dimension=true,force_at_least_one_action=false),solver_quiet=true,length_strategy=by_iteration(),memory_limit_mb=3500,max_parallel_calls=20,scheduler_interval=1,schedule_formula_as_one=true)"
```

Notes:

* Domain/problem live outside the repo (`../../domains/classical-domains/...`
  relative to the repo root on the dev machine). Passing only the problem file
  works because the driver auto-detects `domain.pddl` / `domain_pXX.pddl`.
* `run_main_loop=false` means "shrink/label-reduce the atomic FTS but do not
  merge" — the typical setting for SAT encodings, which want many small
  factors, not one big product.
* The transformation above uses `cost_type=one`; SAT search is unit-cost /
  length-based anyway.
* Instances from the **FTS benchmarks** already are transformed FTS files; use
  them directly with the same `--search` and (usually) no further transform.
  They are plain `.sas` files laid out as `fts-tasks/<domain>/<instance>.sas`
  and reached through `$FTS_BENCHMARKS`; the lab scripts symlink each one into
  a run directory as `task.sas`. The set is 431 instances over six domains:
  `pancakes` and `burnt-pancakes` (100 each), `rubiks-cube` (100), `topspin`
  (100), `cavediving-adl14` (20) and `matrix-multiplication` (11); that is
  `common_setup.FTS_SUITE`.

  **They are not on Zenodo.** Record 20444380 for the IJCAI'26 paper is
  results only — logs, parsed properties and the experiment scripts — and its
  run directories contain `task.sas` merely as a dangling symlink into
  `~/benchmarks/fts-tasks/` on the cluster. Its README points at
  `aibasel/downward-benchmarks`, which is the PDDL suite and does not have
  these domains either. To run against the FTS benchmarks you need a copy of
  that `fts-tasks` directory from the cluster.

  Run them straight from the `.sas` file — no translator step, and the
  `--transform` is still yours to choose:

  ```bash
  ./fast-downward.py --plan-file /tmp/plan fts-tasks/pancakes/n5-p4.sas \
    --transform "cost(cost_type=one)" \
    --search "sat(encoder=bdd_sat(),length_strategy=one_by_one())"
  python3 experiments/validate_sas_plan.py fts-tasks/pancakes/n5-p4.sas /tmp/plan
  ```

  VAL cannot check these — there is no PDDL — hence
  `experiments/validate_sas_plan.py`.

  Without them, the nearest local substitute is the **atomic FTS**: run a PDDL
  task with `--transform "cost(cost_type=one)"` (the `-ntr` setting in the
  experiment scripts), which skips shrinking and leaves one factor per SAS+
  variable — many small factors, which is structurally what the FTS benchmarks
  look like.
* `--debug` builds and runs `debug64`, which prints registered SAT variable
  names (`sat_capsule::registerVariable`) — very useful when validating an
  encoding.
* Quick sanity check of the SAT stack without Rintanen's threads:
  `--search "sat(encoder=label_sat(...),length_strategy=one_by_one())"`.
* The same run with the BDD encoding — `bdd_sat()` defaults are usable as-is:

  ```bash
  --search "sat(encoder=bdd_sat(),length_strategy=one_by_one(),solver_quiet=true)"
  --search "sat(encoder=bdd_sat(one_step_only=false),length_strategy=one_by_one(),solver_quiet=true)"
  ```

* **Validate plans with VAL**, not just by reading "Solution found." The
  encodings each contain a manual FTS plan check in `extractSolution`, but
  that only checks the plan on the *transformed* task:

  ```bash
  ./fast-downward.py --plan-file /tmp/plan --sas-file /tmp/out.sas <problem> ...
  Validate <domain.pddl> <problem.pddl> /tmp/plan     # must print "Plan valid"
  ```

**Watch out for tasks the transformation solves on its own.** With the usual
shrink transformation the FTS can come out empty — `Main task: FTSTask with 0
variables, 0 labels` followed by `Task solved without search`. The planner then
reports a plan and "Solution found." without the search engine, let alone the
encoding, ever running. Of 32 first-instances tried, five behave this way:
`elevators-00-strips/s1-0`, `logistics00/adl-98-prob01`, `miconic/s1-0`,
`movie/prob01` and `zenotravel/pfile1`. Such a task tells you nothing about an
encoding, and because every encoder "agrees" on it, it is easy to mistake for
passing coverage. Grep the log for `Task solved without search` and discount
those runs.

A known rough edge, **pre-existing and not specific to any encoding**
(`label_sat` reproduces it identically), so don't chase it when a new encoding
seems to misbehave:

* `debug64` aborts on some tasks in the `FTSTask` constructor —
  `assert(distances.get_goal_distance(s) < numeric_limits<int>::max())`
  (`task_representation/fts_task.cc:87`), e.g. on parcprinter p01. Assertion
  coverage has to come from tasks that get past it.

When scripting validation, find the domain file the way the driver does
(`driver/util.py:find_domain_filename`): `domain.pddl`, else
**`basename[:3] + "-domain.pddl"`**, else `domain_<basename>`, else
`domain-<basename>`. Guessing `<problem>-domain.pddl` silently picks the wrong
file in e.g. `airport/` (`p01-airport1-p1.pddl` pairs with `p01-domain.pddl`),
and VAL then calls every plan invalid.

### Search engines and plugin names

| Plugin (`--search`) | File | What it does |
|---|---|---|
| `sat(...)` | `search_engines/sat_search.cc` | One SAT call per length, lengths from `length_strategy`. |
| `incremental_sat(...)` | `search_engines/incremental_sat_search.cc` | Reuses one solver; uses the `retractable` init/goal/`encodeStateEquals` API. |
| `rintanen(...)` | `search_engines/rintanen_search.cc` | Rintanen's Algorithm C: several lengths in parallel threads, kissat interrupted by an external scheduler. |

Both `sat` and `rintanen` take `encoder=<SATEncodingFactory>` and
`length_strategy=<LengthStrategy>` (`one_by_one()`, `by_iteration()`,
`constant(...)`).

| Encoder plugin | File | Notes |
|---|---|---|
| `label_sat(...)` | `sat/label_based_encoding.cc` | Main encoding (labels + states, matrix-based "row/col/pillar" optimisations via `FTSMatrix`). |
| `full_transitions_sat(...)` | `sat/full_transitions_encoding.cc` | One SAT var per (non-self-loop) transition. |
| `split_transitions_sat(...)` | `sat/split_transitions_encoding.cc` | Split transition variables. |
| `bdd_sat(...)` | `sat/bdd_encoding.cc` | BDDs per factor over the label variables, Tseitin-translated. See below. |

## Architecture of the SAT stack (post-refactor, Oct 2025)

```
SATEncodingFactory  (sat/sat_encoding.h)      one per --search, ctor reads g_main_task
  ├─ initialize()                              expensive, task-level precomputation (once)
  └─ createEncodingInstance(shared_ptr<sat_capsule>) -> unique_ptr<SATEncoding>
                                               one per SAT call / plan length
SATEncoding
  ├─ encode(fromTime, toTime)                  transition relation for steps fromTime..toTime
  ├─ encodeInit(fromTime, retractable)
  ├─ encodeGoal(toTime, retractable)
  ├─ encodeStateEquals(fromTime, toTime, retractable)   (incremental engine only)
  └─ extractSolution(initTime, time_step_order)
         -> tuple<PlanState, vector<PlanState>, vector<int> labels, set<int> timesteps>

Concrete hierarchy:
  SATEncoding
   └─ StateEncoding          (sat/state_encoding.*)     state vars per (time, ts, state),
                                                        exactly-one, init/goal encoding
       └─ LabelEncoding      (sat/label_encoding.*)     label vars per time, relevantLabels
           └─ CommonEncoding (sat/common_encoding.*)    template method encode():
                                                        generateAdditionalVariables ->
                                                        encode_transition ->
                                                        encode_frame_axioms;
                                                        shared extractSolution using
                                                        extractIntermediateStates()
               ├─ LabelBasedEncoding        (label_sat)
               └─ TransitionsEncoding
                    ├─ FullTransitionsEncoding
                    └─ SplitTransitionsEncoding
```

* **All clause emission goes through the `sat_capsule`**
  (`sat/sat_encoder.h`): `sat->new_variable()`, `sat->implies(a,b)`,
  `sat->atMostOne(v)`, `sat->atLeastOne(v)`, `sat->notAll(v)`,
  `sat->andImplies(...)`, `sat->impliesOr(...)`, chain encoders, etc. The
  capsule owns the `void* solver` (ipasir handle). **There are no longer free
  functions `atMostOne(solver, capsule, ...)` / `assertYes(solver, ...)` and no
  `reset_number_of_clauses()`; `sat_capsule` has no default ctor.**
* The **engine** owns the solver lifecycle: it calls `ipasir_init()`, wraps it
  in a `sat_capsule`, asks the factory for an encoding, calls
  `encodeInit(1,false)`, `encode(...)` for each step, `encodeGoal(len+1,false)`,
  then `ipasir_solve`, then `extractSolution`. Encodings **must not** create
  or solve their own solver.
* Timesteps are 1-based in the engine (`encodeInit(1, ...)`).
* `StateEncoding::allTimesStateVars[time][ts][state]` and
  `LabelEncoding`'s per-time label vars are the shared vocabulary; new
  encodings should reuse `getPreviousStateSATVar/getNextStateSATVar` rather
  than inventing parallel bookkeeping.
* Plugin registration pattern (options framework is the *old* FD
  `options::OptionParser`, not `plugins::Feature`):

  ```cpp
  static shared_ptr<SATEncodingFactory> _parse_xxx(options::OptionParser &parser) {
      parser.add_option<bool>("name", "doc", "default");
      options::Options opts = parser.parse();
      if (parser.dry_run()) return nullptr;
      return make_shared<XxxFactory>(opts);
  }
  static options::PluginShared<SATEncodingFactory> _plugin_xxx("xxx_sat", _parse_xxx);
  ```

  (`extern void add_options_to_feature(plugins::Feature&)` declarations in some
  headers are leftovers and unused.)

## The BDD encoding (`src/search/sat/bdd_encoding.{h,cc}`)

### Idea

For every factor (transition system) build BDDs over
`[factor-state vars | factor-next-state vars | one var per label]` that
describe which label sets, applied in a fixed **label order**, move the factor
from state `s` to state `ss` within one plan step (possibly several labels per
step — this is the parallelism). The BDDs are then Tseitin-translated into CNF
(`bdd_to_cnf`), shared across all time steps, and conditioned on the SAT state
variables of that step. Because several labels can fire per step and their
intermediate factor states are not encoded, `extractSolution` must
**reconstruct** intermediate states per factor by DFS over the transition
system (`bdd_state_reconstruction_dfs`).

See **Options** below for the modes this exposes.

### Status

Re-integrated and building (commits `270a9fc94`, `ac461fec3`). Registered as
the encoder plugin **`bdd_sat(...)`**. `label_sat` is untouched.

The file had been excluded from the build in `6f20300de` right after the
`SATEncodingFactory` refactor. It was not simply stale: it had never been
finished. Its `encode()` built a formula, called `ipasir_val()` on a solver
that had never been passed to `ipasir_solve()`, and discarded the extracted
plan (`// likely check_goal_and_set_plan with four arguments`). The port had
to supply the solution path, not just translate the old one.

Structure now mirrors `label_sat`:

```
BDDSATEncodingFactory  options, LabelOrderFinder, the Cudd manager, all BDD
                       construction and the node in-degrees. Once per --search.
BDDEncodingData        the result of that, shared read-only (shared_ptr<const>)
                       with every encoding instance.
BDDSATEncoding         one SAT call: label vars, Tseitin translation of the
                       factor BDDs, plan extraction with DFS state
                       reconstruction. Derives from LabelEncoding, so state
                       vars, exactly-one, encodeInit/encodeGoal come for free.
```

No frame axioms are emitted, and none are needed: constraining *every*
`(source,target)` pair — including impossible ones, whose BDD is `bddZero`
and which therefore emit `¬prev_s ∨ ¬next_ss` — already is the frame
constraint. `encodeStateEquals` is inherited from `StateEncoding` and is
correct, so `incremental_sat` is not specifically blocked (it cannot run
against kissat regardless, which has no `ipasir_assume`).

`tseitsinVars` is per encoding instance and is cleared per factor per time
step — it **must** be, since the Tseitin variable of a BDD node stands for
that node evaluated against *this* time step's label variables.

### Validation status

1846 runs, every plan checked — PDDL tasks with VAL, FTS tasks with
`experiments/validate_sas_plan.py` — with **no invalid plan and no assertion
failure anywhere**:

| batch | transform | runs | VALID | TIMEOUT |
|---|---|---:|---:|---:|
| 61 PDDL instances x 12 configs | `-shr` | 732 | 657 | 75 |
| 31 PDDL instances x 6 configs | `-ntr` (atomic FTS) | 186 | 173 | 13 |
| 58 FTS-benchmark instances x 8 configs x 2 | `-ntr` and `-shr` | 928 | 543 | 385 |

36 domains in total (30 PDDL + the six FTS-benchmark domains), `sat()` with
`one_by_one()` and `rintanen()` with `by_iteration()`, covering
`one_step_only`, `combinebdds`, `impltseitsin`, `omitforcedvariables`,
`bdd_size_limit`, `cutbdds` and the label orders. Timeouts are a 40s limit;
on the PDDL side the four worst (`hanoi/pfile11`, `grid/prob03`,
`freecell/pfile11`, `depot/pfile11`) time out for all twelve configurations,
`label_sat` included, and on the FTS side they concentrate in `rubiks-cube`
(124/160) and `cavediving-adl14` (94/160), which is task difficulty at 40s.

**On the FTS benchmarks `bdd_sat` beats `label_sat`**, which is the first
result that argues for the encoding rather than merely clearing it. Comparing
`bdd_sat(one_step_only=false)` against the `label_sat` chains baseline on the
same instance and transform:

| transform | both | only `bdd_full` | only `label_sat` | neither |
|---|---:|---:|---:|---:|
| `-ntr` | 33 | **5** | 2 | 18 |
| `-shr` | 35 | **4** | 0 | 19 |

With `-shr` the `bdd_full` coverage is a strict superset. `combinebdds=true` is
level with it (37/39 vs 38/39 solved). This is the opposite of the PDDL
picture, where `label_sat` is ahead — worth understanding before drawing
conclusions either way.

The DFS intermediate-state reconstruction — the part of `extractSolution` with
no counterpart in the other encodings — is exercised properly by
`one_step_only=false`, which packs several labels into one time step:
2.5 labels/step on gripper and driverlog, 4.5 on openstacks, 7.5 on
woodworking, 8.5 on freecell and 10 on ferry (a single time step holding the
whole plan). All VAL-valid.

Two instances where `bdd_sat` is clearly weaker than `label_sat` and worth
investigating: `mprime/prob03` (label 15 steps, `bdd_full` 88) and
`grid/prob01` (label 40, `rint_full` 58, most bdd configs time out).
Generally `bdd_full` finds *longer* plans than `label_sat` at the same number
of time steps — 82 longer vs 25 shorter vs 110 equal over the matrix — which
is the expected cost of packing more labels per step.

### Options (`bdd_sat(...)`)

| option | default | meaning |
|---|---|---|
| `one_step_only` | `true` | one real transition per factor per step (plus self loops) vs. the full all-pairs reachability DP over the label order |
| `combinebdds` | `false` | one BDD per factor over (state, next state, labels) vs. one BDD per (factor, s, ss) conditioned on the state vars |
| `combine_ite` | `false` | with `combinebdds`: build the factor BDD as if-then-else chains over the state variables instead of one-hot minterms (see "BDD encoding variants" below) |
| `bdd_size_limit` | `-1` | per-factor node budget; oversize `(s,ss)` BDDs fall back to the one-step BDD. Rejected with `one_step_only=true`, where it means nothing |
| `impltseitsin` | `true` | implicational instead of bi-implicational Tseitin |
| `omitforcedvariables` / `forcedvariablesthreshold` | `true` / `100` | skip Tseitin vars for nodes with in-degree ≤ threshold |
| `cutbdds` / `cut_mode` | `false` / `AND` | "cutting": conjoin each factor's BDDs with the projection of other factors' label sets. Modes `AND`, `AND_LIMITED` (keep only if not larger, `cut_limit_factor`), `RESTRICT` (care set, only along the factor order), `GLOBAL_AND`, `GLOBAL_AND_LIMITED`, `GLOBAL_RESTRICT` (conjunction of all factors, projected), `AND_CAPPED` (growth up to `cut_limit_factor`, kept even if larger) |
| `cut_min_overlap` | `0` | pairwise cutting only between factors sharing at least this fraction of the target's labels |
| `cube_encoding_max` | `-1` | BDDs with at most this many paths to 0 are encoded as one clause per path (no Tseitin variables) |
| `path_encoding` / `path_sharing` | `false` / `false` | path-based, domain-consistent translation (NNFPath) instead of Tseitin; with sharing, one path encoding per factor over all its (s, ss) BDDs |
| `label_implications` | `NONE` | add unit/binary label clauses implied by the BDDs: `UNCONDITIONAL` (per factor, all pairs), `PER_SOURCE` (conditioned on the source state), `BOTH` |
| `label_implications_max` / `_time_limit` / `_bicliques` | `-1` / `-1` / `false` | stop extraction at this many clauses / seconds (clauses found so far are kept); encode binary clauses by a greedy biclique cover |
| `coverbdds` | `false` | **diagnostic only**: reports always-true/false `state -> ±label` implications and does not change the formula |
| `label_order` | `label_order_linear()` | `LabelOrderFinder`; the step semantics, and the BDD variable order unless `bdd_variable_order` is given |
| `bdd_variable_order` / `bdd_reorder` | label order / `NONE` | BDD variable order independent of the label order; one-off or dynamic CUDD reordering |
| `force_at_least_one_action` | `false` | as elsewhere |

CUDD manager parameters (`cudd_init_nodes`, cache size, memory) are still
constants in the header marked `// TODO: read from command line arguments`.

### Bugs fixed during the port

Worth knowing about, because several of them would have silently produced
wrong measurements rather than crashes:

1. **`one_step_only` could not express an empty time step.** Every disjunct
   of the one-step BDDs forces its own label true — including the self-loop
   disjuncts — so a factor could never stay put unless some label fired. The
   formula was therefore UNSAT for *every horizon longer than the shortest
   one*. That silently breaks `by_iteration()`, `constant()` and rintanen's
   length scheduling, all of which probe non-consecutive lengths. A "no real
   transition" disjunct was added. Regression check: with
   `length_strategy=constant(plan_length=N)` on parcprinter p01, both
   `one_step_only` settings must be SAT for every `N >= 8`.
2. **The BDD variable order was not the label order.** The DP ran in
   `labelOrder` but indexed CUDD variables by label *id*
   (`bddVar(label + num_factor_vars)`), while `bdd_to_dot` labelled variable
   `i` as `labelOrder[i]`. Comparing label orders was thus measuring nothing
   about the variable order. There is now an explicit `labelToBDDVar`, and
   label order == BDD variable order as documented.
3. **`one_step_only` + `combinebdds=false` read the wrong structure.**
   `initialize()` filled only the one-step BDDs, `encode()` read the
   full-reachability ones, which were empty. Both now feed one structure.
4. **`tseitsinVars` / `node_indegree` were file-scope globals.** Tseitin ids
   are per capsule, so under `rintanen` — which interleaves encodings — they
   leaked between SAT calls. Note the threads are *cooperative*: only one
   runs at a time, so this was cross-contamination, not a data race, and it
   would have produced wrong formulas rather than a crash. `node_indegree`
   also accumulated across calls, drifting the `omitforcedvariables`
   decisions.
5. **`cutbdds` ran inside the per-factor loop**, recomputing its fixpoint
   once per factor and, on the first pass, over factors not yet built.
6. **`coverbdds` ended in `exit(0)`** and its result was never read.
7. **`bdd_size_limit`** is now rejected with `one_step_only`.


### Label dependencies extractable from the BDDs

`bdd_sat(report_label_implications=true)` (diagnostic, default off) mines each
factor's label BDD for dependencies that hold in *every* legal label set, so
they are sound clauses over any time step's label variables.

The union over all `(source,target)` pairs of a factor's transition BDDs is a
BDD over label variables describing every label set that factor permits in one
step. `Cudd_FindEssential` returns the cube of variables forced in every
satisfying assignment, so applying it to that function gives the unit
dependencies and applying it to the cofactor by a literal gives **every**
binary dependency with that literal as premise in one call. Extraction is
therefore O(|support|) cofactor+essential calls per factor, not O(L²), and the
support is only the labels relevant to the factor.

What is actually there, with every claimed mutex re-checked by a direct
`any AND l AND l' == 0` test (287288 checked, **0 refuted**):

| instance | labels | mode | unconditional distinct `l -> -l'` |
|---|---:|---|---:|
| `cavediving/testing18A_easy` | 804 | full | **114022** |
| `cavediving/testing18A_easy` | 804 | one-step | **153538** |
| `matrix-mult/mm2x2X2x1` | 135 | one-step | 4220 |
| `matrix-mult/mm2x2X2x1` | 135 | full | 0 |
| `rubiks-cube`, `pancakes`, `burnt-pancakes`, `topspin` | 2-18 | both | 0 |

On cavediving that is ~35% of all label pairs, extracted in 11s against 0.03s
of construction. The zeros are a property of the domains, not of the method:
in the permutation puzzles every label is applicable in every state, so the
union is *identically true* and the BDDs carry no unconditional label
information at all — everything they know is about *which* state pair they
connect. Conditioning on the source state does not help there either. Check
`BDDSTAT implications_shape`'s `unconditional_informative` count first; it is
milliseconds and tells you whether extraction is worth running.

Caveat: these are consequences of constraints the encoding already emits, so
adding them as clauses buys propagation speed, not a smaller search space. The
untested and more promising use is to `Restrict`/`Constrain` the factor BDDs by
the implication care-set *before* the Tseitin translation, since `nodes_sum`
drives CNF size directly.

### Where BDD construction breaks

Measured over all 431 FTS-benchmark instances with the `BDDSTAT` output and
`bdd_init_time_limit` (30s screen, then 10 min on everything that failed).
The result is the opposite of what the naming suggests.

**The full transition relation is always constructible.** 430 of 431 build
(the 431st, `pancakes/n5-p2`, has goal = initial state, so nothing is built),
and 427 of them in under 2.7s. Only three need more than 30s, and they finish
comfortably inside 10 minutes:

| instance | labels | factors | time | nodes_sum |
|---|---:|---:|---:|---:|
| `matrix-multiplication/mm2x2X2x3` | 59535 | 144 | 65s | 4.72M |
| `matrix-multiplication/mm2x3X3x2` | 59535 | 144 | 66s | 4.72M |
| `matrix-multiplication/mm3x2X2x2` | 59535 | 144 | 66s | 4.72M |

Note these are *not* the largest files, and the smaller `mm2x2X2x2` builds in
full mode without trouble. At a 30s budget they die in `full_reachability_dp`
around factor 39-47 of 144 with 250k-330k live nodes.

**`one_step_only=true` was the fragile mode, and mostly for a fixable reason.**
As originally written it could not build 17 instances in 10 minutes. After the
rewrite in `8d5b39a2d` (prefix/suffix cubes, see below) **14 of those 17 build**,
most in under a minute; `testing10/11/12_easy` went from not reaching factor 12
of 453 to completing in ~547s, and `testing09_easy` in 403s.

The original cost was *not* BDD blow-up — live node counts at abort were 8k-48k.
It was the number of BDD conjunctions: one per label that has to be forced
false, for every transition, and the transition count is itself around |L|·|S|
because a label that is irrelevant for a factor still has |S| explicit
self-loops there. The nested rescanning of transition lists looked like the
culprit and is not: removing it alone made things *slower*. What fixed it was
emitting two BDD operations per transition instead of |forced-false| of them.

What that costs and buys, sequential 3-repeat medians against the
pre-rewrite build (`one_step_only=true`):

| instance | labels | before | after | |
|---|---:|---:|---:|---|
| `topspin/n12-k6-p1` | 2 | 0.27ms | 0.66ms | +0.4ms |
| `pancakes/n8-p0` | 7 | 0.37ms | 0.66ms | +0.3ms |
| `rubiks-cube/s3-t9-p3` | 18 | 10.4ms | 11.6ms | +1.2ms |
| `cavediving/testing08_easy` | 496 | 6880ms | 207ms | **-6.7s** |

So it is a fixed overhead of a few hundred microseconds per factor that pays
for itself above roughly 50 labels. The overhead is building the `FTSMatrix`
(six sparse index structures and their complements), which below that replaces
a scan that was nearly free. Both are linear in the label count.

Do **not** trust ratios from parallel sweeps over the whole suite here: 172 of
the 410 instances construct in under 2ms, and two sweeps of *identical* code at
`-P 6` gave medians of x2.03 and x0.64. The commit message of `8d5b39a2d`
quotes "median x2.0", which came from such a sweep and does not hold — the
table above, measured sequentially with repeats, is the real picture. Equivalence
(`nodes_sum_all_factors`, `nodes_max_pair`) was identical in all four sweeps, so
only the timings were affected.

The three remaining instances — `matrix-multiplication/mm2x2X2x3`,
`mm2x3X3x2`, `mm3x2X2x2` — are a genuine BDD blow-up and not worth chasing with
more budget. On `mm2x2X2x3`, one-step dies at factor **2 of 144** after 300s
with **33.6M live nodes** (53M peak, 2.5GB), while *full reachability builds the
whole task in 1.67s* with 916k live nodes. For these tasks the one-step
semantics is simply the wrong representation.

For the record: the empty-step disjunct added during the port is a separate
phase (`one_step_stay_disjunct`) and none of the failures occur in it — they all
report `where one_step_construction`.

**What full mode actually costs is formula size, not constructibility.**
`nodes_sum_all_factors` is the summed `nodeCount()` over the per-(source,
target) BDDs, i.e. exactly what gets Tseitin-translated, so it predicts CNF
size. Full is a median **4.5x** larger than one-step, up to 10x. Per-domain
medians for full: `burnt-pancakes` 148k, `cavediving-adl14` 399k, `pancakes`
85k, `rubiks-cube` 204k, `matrix-multiplication` 2k. The extremes are
`cavediving-adl14/testing10_easy` (6.47M nodes, largest single pair 24150,
1.05M Tseitin nodes, built in 2.05s) and the three matrix-multiplication
instances above. Note `burnt-pancakes/n22-*` reaches 1.90M summed nodes with
only 506 Tseitin nodes — heavy structural sharing, so summed nodes overstates
its CNF size; compare the two columns rather than trusting either alone.

### Investigating the encoding

`bdd_sat` builds and validates, so the goal now is to *understand* the
encoding, not just run it. Useful directions and where the hooks already are:

* **Size and structure.** `initialize()` already prints per-factor BDD node
  counts, `possibleSingleTrans` vs `allTrans`, and sizes before/after
  `bdd_size_limit`. Turn these into structured output the parsers can pick up
  (clauses/vars per factor, Tseitin vars omitted, in-degree histogram).
* **Label order sensitivity.** BDD size is dominated by the label order
  (= BDD variable order). Compare `label_order_linear`, `_reverse`, `_random`
  (see `experiments/2025-07-09-bdd-other-orders.py`) and consider a
  causal-graph / `FTSMatrix`-informed order. CUDD dynamic reordering
  (`Cudd_AutodynEnable`) is not used — try it and record the resulting order.
* **One-step vs. full reachability.** `one_step_only=true` gives ∃-step-like
  parallelism restricted to one "real" move per factor per step; `false`
  allows arbitrary label sequences within a factor per step (much stronger,
  much bigger). Measure plan-length (number of steps) vs. formula size vs.
  solving time. `bdd_size_limit` interpolates between them. First data point,
  parcprinter p01 at the length where it first becomes SAT: one-step 11827
  clauses / 1844 vars, compression 1.0; full reachability 6180 / 427,
  compression 1.6 — i.e. the *bigger* semantics gave the *smaller* formula
  here, because the one-step BDDs enumerate one disjunct per transition.
* **Tseitin variants.** `impltseitsin` + `omitforcedvariables` +
  threshold: quantify clause/var savings and impact on kissat.
* **`cutbdds` / `coverbdds`.** `cutbdds` has since been evaluated in all its
  modes, see "BDD encoding variants" below: it does not beat no cutting.
  `coverbdds` is diagnostic-only and changes nothing.
* **Comparison baseline.** `label_sat(encoding=CHAINS_PARALLEL,...)` with the
  "good configurations" from `experiments/2025-11-0x-good-configurations*.py`
  and the `rintanen` settings above.
* `bdd_to_dot` exists on the factory (writes `.dot` of a BDD with named
  variables) — handy for eyeballing small factors. Nothing calls it; add a call
  in `initialize()` while debugging.

## BDD encoding variants (2026-09/10)

Everything here is `sat(encoder=bdd_sat(one_step_only=false, ...), length_strategy=one_by_one())`
with the `-shr` transform and the goal-chains v2 label order. "No cutting" is the
baseline: split BDDs (one per factor and state pair), implicational Tseitin,
`omitforcedvariables`, threshold 1. Raw data and scripts live outside the repo, in
`/home/gregor/data/claude-jobs/abf93c5f/` (`enc/`, `enc2/`, `enc3/`, `auto/`,
`scripts/horizon_eval.py` with the configurations).

### What `combine_ite` does

With `combinebdds=true` each factor gets one BDD over the current-state variables
x_0..x_{n-1} (one-hot), the next-state variables y_0..y_{n-1} (one-hot) and the
labels. It must equal B(s, s') -- the split mode's label BDD of that state pair --
whenever exactly x_s and y_s' are true.

* **Old construction** (`combine_ite=false`): a disjunction of spelled-out minterms,
  F = OR over (s, s') of `x_s & AND_{t != s} -x_t & y_s' & AND_{t' != s'} -y_t' & B(s, s')`.
  Each of the |S|^2 terms needs about 2|S| conjunctions for its negated state
  literals: |S|^3 BDD operations. It also fixes F = false on impossible assignments
  (several states at once), which makes the BDD larger.
* **`combine_ite=true`**: an if-then-else chain, "the first true state variable decides":
  `F = if x_0 then G_0 else if x_1 then G_1 else ... else false`, with
  `G_s = if y_0 then B(s,0) else if y_1 then B(s,1) else ... else false`.
  On a one-hot assignment with x_s and y_s' true, this is exactly B(s, s'). It
  differs only where several or no state variables are true, which the formula's
  exactly-one constraints on every factor's state variables at every step already
  exclude -- so it is sound. Since the state variables lie above the labels in the
  BDD order, each `if v then A else B` merely creates one node: |S|^2 constant-time
  steps instead of |S|^3 conjunctions, and no chains of negated state literals.
  nomystery-sat11 p07: old construction did not finish in 300 s, ITE takes 0.2 s.

### What the path encoding does

`path_encoding=true` is NNFPath from Abio, Gange, Mayer-Eichberger, Stuckey, "On CNF
encodings of decision diagrams" (CPAIOR 2016). Tseitin node variables mean "the
sub-BDD below this node is true"; that is only *consistent*: unit propagation finds
a violated BDD once everything is assigned, but does not derive forced label values
(the BDD knows l1 -> -l2, the solver does not until it hits the conflict). Path
variables mean "this node / edge is on the path from the root to 1" and come with
clauses: a node on the path takes an outgoing edge; an edge on the path implies its
literal and its child; node & literal -> edge; a non-root node on the path needs an
incoming edge; and **P3**: `x = v -> some edge carrying x = v at x's level, or an edge
jumping over x's level, is on the path`. P3 makes unit propagation *domain
consistent*: once no path through x = v is left, x != v is propagated. Points that go
beyond the paper:

* The paper only treats quasi-reduced diagrams (no edges skipping levels; a footnote
  says the rules extend "with some modifications"). Our BDDs are reduced; P3 over
  skipping edges is our extension. Every plan of every run was valid and every
  horizon equal to Tseitin's, but there is no written proof.
* Path variables cannot be shared between diagrams (the paper's main caveat, harmless
  for its benchmarks). For us it is not: CUDD shares nodes heavily across a factor's
  (s, s') BDDs (nomystery p07: 4.9M summed nodes, 16k distinct), so one path
  encoding per BDD is 20-150x Tseitin's size. `path_sharing=true` encodes all of a
  factor's (s, s') BDDs as one diagram with several roots; the active pair's root is
  selected by an auxiliary variable for `prev_s & next_s'` (sound because exactly
  one pair is active).
* Size: about three variables per node (node + two edges) instead of one, and 5-6x
  the clauses per step of our Tseitin. The paper's Tseitin also has edge variables,
  so relative to ours the path encoding costs more than its size table suggests.

### Results: 140 IPC instances, 300 s / 2500 MB, 4 jobs (2026-10-01/02)

The 59-instance set plus 81 medium instances (`enc/`). Solved and PAR-2 (mean, 600 s
per unsolved run):

| variant | solved | PAR-2 |
|---|---:|---:|
| **no cutting** | **128** | **50.2** |
| cutting `AND` | 81 | 251.9 |
| cutting `AND_LIMITED` | 125 | 63.7 |
| cutting `RESTRICT` (sound version) | 125 | 64.8 |
| `cube_encoding_max=100` | 127 | 60.7 |
| `cube_encoding_max=1000` | 110 | 136.1 |
| cube encoding for all BDDs | 37 | 439.1 |
| cutting `GLOBAL_AND` | 76 | 301.2 |
| cutting `GLOBAL_AND_LIMITED` | 90 | 245.8 |
| cutting `GLOBAL_RESTRICT` | 93 | 228.2 |

The first `RESTRICT` was unsound (two factors restricted each other and accepted label
sets neither allows); restriction now only flows along the factor order. Global modes
are slow because the conjunction of all factors is expensive to build.

### Results: 100 IPC instances where no cutting takes 1-120 s (2026-10-03)

`enc2/`, `enc3/`; 300 s, 4 jobs; every plan VAL-valid, every horizon equal.

| variant | solved | PAR-2 | fastest | clauses / no cutting |
|---|---:|---:|---:|---:|
| **no cutting** | **100** | **28.6** | 9 | 1.0 |
| implications, unconditional | 98 | 42.5 | 13 | 1.24 |
| implications, per source | 86 | 111.6 | 13 | 5.96 |
| implications, bicliques | 97 | 50.4 | 16 | 1.09 |
| cutting `AND_CAPPED`, overlap >= 0.5 | 96 | 60.8 | 10 | 1.03 |
| combined, old construction | 97 | 56.5 | 13 | 1.17 |
| combined, `combine_ite` | 100 | 34.2 | 7 | 1.04 |
| path, combined old | 93 | 76.1 | 5 | 9.0 |
| path, combined `combine_ite` | 97 | 51.4 | 21 | 6.0 |
| path, split, `path_sharing` | 97 | 52.2 | 16 | 5.2 |
| bi-implicational Tseitin | 89 | 118.4 | 4 | 1.92 |

Bicliques shrink the implication clauses 5-10x but are slower than plain binary
clauses (kissat handles binaries specially).

### Results: Autoscale 21.11 agile, 1260 tasks (campaign running, 2026-10-05..)

`auto/`; 300 s / 2500 MB; 42 domains x 30 tasks from
`github.com/AI-Planning/autoscale-benchmarks` (local: `~/data/autoscale-benchmarks`).
State of 2026-10-06, 711 tasks done, 44 solved by the transformation excluded:

| variant | solved (of 667) | PAR-2 | geomean time / no cutting (>= 5 s) | >= 2x faster / slower |
|---|---:|---:|---:|---:|
| **no cutting** | **220** | **413.6** | 1.00 | - |
| implications, unconditional (uncapped) | 216 | 414.6 | 0.93 | 3 / 9 |
| combined, `combine_ite` | 210 | 420.2 | 1.23 | 1 / 15 |
| path, combined `combine_ite` | 206 | 422.6 | 1.27 | 14 / 28 |
| path, split, `path_sharing` | 206 | 422.9 | 1.29 | 10 / 28 |

The per-task best of all five solves 225. Coverage differs on only 29 tasks.

**Conflict counts** (`STEP ... conflicts N decisions N propagations N`, kissat's
internal counters, checked against kissat's own statistics). Conflict rerun on the
solved tasks, state at 176 of 228; tasks both solve where no cutting needs >= 5 s of
solve time; geomeans relative to no cutting:

| variant | n | conflicts | decisions | propagations | solve time | propagations / s | clauses / step |
|---|---:|---:|---:|---:|---:|---:|---:|
| implications, unconditional | 37 | 0.47 | 0.43 | 0.65 | 0.60 | 1.08 | 1.62 |
| combined, `combine_ite` | 31 | 1.15 | 0.98 | 1.21 | 1.28 | 0.95 | 1.03 |
| path, combined `combine_ite` | 27 | **0.03** | **0.03** | 0.81 | **0.52** | 1.57 | 5.70 |
| path, split, `path_sharing` | 28 | 0.05 | 0.06 | 1.18 | 0.79 | 1.49 | 5.27 |

* The path encodings remove 90-97% of the conflicts and decisions: domain consistency
  works. When they solve a task they are faster, but these rows exclude the tasks
  where they fail. They lose coverage in two ways: many SAT calls at long horizons
  (nomystery, horizon 14-15: the large formula is rebuilt for every length; only 3-5
  lengths get done) and a first call that is already too large (airport,
  data-network, storage).
* Implications halve conflicts and decisions and cut solve time to 0.6x; their
  coverage losses all come from the extraction (below).
* `combine_ite` is a worse encoding than split on every measure.

**Implication extraction cost** (uncapped, 411 runs where it finished): median 0.3 s /
12k clauses, p75 9 s / 330k, p90 44 s / up to 9M, max 283 s; many label-rich tasks
(tidybot, parking, grid, organic-synthesis) time out or run out of memory in it.
`label_implications_max` / `_time_limit` bound it; a capped rerun (300000 clauses,
10 s) on all 1260 tasks is queued.

**Timing noise.** The same no-cutting formulas, run twice with 4 jobs: ratio median
0.99, 5-95% 0.81-1.14, extremes 0.59-1.57; 26 of 100 differ by > 10 %. Differences
below ~1.6x in a single run, and solved/unsolved flips near the limit, are not
evidence. Compare conflicts where possible.

### Validation on Autoscale

VAL cannot parse six Autoscale domains: data-network (`?before`/`?after` are keywords
to its parser; a renamed copy works), floortile (problem named `name`), openstacks,
organic-synthesis-split, parcprinter, pathways (typed objects without `:types` in the
domain). Their plans are checked against the translated task with
`experiments/validate_sas_plan.py` (`VALID_SAS`).

### Open issues

* Timing noise (above); comparisons restricted to tasks both solve flatter variants
  that fail elsewhere.
* Implication extraction cost; whether the capped version keeps the gain is open.
* Path encoding size, paid again in every SAT call; no breakdown yet of how much
  comes from edge variables and from P3 over skipping edges.
* P3 over skipping edges is unproven (empirically fine).
* Combined mode needs more conflicts than split; the reason is unknown.
* Timed-out SAT calls report no conflict counts.

### Open ideas

* A smaller domain-consistent encoding: drop edge variables except on skipping
  edges (in the P3 clause for `x = v`, an edge at x's level can be replaced by its
  node variable); compare P3 over skips against quasi-reducing the diagram.
* Capped implications as the default, if the rerun confirms them.
* Restrict / Constrain the factor BDDs by the implication care set before Tseitin.
* A native BDD propagator (e.g. CaDiCaL's IPASIR-UP external propagator) instead of
  a CNF encoding: domain consistency without the formula size, which is also what
  Abio et al. suggest. kissat has no such interface.
* **Cutting with state information** (2026-10-14). Cutting with the union of a factor's
  BDDs approximates the full transition system; cutting the BDD of (s, s') with what
  another factor permits *in states compatible with s and s'* is stronger. Exact pairwise
  (t, t') x (s, s') cutting is O(n^4) in the states; feasible only for tiny factors or
  many empty BDDs. Cheaper: use cross-factor state mutexes to drop incompatible states.
  Mutex sources:
  - translator mutex groups / `preprocess_h2` -- unclear whether they survive the FTS
    transformation (shrinking maps several values to one abstract state; a mutex then
    only holds if it holds for all concrete pairs);
  - an h^2-style pairwise reachability fixpoint directly on the transformed FTS (sound
    regardless of the transformation) -- prototyped as `state_mutexes` / `mutex_cutting`;
  - operator counting: for states s of F and t of F', an (I)LP over label counts with
    the flow constraints of both factors (counts only, no order); infeasible -> mutex.
    Needs an LP solver linked into the build.
* At the very end: a length schedule that does not probe every length
  (`by_iteration`, or the tuned rintanen setting), which would help the path
  encodings most. Parked: per-factor or per-instance encoding selection.

## How good could a label order be? (plan-optimal orders)

Under `bdd_sat(one_step_only=false)` a plan `(a_1..a_m)` fits into
`1 + #breaks` time steps, where a break is a consecutive pair that is not
increasing in the label order, or two equal consecutive labels (a label fires
at most once per step). The order minimising breaks for a given plan is the
linear ordering problem on the multigraph of consecutive pairs -- NP-hard --
and `experiments/optimal_label_order.py` solves it exactly (bef(x,y)
variables, no-3-cycle hard clauses, totalizer over the break literals,
descending bound, one kissat call per bound; brute-force verified). The
tooling around it:

* `--internal-fts-plan-file F` (planner flag, passes through the driver):
  writes the plan as **transformed-task label ids** before plan
  reconstruction. `sas_plan` is in original operator names and cannot be
  mapped back to labels, so this is the only usable input. Label ids are
  deterministic across runs with the same task and transform.
* `label_order_file(filename=..., leftover=label_order_relaxed())`: feeds an
  order back in; labels not in the file follow `leftover`. **The option parser
  lower-cases the whole `--search` string, so the path must be lower-case.**
* `experiments/compare_optimal_order.py INSTANCES --outdir DIR`: baseline run
  -> inferrer -> run with the plan-optimal order, VAL-checked, CSV + table.
  `--base-order` may repeat. Needs `--kissat`/`$KISSAT` pointing at a kissat
  binary.

The predicted horizon is an *upper bound*: the planner searches `one_by_one`
and often finds a different plan at an even shorter horizon (8 of 17
instances with the linear baseline). It is also tailored to one plan of one
baseline run, not "the best order for the task".

Results on the 17 instances of the 10-30s band (`-shr`, no h2, 600s limits,
all plans VAL-valid):

| baseline | sum of horizons base -> predicted -> achieved | search time | median search speedup |
|---|---|---|---|
| `label_order_linear` (17) | 121 -> 66 -> **56** | 117s -> 12s | x6.7 (min x0.94, max x78) |
| `label_order_relaxed` (16) | 72 -> 57 -> **50** | 100s -> 12s | x6.7 (min x0.87, max x48) |

Largest moves: airport p16/p17 17 -> 1 (search 9.4s -> 0.12s; every label in
those plans is distinct, so the first-occurrence order is optimal and the
inferrer is trivial), nomystery p08 11 -> 8, trucks p05 10 -> 6, storage p15
4 -> 1 (23s -> 0.7s), openstacks p11 7 -> 4 (27s -> 0.56s under relaxed). No
plan in the set had two equal *consecutive* labels (`fixed_breaks` = 0
everywhere), though most repeat labels non-consecutively. The inferrer is
instant except on pathways (166-184 distinct labels, 266-311 plan labels:
18-48s, still proven optimal). Where total time barely moves (tpp, rovers,
satellite) it is dominated by transform + BDD construction, not search --
compare `base_search`/`opt_search` in the CSV, not `*_total`. One data point
against the relaxed order: `pathways-noneg/p29` solves in 19s under linear
but times out at 600s under relaxed.

Overnight run of 2026-09-22/23 (`experiments/instances-optorder-overnight.txt`,
125 instances / 31 domains, 600s limits, re-inference until achieved ==
predicted; raw data in `experiments/2026-09-23-optorder-overnight-results.csv`):
110 instances per baseline yielded a result (5 trivially solved, 10 unsolved by
the baseline itself), every one of the 440 plans VAL-valid, every inference
proven optimal.

| baseline | Σ horizon base -> 1st predicted -> final | improved / same | Σ search | median speedup (base search >= 1s) |
|---|---|---|---|---|
| linear (110) | 602 -> 333 -> **275** | 106 / 4 | 1647s -> 235s | x10.4 (n=52, min x1.3, max x806) |
| relaxed (110) | 425 -> 300 -> **263** | 75 / 35 | 2506s -> 505s | x8.3 (n=50, min x0.74) |

Re-inference paid off: 40 (linear) / 25 (relaxed) instances beat their first
prediction and 5 needed three rounds (e.g. mystery/prob20 3 -> 2 -> 1). Only 2
plans in 220 had two equal consecutive labels, so `fixed_breaks` is almost
never the binding constraint; nearly half the instances end at horizon 1. The
horizon never got worse; search got slower on 4 relaxed-baseline instances,
worst pathways-noneg/p14 205s -> 255s at unchanged horizon 5. Inference cost is
negligible except pathways (270-310 plan labels, 170-200 distinct: 1-3.5 min
per chain). None of the 13 instances that timed out at 70s in the screen
became solvable through the order alone, since the baseline must solve them
first; the three that did solve at 600s (driverlog/pfile18 459s -> 110s,
nomystery p19 112s -> 6s, pipesworld p11 15s -> 2.6s) gained like the rest.

### Approximating it without a plan: `label_order_goal_chains`

`label_order_goal_chains()` (`task_utils/label_order_goal_chains.cc`): per
goal-relevant factor, BFS in the explicit product of the factor and its
direct causal ancestors (capped at `max_states`, ancestors dropped weakest
first); each abstract plan is a label chain, and the chains are merged by the
same MaxSAT as above over all their consecutive pairs (SCCs ordered by Kahn,
ties by chain index then position so chains stay contiguous; exact per SCC up
to `exact_max_size`). Two traps found while building it:

* `TransitionSystem::is_selfloop_everywhere(l)` means *has a self-loop at every
  state*, not *has only self-loops*; such a label can still move the factor
  (schedule). "Leaves the factor unchanged" is `isIrrelevantLabel(l)`.
* Breaking ties between independent components by chain *position* alone puts
  every chain's first label first, every second label second, ... -- which is
  layering again, and put elevators p20 back from horizon 1 to 5.

2026-09-23, 218 instances (`experiments/instances-goalchains.txt`: the
overnight set plus the cluster instances where relaxed needed more steps than
linear and 30 where it needed fewer), 600s/1500MB, all 654 plans VAL-valid;
raw data `experiments/2026-09-23-goalchains-results.csv`:

| order | coverage | Σ horizon (193 common) | Σ search | Σ total |
|---|---:|---:|---:|---:|
| linear | 199 | 917 | 2846s | 4714s |
| relaxed | 194 | 770 | 3389s | 5323s |
| goal_chains | **202** | **619** | **1981s** | **3759s** |

goal_chains is <= min(linear, relaxed) on 150/193; vs relaxed 93 fewer steps /
73 same / 27 more. On the 109 instances with an overnight plan-optimal
reference: linear 593, relaxed 420, goal_chains 379, plan-optimal 269 -- about
a quarter of the relaxed-to-optimal gap closed. It fixes the domains relaxed
broke (elevators-sat08/11 17/16 = linear, relaxed 57/54) and keeps relaxed's
airport gains (Σ 117 / 31 / 14). Still bad: schedule (24, as relaxed; linear
14), psr-small, trucks, blocks. Order computation: median 6ms, but 30-55s on
floortile-sat14 p03/p04 (large products) -- `max_states` is the knob. The
chains often do not conflict at all (violated = 0 on 156/208), so the
component tie-break matters as much as the MaxSAT.

### `label_order_goal_chains` v2 (2026-09-24)

v1 (`label_order_goal_chains()` with defaults) is kept bit-identical -- every
new behaviour is an option, and the default order was re-checked against the
v1 binary (worktree build of `0720c78de`) after every change: identical on
all 205 non-trivial instances. The recommended v2 is

```
label_order_goal_chains(ancestor_depth=2, goal_pairs=2, leftover_layer=true,
                        state_budget=200000, max_states=20000, exact_time_limit=1)
```

Why each part (diagnosis on the 43 instances where v1 was worse than
min(linear, relaxed); best plan of linear/relaxed scored under v1's order):

* v1's chains covered only **47%** of the best plan's labels and 58% of its
  breaks involved a leftover label -> `ancestor_depth=2` (transitive
  ancestors join the product; factors never merged with a goal factor get in)
  and `leftover_layer` (leftovers inserted between chain labels by relaxed
  layer instead of appended).
* parcprinter had 100% coverage and still 11-24 chain-chain breaks: its plans
  *interleave* chains (sheets through a machine pipeline) while elevators'
  *serialise* them (one lift). Single-goal chains cannot tell which ->
  `goal_pairs=2` adds a joint abstract plan for each goal and the two goals
  sharing most ancestors with it.
* The budget must never cost information: with `ancestor_depth>1` a goal
  chain is tried deep within `state_budget` and otherwise falls back to the
  unbudgeted depth-1 chain v1 computes; only subgoal/pair chains are dropped.
  (Before that fix, an exhausted budget left elevators goals without chains.)
* `exact_time_limit=1`: MaxSAT components of 80+ labels (floortile) are never
  proven anyway and burned 10s each.

Options tried and not recommended: `subgoal_depth` (regression subgoals, CG-
heuristic-like: barely moves anything), `plans_per_goal`/`plan_slack` with
selection (candidates never beat the shortest one) or `all_plans` (slightly
fewer steps, 2-3x order time), `leftover_support` (Balyo-style supporters
before the chain label; smaller gain than `leftover_layer`), `work_budget`,
`deep_giveup` (no better than the state budget), and `label_order_tsort` --
Balyo's topological ranking (thesis sec. 3.4.2), as order or as leftover order
it is worse than relaxed on the controls.

Results on the 218 instances (600s/1500MB, all plans VAL-valid, raw data
`experiments/2026-09-24-goalchains-v2-results.csv`, screening runs
`experiments/2026-09-24-goalchains-screening.csv`), 192 solved by all:

| order | Σ steps | Σ total | <= min(linear, relaxed) | coverage |
|---|---:|---:|---:|---:|
| linear | 910 | 4289s | 85 | 199 |
| relaxed | 764 | 4929s | 132 | 194 |
| goal_chains v1 | 613 | 3379s | 149 | 202 |
| **v2** (200k) | **503** | **2972s** | **181** | 202 |
| v2 with 500k budget | 502 | 3262s | 181 | 202 |

Weak domains (Σ steps linear / relaxed / v1 / v2): psr-small 95/110/101/58,
trucks 57/48/56/36, blocks 9/4/8/1, schedule 14/24/24/17 (still behind linear),
freecell 9/4/7/4, parcprinter 35/17/22/16. Small regressions vs v1:
openstacks-opt08 25 -> 27, thoughtful 3 -> 4, scanalyzer 5 -> 6. Against the
plan-optimal reference (108 instances): v1 373, v2 319, optimum 265 -- half
of v1's gap closed.

Time is a smaller win than steps. Rerunning v1 and v2 on the 52 instances
taking >= 20s: per-instance noise up to +-20-47%, sums within 3%, horizons
identical. Same batch, v2 is Σ 3461s vs 4423s (-22%) but the median
instance is unchanged (17 faster, 15 slower by >10%); the gain comes from a
few big wins (pathways-noneg p29 480s -> 47s, depot pfile4 297 -> 115). Some
losses are reproducible at the *same* horizon -- rovers p30 26s -> 70s, grid
prob01 64 -> 90, driverlog pfile18 380 -> 505 -- so the order also changes
how hard each step's formula is, not only how many steps are needed. Order
computation: Σ 173s over 192 instances, max 11.5s (airport p36,
elevators-sat11 p19/p20, childsnack pfile10). On the FTS benchmarks it is
milliseconds (cavediving 1-2.5s).

Cluster scripts: `experiments/2026-09-24-{ipc,fts}-bdd-A1-orders.py` (linear,
relaxed, v1, v2, the two reference configs; `lo_*` attributes parsed from
the GOALCHAINS line). They pin revision `2f1c9b269`, which is **not pushed**.

## Label-order paper and FDR port (2026-11/12)

* Paper: `docs/labelordering/labelordering.tex`, IJCAI-27 template (`ijcai27.sty`, `named.bst`; 7 content pages +
  2 for references/statements, anonymous, line numbers, "Use of AI" section), and the self-contained supplement
  `labelordering-supplement.tex` (Part A all proofs, Part B full evaluation, Part C further material); shared macros in
  `macros.tex`, the paper cites supplement labels with the `S-` prefix (xr). Build the supplement first, then the paper,
  each with `latexmk -pdf`. Pre-IJCAI (AAAI-style, 15-page) version: `~/data/claude-jobs/abf93c5f/paper_pre_ijcai/`. Methods GC-R(20k) / GC-R(100k) / GC-RC,
  interference shift, label copies; their experiment notes and every number behind the tables are in
  `experiments/label_plans/ORDERING_NOTES.md` (scripts in the same directory, run data under
  `~/data/claude-jobs/abf93c5f/orders/`).
* FDR port: `~/data/claude/downward-sat-r2e`, branch `fdr-label-orders` (pushed to the *private* repo
  `galvusdamor/downward-sat-private`, never to the public one); options documented in that repo's CLAUDE.md.
  Benchmark pipeline and data: `~/data/claude-jobs/abf93c5f/fdr_bench/README.md`.
* `label_order_relaxed(hadd=true)` (FTS, label-orders branch) / `relaxed(hadd=true)` (FDR): order by h^add of the
  precondition instead of the relaxed layer; `label_order_goal_chains(leftover_hadd=true)` / `goal_chains(placement_hadd=true)`:
  layer insertion keyed by h^add. On the 1,499 shr tasks relaxed h^add is no improvement (ORDERING_NOTES).
* FTS vs FDR: relaxed layers solve more of the full FDR suite only because the `-shr` transform solves
  miconic/logistics outright, so those are missing from the FTS experiments; on a fixed plan goal chains gain
  the same over relaxed layers in both representations (0.909 vs 0.917), and the remaining FDR gap comes from
  depth-1 fallbacks on unshrunk variables (fix: all ancestors + time budget). Supplement sec:fdr.

## Tuning Algorithm C (rintanen), phase 0 (2026-09-24)

Plan: measure per-length runtime profiles with algorithm A once, then tune
rintanen's parameters **offline** with a simulator, and validate only the
winners with real runs. Phase 0 built and validated the pieces.

**Engine changes (all defaults unchanged):**

* `sat()`: `STEP` lines carry `encode_time` and `solve_time` (process CPU) --
  rintanen generates a formula uninterruptibly, so the two must be separate.
  A call cut off by `step_time_limit` used to print `UNSAT`; it prints
  `TIMEOUT` now. With the existing `continue_after_first_plan=true` plus
  `one_by_one(maximum_length=K)` or `length_list(lengths=[...])`, A profiles
  any set of lengths, including those after the first plan.
* Length strategies: `by_iteration(strictly_increasing=true)` (small
  multipliers otherwise repeat lengths: start 1, x1.2 gives 1,2,2,2,3,3,3,...),
  `by_increment(start_length, increment)`. The default `by_iteration()` is
  **5, 8, 10, 15, 20, 28, 40, 56, 79, 111, ...** (`get_first_length` returns
  `start_length`, then `lround(0.5 + 5*1.41^i)`).
* `rintanen()`: `scheduler_interval_ms` (the old option is whole seconds),
  `gamma` (the i-th open length gets turns of interval*gamma^i, Rintanen's
  geometric share; 1 = the old round-robin), `trace_schedule` (`RSCHED t ...
  turn|encoded|sat|unsat step N length L` lines).

**Scheduler semantics** (what the simulator reproduces): turns are
round-robin over the open lengths, one `scheduler_interval` each; a call's
first turn generates its whole formula without interruption; a new length is
opened only when the round reaches the largest open call and fewer than
`max_parallel_calls` are open; UNSAT at step s closes every step <= s; SAT
ends the run. With the default (1 s, 20 calls, x1.41) a task whose first
satisfiable horizon is 5 still visits 5, 8, ..., 156 for a second each before
horizon 5 gets its second turn: depot/pfile7 took 12.4s that way.

**Memory** (`memory_limit_mb`, default 3500; formula generation pauses at
limit - 1000 MB): process memory grows by ~140-155 bytes per clause over all
open calls, nothing is released while they are open, and while the largest
call is paused no new lengths are opened -- so the limit effectively caps the
number of parallel calls. 38 of 160 validation runs hit it, all with the fast
geometric sequences.

**Simulator** `experiments/rintanen_sim.py` (+ `rintanen_validate.py`,
`rintanen_validate_report.py`). Validated on 32 instances x 5 configurations
(default; start 1 x1.41; start 1 x1.2 100ms 8 calls; start 2 x1.41 250ms
gamma 0.8; increment 1 500ms 4 calls), 60s limit, all 160 plans VAL-valid,
data in `experiments/2026-09-24-rintanen-sim-validation.json`. With the
memory model: 153/160 runs comparable (the rest need a length the real run
never reached), solved/unsolved agrees on 150, **same solving length on
139/143**, time within x1.5 on 98/106 (sim/real median 0.95; scaling the
profile by 1.1 gives 1.02). Without the memory model only 122/160 are
comparable. Remaining misses are memory-heavy default runs where reality is
slower than the model (openstacks p16: 13.6s real vs 1.9s simulated).

**Measurement caveat: the dev machine has 4 physical cores with
hyperthreading** (i7-4790K). Profiles taken with 6 parallel jobs were
1.6-2x slower than the same formulas with 4 jobs. Timing runs must use at most
4 jobs, and profiles and real runs the same number. All earlier local timing
experiments ran 8 jobs: consistent within a batch, inflated in absolute terms.
The campaign uses kissat-p (2.0.0, `/home/gregor/data/lisat/kissat-p`), stock
kissat for earlier runs was 3.1.1.

First hint from the real runs (not a tuning result, 32 instances A solves in
<= 40s): increment 1 / 500ms / 4 calls solved 32/32 with sum 69.5s on the 28
solved by all, the default 29/32 with 339.6s.

## Instances that take 10-30 seconds

Most of the IPC suite is useless for comparing encodings: it is either trivial
or hopeless, with very little in between. Screening 251 instances across 25
domains gave 64 under one second, 21 between one and ten, **6** between ten and
thirty, 5 between thirty and seventy, and 53 over seventy. Finding the middle
means sampling around the instances that already land near it, not sampling the
suite uniformly.

These are the ones in the band, at most two per domain, horizons from 2 to 17:

| instance | seconds | horizon |
|---|---:|---:|
| `openstacks-opt08-strips/p10` | 11.4 | 7 |
| `airport/p16-airport3-p4` | 11.5 | 17 |
| `tpp/p18` | 11.7 | 3 |
| `rovers/p29` | 13.0 | 2 |
| `nomystery-opt11-strips/p08` | 14.0 | 11 |
| `trucks-strips/p05` | 14.4 | 10 |
| `rovers/p31` | 14.5 | 3 |
| `scanalyzer-08-strips/p05` | 15.2 | 3 |
| `openstacks-opt08-strips/p11` | 18.2 | 7 |
| `pathways-noneg/p29` | 22.7 | 9 |
| `storage/p14` | 24.4 | 5 |
| `trucks-strips/p07` | 24.4 | 9 |
| `satellite/p24-HC-pfile4` | 27.0 | 2 |
| `airport/p17-airport3-p5` | 27.6 | 17 |
| `storage/p15` | 28.5 | 4 |
| `tpp/p22` | 28.6 | 3 |
| `pathways-noneg/p26` | 29.7 | 9 |

**Measured with `sat(encoder=bdd_sat(one_step_only=false), length_strategy=one_by_one())`,
the `-shr` transform, and no h2 preprocessing.** That matters: the band belongs
to that configuration, not to the instances. `label_sat`, the reverse label
order and the h2-preprocessed versions all sit somewhere else -- h2 alone took
pipesworld from 4810 to 3920 clauses per time step. Re-measure before reusing
these for a different encoding.

"horizon" is the number of time steps at which the formula first becomes
satisfiable, i.e. `ENCSTAT length` for the successful SAT call. It is not the
plan length: this encoding packs several labels into one step by design, so it
returns longer plans at shorter horizons, and plan length is the wrong thing to
compare between encodings or label orders.

## Conventions and gotchas

* C++ code style is loose FD style with tabs in the `sat/` directory; match
  the surrounding file. Do not run a formatter over whole files.
* Use `DEBUG(sat->registerVariable(v, "name@t"))` for every new SAT variable
  so `debug64` output stays readable.
* Do not `cout` from per-call encodings in tight loops; `rintanen` runs up to
  `max_parallel_calls` encodings concurrently and interleaved output breaks
  the Lab parsers. Statistics go through the factory (`statisticsPrinted`
  pattern in `LabelBasedEncodingFactory`).
* Anything the experiment parsers depend on (`Formula has ... clauses and ...
  variables.`, `SAT init time:`, `Transform time:`, kissat's summary lines) is
  load-bearing; keep the wording.
* `experiments/` scripts reference cluster paths and `DOWNWARD_BENCHMARKS`;
  they are not runnable locally without Lab and the benchmark checkout.
* Generated files ignored by git: `output.sas`, `sas_plan*`, `builds/`.
* **The option parser lower-cases the whole `--transform`/`--search` string, file paths included**
  (`load_fts(filename=...)`, `dump_fts(filename=...)`, `label_order_file(filename=...)`). Every path passed this
  way must already be lower case, and absolute (the planner may run in another working directory). Tasks with
  upper-case names (airport `...MUC...`, blocks `probBLOCKS-...`, satellite `...HC...`) otherwise fail with an
  input error (exit code 33) before search; `experiments/label_plans/eval_orders.py` had this bug until 2026-12-08.
* Never commit a `SAT_DIR` that points at a personal home directory as the
  "fix" — make it overridable (`build.py` passes extra `-D` flags through).

## Git workflow for this work

* Base branch: `development-and-testing`. Do not push to it directly.
* Work on branch **`bdd`**; commit in small, buildable steps
  (wiring → header → factory/encoding split → plugin → validation).
* Merge into `main` only after `label_sat` results are unchanged and
  `bdd_sat` validates on the debug instance and a handful of FTS benchmarks.
