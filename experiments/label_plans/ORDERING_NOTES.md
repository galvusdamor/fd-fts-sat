# Label orders for R²∃ / σ: concepts and options (2026-11-11)

## The problem

Under R²∃ (`bdd_sat` full) and σ, a step executes a set of labels in the fixed label order, each label at
most once. Measured on the dataset: **R²∃ and σ give identical horizons under the same order** (106/106
pilot tasks). σ's per-factor exact blocks never change horizons; the shift (`commute_order=3`) changes
the order itself. So both goals are the same problem, with goal (2) evaluated on `shift(π)`:

    H(π) = min over plans P of 1 + breaks_π(P),
    breaks_π(P) = #{i : P_i = P_{i+1} or π(P_i) > π(P_{i+1})}.

For a fixed P, the best π is a minimum feedback arc set on the multigraph of consecutive pairs
(`optimal_orders.py`). H* = min over π, P is what an oracle order reaches. Our dataset gives
upper bounds on H* per task; the GC2 runs achieve 2382 against ≤ 1821 on 914 tasks.

**Observation that frames everything.** In blocks, pegsol, pipesworld, depot, airport, ... the best known
plan fits into *one* step under its own order: then the order *is* a plan skeleton, and finding a
horizon-1 order is as hard as planning. No plan-free analysis can be expected to close such gaps in
general; plan evidence (cheap plans, relaxed plans, abstract plans) is the natural source, and
plan-free structure (chains, landmarks, enabling) is what is left where no plan is available.

## Literature

* **Rintanen, Heljanko, Niemelä (AIJ 2006)**, ∃-step: fixed order from the *disabling graph*; only SCCs
  matter, within an SCC any order; if a disables b, b must precede a. Purpose: compact
  encodings, not short horizons.
* **Wehrle & Rintanen (2007)**, relaxed ∃-step: the *disabling-enabling graph* (edges for enabling *and*
  disabling, minus pairs that can never be co-applied); "a fixed ordering on all SCCs beforehand";
  in their experiments the operators were left in front-end order, and they note that "a more
  sophisticated heuristic ordering of the SCCs would possibly yield shorter plans" -- i.e. the
  question we work on was left open there.
* **Balyo (2013)**, R²∃: *topological ranking* of the enabling graph, cycles ignored (= our
  `label_order_tsort`, worse than relaxed on our controls). **Balyo et al., "No One SATPlan Encoding
  to Rule Them All" (SoCS 2015)**: ranking matters "very significantly and different ranking methods
  work well for different domains"; TSort best overall, input order much better on openstacks; their
  selective planner **alternates orders by horizon parity** (TSort for even, input for odd).
* **Muise, McIlraith, Beck (ICAPS 2012 / JAIR 2016)**: optimal *deordering/reordering* of plans by
  partial weighted MaxSAT (minimum ordering constraints that keep the plan valid).
* Rank aggregation / Kemeny and weighted feedback arc set (Eades-Lin-Smyth greedy, exact by
  ILP/MaxSAT) -- the machinery for merging several orderings; GC2's chain merge already is one.

### Classical planning: ordering knowledge between facts and actions

* **Landmark orderings** (Hoffmann, Porteous, Sebastia, JAIR 2004; Richter, Helmert, Westphal 2008;
  LAMA): natural, (greedy-)necessary and reasonable orderings between fact landmarks; necessary
  orderings come from backchaining over achievers. On the FTS a factor-state landmark is cheap and
  exact *per factor*: the dominators of the goal set in the factor's transition graph from the
  initial state; backchaining through the preconditions of the necessary labels in other factors
  gives cross-factor landmarks (RHW-style). Label precedence: achievers of an earlier landmark
  before achievers of a later one. GC2's goal chains are one abstract path per goal; landmarks are
  what *every* path shares, a less committed version of the same idea.
* **Goal agenda / reasonable goal orderings** (Koehler & Hoffmann, JAIR 2000): achieving g1 after g2
  would destroy g2, so g1 first; the agenda partitions goals into ordered subsets. Directly
  answers what GC2's chain merge decides arbitrarily: which goal chain goes first.
* **Plan deordering / block deordering** (Bäckström 1998; Siddiqui & Haslum 2012; Muise et al.
  2016): the orderings a plan really needs. Implemented per factor in `deorder.py` (movers keep
  their order, readers stay between movers), validated by replaying random linearisations.
* **Partial-order reduction / stubborn sets** (Wehrle & Helmert 2012 and successors): interference
  (disables / conflicts) and necessary enabling sets -- the independence relation of the task.
  Independent labels never need a relative order; only interfering ones do. Matches the diagnosis:
  75% of GC2D's extra breaks are between independent labels.
* **Causal graph levels** (Helmert): factors low in the causal graph move "first" in a supporting
  role; a coarse order on labels by the level of the factors they move (GC2's ancestor products use
  the same structure locally).
* **h^m mutexes / landmarks** (Keyder, Richter, Helmert 2010): h^2 orderings between facts; already
  available as `state_mutexes` on the FTS.

### Measured: deordered plans are an exact offline proxy

On 1092 tasks, the best dataset plan, deordered, under GC2D gives the *actual* σ horizon of GC2D on
1037 (never less; Σ 3678 vs 3528). Scoring an order = min over dataset plans of the greedy horizon of
the deordered plan. Rule: a method may use the task and plans it computes itself (e.g. its own FF
run), never the dataset's plans.

Diagnosis of GC2D's extra breaks on the best plans of 375 gap tasks (sequence scoring): 67% involve
a leftover label (not on any goal chain), 19% merge decisions between chains, 14% contradict a chain;
75% are between labels independent in the task (deordering removes most of those).

### First results (2026-11-11, dev set of 576 tasks: 375 gap + 200 random)

* Leftover placement next to the chain labels they feed (`order_variants.py` jit/asap): offline
  2224 / 2526 vs GC2D 1762 on the gap tasks -- clearly worse; relaxed layers stay.
* FF plan, deordered, order refined by sifting on the exact greedy horizon, other labels in GC2D's
  slots (`plan_orders.py`), used only if it shortens the FF plan's own horizon at least 2.5x vs GC2D
  (else GC2D): offline 2452 -> 1998. Real runs on the 246 tasks where it switches (60 s):
  sigma 225 vs 190 solved, Σ horizon 262 vs 488 on the 190 common, better on 126, worse on 0;
  sigma blocks+shift 225 vs 201, 281 vs 519, better 131, worse 0, search 64 s vs 585 s.
* **Caveat**: FF solved these 246 tasks in median 0.04 s (p90 3.5 s). When the evidence is a real
  plan, the task is already solved; the result shows how much a plan's *structure* is worth to the
  order, not a planner. Useful evidence has to be cheaper than planning: relaxed plans, abstract
  plans (GC2's chains are these), partial plans (search prefixes), plans of projections.

## Options, analytical

1. **Deorder before ordering (new, cheap, sound).** The plan-optimal order is computed for the
   *sequence* P, but any linearisation of P's deordering is also a plan. FF-style plans interleave
   independent subplans arbitrarily (why the FF-based order loses in schedule, tpp, driverlog,
   woodworking, parcprinter). Per factor, keep the order between occurrences that *move* the factor
   and between a mover and an occurrence that has a precondition there; everything else commutes.
   Then minimise the horizon over linearisation and order jointly: step variables per occurrence,
   precedence o ≺ o' ⇒ s(o) < s(o') or (s(o) = s(o') and π(l) < π(l')), occurrences of the same label
   in different steps, one global π. Without repeated labels the optimum is 1 for any linearisation;
   with repetitions it is a scheduling-flavoured MaxSAT. Gives (a) better plan-informed orders,
   (b) a sharper H* bound for the dataset.
2. **Plan-evidence merge.** Weighted MFAS over precedence pairs from several sources: GC2 chain pairs,
   the (deordered) FF plan, several FF runs with different tie-breaking, relaxed plans. Prototype:
   `merged_orders.py`. Weights from source reliability, not learned.
3. **Relaxed plans as cheap plan evidence.** h^FF's relaxed plan exists for every task in
   milliseconds, unlike an FF search. On the FTS the relaxed plan is per-factor reachability; its
   deordered sequence gives precedence pairs "achiever before consumer". Weaker than a real plan, but
   available where FF fails (the hard tasks are where orders matter most).
4. **Landmark orderings.** Greedy-necessary / natural orderings between fact landmarks (on the FTS:
   factor-state landmarks) induce "achievers of the earlier landmark before achievers of the later
   one". This is GC2's goal-chain idea extended from goal paths to all landmarks.
5. **Repair GC2 where the diagnosis points** (running): chain contradictions, merge decisions, or
   leftover placement.
6. **Disabling-enabling structure inside SCCs.** Only the order inside SCCs of the enabling graph
   matters for enabling chains; between SCCs the topological order is forced. Spend the effort
   (exact merge, plan evidence) inside the SCCs.

## Options, search-side

7. **Order portfolio in Algorithm C.** Different orders for different parallel calls (Balyo's parity
   alternation is the simplest instance); with 2 parallel calls, e.g. GC2D and the FF-informed order.
   Diversifies against the domain dependence that every study (theirs and ours) reports.
8. **Iterated re-ordering.** Re-inference from the found plan shortened horizons from 602 to 275
   (overnight run); within one planner run that only helps if a cheap plan comes first, i.e. it is
   option 2 with FF as the first planner.
9. **Free-order oracle.** Encode π itself in the formula (bef(x, y) variables, transitivity) together
   with the plan: exact H* for small tasks (≤ ~200 labels), as ground truth for how far every order
   is from the best possible one. Evaluation tool, not a method.

Learned models (decision tree over pair features) only after the analytical options are exhausted.

## Why GC2D misses (2026-11-12, dev set, deordered best plans)

`diagnose_inversions.py`: on the 414 dev tasks where GC2D's best library horizon exceeds the best
plan-optimal one, the best plan's direct precedence edges that GC2D inverts (17036):
leftover-leftover 37%, chain-leftover 25%, chain-chain of *different* chain components 17%, and
the *same* chain component 12%; the relaxed layer of the later label is *before* the earlier
one in 55% (delete relaxation places labels whose precondition is re-established later too early).
Domain profiles: leftovers + layers -- schedule, floortile, freecell, pipesworld, hiking, rovers,
storage; one chain contradicting the plan -- pegsol, nomystery, sokoban, psr, trucks; relative
placement of chains -- airport, blocks, depot.

Case studies (`case_study.py`, operator names from the label maps):
* nomystery p19: one truck; every package's chain is "drive from the *initial* location to the
  package, load, drive to the destination", so chains contradict each other on the shared drive
  labels. But the real limit is label reuse: the best plans need about max-multiplicity + 1..2
  steps (a label used k times needs k steps under any order); FF's plans reuse labels more (6 ->
  10 steps). Sequential goal chains (`seq_chains.py`: each goal's abstract plan starts where the
  previous chain ended) are *worse* (nomystery 98 -> 131, pegsol 112 -> 147).
* pegsol p29: every plan is repetition-free and fits into one step under its own order; GC2D needs
  4-5 steps per task. The order is the solution -- no abstraction finds it without solving.

Also negative (dev set, offline): SIMULATE scheduling 2640 vs 2431, global abstraction 1094 vs 970
(217 tasks), repaired plans 3264 / 2986 with the rule, landmark sort/merge 3030 / 2743.

## Label reuse and duplicate labels (2026-11-12)

* Need: in 220 of 576 dev tasks *every* library plan repeats a label (schedule 91/103, psr 16/16,
  rovers 13/25, trucks 12/12, nomystery 11/11, pathways 11/11, driverlog 10/12, parcprinter 14/17,
  openstacks, tpp). A label used k times needs >= k steps under an order with each label once.
* Detection (`chain_reuse.py`): a goal chain (shortest abstract plan as in GC2) with a repeated
  label flags 91 tasks, 54 of them real (nomystery 11/11, tpp 6/6, parcprinter 14/14, driverlog
  9/10, trucks 4/12, psr 3/16); misses schedule, rovers, pathways entirely; false alarms in
  pipesworld (19) and woodworking (13). Cross-goal criterion (a label moving the goal factors of
  two chains) is worse.
* Offline scorer with duplicates: `deorder.horizon_dup` (one sweep per step over the *positions*;
  checked against `horizon` on 3000 random cases), `score_orders.py --dup`.
* `dup_orders.py`: GC2D plus a copy of every label repeated in a chain, right after the chain
  label preceding the repeat. On the 91 flagged tasks 418 -> 389 steps, better on 25, worse on
  none (copies only add firing opportunities); 4.9 copies per task on average, at most 19.
  trucks 23 -> 17, woodworking 12 -> 7, nomystery 98 -> 90, openstacks 6 -> 4.
  Needs label copies in the encodings (own variables per step, plan extraction maps them back).

## Leftover placement by reachability (negative)

`reach_placement.py`: chain labels in GC2D order, replayed on all factors as state sets; each
leftover into the gap with the smallest summed distance to its precondition. 572 dev tasks: 3193
(later-only: 2892) vs GC2D 2431; helps psr (80 -> 62), blocks, pathways; schedule 531 -> 753/968,
freecell 60 -> 168. One replayed trajectory is too committal; relaxed layers ("possible from here
on") are more robust.

## Precedences from factors that are not strongly connected (2026-11-12)

`factor_scc.py`: a label all of whose transitions in a factor lie inside one SCC A (or all cross
A -> B) is pinned there; pinned labels of one factor are ordered for *every occurrence in every
plan* along the SCC DAG. Dev set (576): 22% of all factors are not strongly connected (15331 of
68019; 6264 goal factors), but pinned precedence pairs exist in 160 tasks (7.5M pairs; schedule's
3470 acyclic factors give none, e.g. "polish" also self-loops when already polished). Sound: no
library plan violates a single pair. GC2D inverts 2.1M of them (28%) in 111 tasks.

Enforcing them (`scc_repair.py`: per-factor entry/exit gadget, linear size; Kahn's algorithm with
GC2D position as priority) is *worse*: 381 -> 466 steps on 108 tasks (better 3, worse 47; freecell
60 -> 119, thoughtful 29 -> 40). An inverted pair only costs a step when the two labels would share a
step; most pinned pairs relate labels that are far apart in every plan, and enforcing them cascades
through the order. If used at all, then as weak tie-breakers, not constraints.

## The offline score is biased toward the orders that produced the library (2026-11-13)

Most library plans come from SAT runs with some order (sigma_gc2d, bdd_gc2, fulltrans_gc2, ...);
such plans fit that order by construction, while an order admitting *other* equally short plans
gets no credit. Rescored with a library without the GC2-based runs (`score_orders.py --exclude
gc2`, 553 dev tasks): GC2D 3602, GC1 3484 (+184/-112), ranked merge 3557 (+111/-80), shift 3455;
with order-independent plans only (`--include '^(ff_labels|ff-pref|lama)'`, 500 tasks): GC2D 6159,
reachability placement (later-only) 6039 (+118/-63), SIMULATE 6084 (+79/-24), shift 6102. So
"nothing beats GC2D" was an artefact for the GC-family variants; the literature orders stay far
behind in both settings, and the shift stays never-worse. Verdicts on new orders need real runs
(started 2026-11-13: 120 dev tasks, sigma, 60 s, gc2d / gc1 / ranked_big / simulate / reach_later /
lm_merge, `real/`).

## Real sigma runs and sigma compactness (2026-11-13)

Real runs (`eval_orders.py`, sigma, one_by_one, 60 s, 120 dev tasks from 43 domains, `real/`):

| order | solved | sum horizon (103 common) | better/worse vs GC2D | search |
|---|---:|---:|---:|---:|
| GC2D | 108 | 283 | - | 190 s |
| reachability placement, later-only | **112** | **280** | 8/6 | **119 s** |
| ranked merge 100k | 106 | 283 | 12/12 | 126 s |
| SIMULATE | 107 | 287 | 2/4 | 163 s |
| landmark merge | 108 | 298 | 4/13 | 203 s |
| GC1 | 106 | 309 | 12/28 | 153 s |

The reachability placement, clearly worse under the (GC2D-biased) offline score, is the best
order in real runs; small sample, search times noisy.

Compactness (`size_orders.py`, one step of sigma blocks+shift): plain sigma's step size does not
depend on the order at all (layer variables per label and changed state); with blocks it varies by
<= 0.6% in clauses between the six orders (block ratio 0.378-0.384). Bound (`block_bound.py`):
blocks per label-factor entry 0.363 under GC2D vs 0.298 for a per-factor first-fit arrangement
(optimistic: one global order cannot give every factor its own). For sigma, order quality is
essentially the horizon.

## GC2D parameter tuning (2026-11-14)

Stage 1, neutral FF/LAMA library, 511 dev tasks, one parameter at a time (`gc_variants.py`):
ancestor_depth=1 6027 (+138/-88), max_states=100k (budget 1M) 6183 (+90/-59), goal_pairs=4 6297,
GC2D 6301, exact_conflicts 2k/200k unchanged, ancestor_depth=3 6312, no leftover layers 6317,
goal_pairs 1/0 6321/6359, max_states=5k 6358, chain_tiebreak=POSITION 6447, leftover_support 6814.

Stage 2, real sigma blocks+shift runs, 60 s, all 576 dev tasks (502 solved by all):

| order | solved | sum horizon | better/worse vs GC2D | search |
|---|---:|---:|---:|---:|
| GC2D | 519 | 1682 | - | 724 s |
| max_states=100k | 518 | **1643** | 55/25 | 757 s |
| reachability placement | 519 | 1655 | 55/33 | 727 s |
| ancestor_depth=1 | 515 | 1677 | 68/53 | 728 s |

Both improvements are small horizon gains (-2.3%, -1.6%), no coverage gain. The neutral screen got
the direction of max_states right and overrated ancestor_depth=1.

## Stage 3: larger products + reachability placement (2026-11-15)

Neutral screen (512 tasks): 100k products + reachability placement (later-only) 6018 (+182/-84),
200k 6146, placement on GC2D 6168, 100k 6178, GC2D 6292. Real sigma blocks+shift runs, 60 s, all
576 dev tasks (503 solved by all):

| order | solved | sum horizon | better/worse vs GC2D | search | coverage +/- |
|---|---:|---:|---:|---:|---:|
| GC2D | 519 | 1700 | - | 727 s | - |
| **100k + placement** | 519 | **1620** (-4.7%) | **102/45** | **619 s** (-15%) | 8/8 |
| max_states=100k | 518 | 1651 | 56/25 | 722 s | 6/7 |
| max_states=200k | 516 | 1652 | 55/27 | 705 s | 5/8 |
| placement on GC2D | 519 | 1671 | 56/32 | 736 s | 8/8 |

Best domains: schedule 513 -> 490, psr 74 -> 60, hiking 25 -> 12, floortile-14 105 -> 96, sokoban
30 -> 21; worst: freecell 48 -> 67 (the placement; also offline), quantum-layout 3 -> 6. Orders:
`gcv2/s100k_reach`; 500k extraction paused (200k ~ 100k, little expected).

## Depth 3 with larger products (2026-11-16)

Neutral screen, 518 dev tasks: 100k + placement 6084 (+185/-85), depth 3 + 100k + placement 6155
(+154/-91), 100k 6244, depth 3 + 100k 6276, GC2D 6360. Deeper ancestors do not help even with room
for the larger products; depth 2 stays. C++ port `label_order_reach(base=...)` (branch
label-orders, uncommitted) is identical to `reach_placement.py` on all 572 dev tasks.

## Duplicate labels in real runs (2026-11-17)

`dup_dump.py`: a copy of label l is a new label with l's transitions in every factor, appended to
the dump (no encoding change; the encoding may then fire l twice per step). Copies from the goal
chains (2nd..k-th occurrence of a label in a chain, right after the preceding chain label), base
order 100k + placement. Real sigma blocks+shift runs, 60 s, the 91 dev tasks with repeated chain
labels (4.9 copies per task on average, max 19):

| | without copies | with copies |
|---|---:|---:|
| solved | 78 | 77 |
| sum horizon (76 common) | 283 | **244** (-14%) |
| better/worse | - | 30/0 |
| search time | 192 s | 252 s (+31%) |
| clauses per step | 3.13M | 3.21M (+2.6%) |

nomystery 70 -> 60, trucks 21 -> 14, woodworking 12 -> 7, driverlog 38 -> 34, openstacks 6 -> 2.
Shorter horizons, but more search time (copies make steps larger and symmetric: copy and original
are interchangeable). Next: a symmetry break (the copy fires only if the original does) in the
encoding. The machine was heavily loaded at times, so times are less certain than horizons.

## Goal agenda (2026-11-18)

`chain_order=agenda` (agenda2 binary, causal parents in the pair product) on the 576 dev tasks, neutral
library: the orders of `agenda`, `s100k_agenda`, `s100k_agenda_reach` are byte-identical to `states100k`
(572/572 compared) and score identically (6360 / 6244 / 6084, same as gc2d / s100k / s100k_reach). One
diagnostic run (blocks probBLOCKS-11-1): `GOALCHAINS agenda edges 0 levels 1` -- the reachability test
never finds a goal ordering on the shrunk FTS, so the agenda never changes the key. Not pursued further.

## Component sizes of the chain graph (2026-11-18)

`component_stats.py` recomputes the SCCs from the SIGMAHINTS chain pairs (matches the logged
largest_scc / exact+heuristic counts on all 1421 GC2D tasks). GC2D, 1421 IPC tasks: 912 acyclic, 1021
cyclic components (sizes 2: 158, 3-10: 580, 11-50: 235, 51-150: 44, >150: 4), median 4. The 4 components
over 150 labels (Eades-Lin-Smyth fallback): openstacks-sat11 (2 tasks, max 232), openstacks-sat14 (2, 236).
29 of 1017 MaxSAT calls unproven (termes 13, floortile 11, pegsol 4, visitall 1). Dev set (572): GC2D,
100k, depth3-100k never exceed 150 (max 97 / 130 / 130); 200k once (floortile-sat11 seq-p10-019, 168).
Output: ~/data/claude-jobs/abf93c5f/orders/sccstat/.

## Work plan after the paper: variants 1-7 (2026-11-21)

Prototype `chain_lab.py` (Python GC2D: same ancestors / bisection / budget / pairs, RC2 for WLO; chain pairs
identical to C++ on 27/30 tasks, the rest differ by ~2% explored-state accounting; labels acting identically
on a product are merged, 20x faster). Outputs in ~/data/claude-jobs/abf93c5f/orders/lab/.

Offline, neutral library, 518 dev tasks, vs py_100k_reach (6123):
cpp_100k_reach 6084 (72/43), v6_interact 6114 (33/24), v1_stepopt 6120 (27/23; changes chains on 30% of
tasks), v3_serial 6122 (1/0; a serialising goal order exists on only 9% of tasks), v5b_reachall 6139 (14/24),
v6_triples 6140 (35/47), v5a_relaxed 6154 (111/115), v4_astar 6197 (32/68), v14 (A*+stepopt) 6216 (44/91),
v4_astar_20k 6310 (54/134), py_gc2d 6355, gc2d 6360. v2 (local search on sum of abstraction horizons):
6150 vs 6151, moves on 48/576 tasks.
A* with max single-factor goal distance generates about as many states as BFS (580M vs 586M) and does not
reduce depth-1 fallbacks (2464 vs 2456): heuristic too weak (ancestors have no goal). Two-factor pattern
heuristic (v4_pair) under test. Selective copies prepared (all 189 tasks/949 copies, crit 170/563,
crit1 184/759) for real runs (script lab/real_lab.sh).

Real runs (2026-11-22, sigma_bs, kissat, 60 s, 4 jobs on CPUs 0-3, frozen binary downward-real-1121,
576 dev tasks; results lab/real/): solved / sum H on the 505 commonly solved / better-worse vs py_100k_reach /
search time on common:
  gc2d 519 / 1704 / 40-96 / 802 s;  cpp_100k_reach 519 / 1621 / 34-31 / 652 s;  py_100k_reach 521 / 1625 / - / 658 s;
  v1_stepopt 523 / 1613 / 22-12 / 648 s (best: -0.7% vs py100k, -5.3% vs gc2d, 106-42 vs gc2d);
  v6_interact 521 / 1622 / 20-15 / 716 s;  v5a_relaxed 519 / 1669 / 30-73 / 723 s;  v4_astar 522 / 1642 / 21-39 / 662 s.
Selective copies on top of py_100k_reach (tasks whose chains repeat a label; lab/real_copies_*):
  all: 189 tasks, 949 copies, H 579 -> 510 (-11.9%), 50 better / 0 worse, search -10%;
  crit (only chains with maximal breaks): 170 tasks, 563 copies, H 543 -> 481 (-11.4%), 45/0, search -15%;
  crit1: 184 tasks, 759 copies, -11.7%, 46/0, search -9%.  Copies now save time (earlier +31%).
Two-factor A* heuristic (pair products <= 50k states, 80 tasks): -26% generated states, -8% depth-1 fallbacks,
but offline level (713 vs 715, 12/13) -> A* is a performance tool, not a quality gain.

C++ port (wt-unified, label-orders branch, uncommitted at time of writing):
* dedup_product_labels (default on): labels acting identically on a product are merged in product_bfs. 100k orders
  byte-identical on all 573 tasks both binaries finished; order time sum 3383 s -> 1903 s (-44%), mean 5.9 -> 3.3 s,
  max 298 -> 90 s, 3 fewer timeouts at 300 s (4 jobs, idle machine).
* step_optimal_rounds (default 0): sweeps in each chain's product under the current order (product_sweep), replace if
  fewer steps, re-merge. Changes 177/576 orders; order time x3.2 vs dedup.
R4 second batch (lab/real2, lab/real_copystep_*), 502 commonly solved:
  cpp_stepopt 516 solved / 1598 / 17-17 vs cpp_100k_reach (1600) -> level, 3 fewer solved; py v1 523 / 1593 / 44-37.
  Copies on the v1_stepopt base (136 tasks): crit -11.3% steps (38/0), search -10%; all -12.1% (39/0), search +38%,
  solved -2. => critical copies are the robust win (both bases: ~-11% steps, -10..-15% search time, never worse).

Final ablations (2026-11, real runs, sigma_bs, 60s, CPUs 0-3):
  Placement: GC-R(20k) (= GC2D + reach placement) 490 held-out solved vs GC2D 475 (McNemar p<0.001), time 0.60 on 473
  common, dev steps -1.5% (56/34, p=0.03). 100k with layer insertion alone: no coverage gain (473 held-out).
  GC-R(100k) vs GC-R(20k): dev -3.0% steps, -16% time (68/27, p<1e-4; time p=0.04); dev-random part 16/7 (p=0.09);
  held-out level (17/15, time 1.04). => placement essential, GC-R(20k) the cheaper default (order 1.0s vs 3.3s).
  GC-R(100k) vs GC2D: dev -4.6% (104/47), random part -3.0% (ns), held-out 17 vs 3 only-solved (p=0.003), time 0.66 pairwise.
  Shift ablation (no shift vs shift): GC2D +3.8% steps (54/0), GC-R(100k) +2.7% (41/0); search time with shift 0.73 / 0.80
  (p=0.01 / 0.05). Never worse with the shift.
  Round-5 additions (2026-11-23, queue5.sh, CPUs 0-3):
  Copies on GC-R(20k) (python py_gc2d_reach = N20k/B200k/reach): dev 167 tasks/497 copies -10.4% steps (38/1), held 220
  tasks/950 copies -9.1% (23/0); time and coverage n.s. Python 20k vs C++ gc2d_reach on those held tasks: +1.0% (3/6, ns).
  Shift on GC-R(20k): dev -3.6% (48/0), time 0.85 (p=0.04); held -3.2% (29/0), +8 solved, time 0.77 (p=0.06).
  Shift on GC-R(100k) held: -2.6% (23/0), +12 solved, time 0.77 (p=0.16).
  100k layer alone vs GC2D held: -1.4% (15/9, ns), time 0.745 (p=0.08).

Theory round (2026-11-23), monotone_anyplan_search.py (outputs: ~/data/claude-jobs/abf93c5f/orders/monotone_search2/):
  Old Conjecture 1 is FALSE: hand counterexample (6 labels u,v,l,z1..z3; chains u l v / v l u; generator order l u v) and
  random ones (8 in 14,000 cyclic tasks with arbitrary shortest chains; smallest 5 labels). All failures have inconsistent chains.
  Proven: consistent chains + components <= 3 labels -> 1 step (contiguity lemma + exchange). Revised conjecture:
  consistent chains, any size: 0 failures in 19,500. Existence of a working generator order: 0 failures in 20,500.
  BFS-lex chains (the generator's): 0 failures in 5,228. Deordered evidence (D_pi cover edges): 0 in 2,500, but on the
  real dev tasks level with GC-R(20k) offline (6289 vs 6290, 37/38) -> not adopted.
  Two-way steps (pattern <;<^-1 via copies of all labels in reverse): <= min(H<, H<^-1), <= ceil(n/2) per plan, tight;
  offline GC-R(20k) 519 dev tasks: single 6226, two-way 4652, doubled (<;<) 3245 -> doubled wins at equal size.

FDR port (2026-12, downward-sat-private branch fdr-label-orders; data ~/data/claude-jobs/abf93c5f/fdr_bench):
  Dev sample 691 tasks (<=6/domain dir, sigma, 30 s): tsort 387, relaxed 386, GC2D 385, GC-R(20k) 396, with chain
  time budget 5 s 398; all ancestors + no state budget + T=5s 407 (5% fewer steps than GC-R(20k), 63/27).
  Without a time budget, chains on tasks with many goals (openstacks/visitall/parking sat14) do not finish.
  Full IPC satisficing suite (2195 tasks, 66 domains): relaxed 1198, dall_nob_t5 1126, GC-R(20k) T5 1119, tsort 1026;
  steps on 947 common: tsort 5466, relaxed 3226, GC-R 2736, dall 2686. Relaxed wins miconic (+68), logistics00 (+32),
  tetris (+10), satellite (+8): near delete-free, relaxed reaches horizon 1-2; goal chains win hiking, scanalyzer,
  openstacks, pathways, mprime, depot. Dev sample (6/domain) underrepresented miconic/logistics.
  [The "near delete-free" reading and the per-task choice are superseded, see FTS vs FDR below.]
  VAL cannot parse plans > ~12k actions (visitall tsort); checked with validate_sas_plan.py: valid.

FTS vs FDR: why goal chains gain less on FDR (2026-12-06; scripts and data in ~/data/claude-jobs/abf93c5f/fdr_bench:
joint.py -> joint.jsonl, offline_pair.py -> offline_pair.jsonl, gen_chains.py -> chains/, plot_data*.py -> plots/):
  1. Coverage lead of relaxed layers = task-set artefact. 748 FDR tasks have no -shr FTS; among them all miconic and
     logistics (the transformation solves them without search). On the 1447 joint tasks GC-R leads in both:
     FTS tsort/relaxed/GC-R 944/943/983, FDR 792/801/836. Relaxed's lead is in the other 748 (397 vs 283).
  2. Same plan, same gain: FDR FF plan scored under both representations' orders (FTS via label maps, 917 tasks):
     GC-R/relaxed summed steps 0.909 FTS vs 0.917 FDR. Real runs (722 tasks solved by both orders in both):
     geomean 0.82 FTS (284/36) vs 0.86 FDR (273/85).
  3. The residual is abstraction truncation: depth-1 fallbacks 0.19 (FTS) vs 0.25 (FDR) of goals (atomic variables
     unshrunk -> depth-2 products exceed N/B). Spearman(FDR fallback share, delta log ratio) 0.38. Group with >=0.2 more
     fallbacks on FDR (117): GC-R/relaxed 0.92 FTS vs 1.15 FDR, all ancestors + T5 1.03; other 605: 0.82/0.79/0.78.
     Offline same split (0.95 vs 1.00 / 0.86 vs 0.86).
  => methods rank the same in both representations; on FDR bound the abstraction by time, not depth/state count.
  Paper: supplement sec:fdr, Figure fig:fdr-scatter (plots/fdr-scatter.tex, 9 panels).

Repeated orders on FDR (2026-12-06; option `repeat=k` of every ordering in downward-sat-r2e, build eval5;
data fdr_bench/rep/dev.jsonl, analysis rep/analyse_rep.py; 691 dev tasks, sigma, 30 s, CPUs 0-3):
  GC-R(20k) T5: 400 solved; x2 (<;<): 383, x3: 374; relaxed x2: 381 (relaxed x1 386 in real_all). All plans valid.
  x2 vs x1 on 375 common: steps 986 -> 611 (-38%), clauses/step x1.87, time ratio 1.41 (n=124), +8/-25 tasks.
  x3: steps -50%, clauses/step x2.73, time 1.62, +7/-33.
  => step reduction by copying all labels does not pay: solvability is limited by per-call cost, not the step count.
  Selective (critical) copies remain the right granularity. Offline "doubled wins at equal size" does not transfer.
  `concat(orderings=[...])` (component orders as copies; H* <= min over components) implemented, same size penalty.
Suite failure modes (suite_real.jsonl, GC-R(20k) T5): 1026 of 1076 unsolved reached a horizon but timed out in a later
  call; 882 unsolved by all four orders, GC-R stopped at horizon <= 4 on 569 of them (median last formula 1.06M clauses).

Controls for the FDR truncation explanation (2026-12-06; fdr_bench/analysis/controls_analysis.py, 722 paired tasks):
  GC-R/relaxed, high-fallback group (117): FTS 20k 0.913, FTS 100k 0.909 | FDR 20k 1.153, FDR 100k T5 0.966,
  FDR all-anc T5 1.026, FDR d1 T5 1.082. Low group (605): 0.816/0.799 | 0.795/0.782/0.782/0.840.
  => truncated depth-2 chains are worse than consistent depth-1 chains; untruncating fixes FDR, changes nothing on FTS.
  Other checks (analysis/review_checks.py): domain-level no FDR-vs-FTS difference (16/15 of 41 domains); hi group in
  14 domains (pegsol, parcprinter, rovers, satellite, tpp, ...); within-domain 8/2 (p=0.11).

Miconic and Algorithm C (fdr_bench/probe, sched/; schedule engine, one_by_one lengths, 4 calls, 1 s turns, 30 s):
  miconic s11-0: same formulas for both orders; relaxed SAT at H=2 in 4 ms; GC-R needs H=4, UNSAT H=2 6.7 s, H=3 72 s,
  SAT H=4 0.02 s. Algorithm C: 2 s.
  Coverage AlgC vs one-by-one: dev GC-R 401/400, relaxed 389/386 (solved tasks slower, x1.17/x1.29);
  miconic GC-R 116/82, relaxed 150/150; logistics00 75/69, 104/101; tetris 3/4, 6/14 (formula generation of 4 open
  calls of ~1M clauses each eats the budget).

Improvement directions for solvability (2026-12-06, from the data above):
  1. Per-call cost, not step count, limits solvability: 1026/1076 GC-R failures time out in a call; 882 suite tasks
     unsolved by every order, mostly at horizon <= 4 with ~1M-clause formulas; repeating the order halves steps and
     loses tasks. Orders should be judged by (formula size x hardness) along the horizons actually tried.
  2. Hard UNSAT calls below H* (miconic): an order with larger H* pays proofs, not just steps. Remedy on the engine
     side: Algorithm C with sub-second turns and interruptible/lazy formula generation (the FDR engine has 1 s
     granularity and uninterruptible generation; on FTS increment 1 / 500 ms / 4 calls was best).
  3. No truncated abstractions: shrink the ancestor product (bisimulation/label reduction w.r.t. the goal factor,
     what the FTS transform does) instead of dropping ancestors by prefix; or bound by time (all ancestors + T).
  4. Copies with a size budget: only copies whose clause cost per removed chain break is small (critical copies
     are a special case; copying all labels does not pay).
  5. Hypothesis to test: miconic's UNSAT hardness comes from passenger symmetry; orders that treat symmetric goals
     symmetrically, or symmetry breaking in the encoding, would make the proofs below H* cheap.
  Not pursued: per-domain/per-task choice of orders (user: understand the methods instead).

concat(GC-R(20k) T5 ; relaxed) on FDR (2026-12-07, build eval6, fdr_bench/concat/): never more steps than min of
  the two (0 of 355), steps 587 vs GC 898 vs relaxed 1090 on common dev tasks, but dev solved 386 (GC 400, relaxed
  386); gap domains miconic 122 / logistics00 83 / tetris 7 (GC 82/69/4, relaxed 150/101/14). Same lesson as repeat.
Domain-level checks (FTS, lab data): placement held-out coverage +15 = 7 domains more / 1 fewer (p=0.07, 8 tasks in
  freecell); placement dev steps domains 14/6 (p=0.12); shift 15/0 dev, 10/0 held; copies 14/0 dev, 8/0 held.
  FDR suite without the 392 dev tasks: relaxed 1003, GC-R 922 of 1803; GC-R 15% fewer steps.
Paper status 2026-12-07: 15 pages + refs (user allows 15; clarity first), all proofs in main text, FDR section in main
  text; reviewer round 8: 0, round 9: +1 (weak accept); round-9 points addressed afterwards, not re-reviewed.

shr vs atomic FTS, same planner (2026-12-07/08; ~/data/claude-jobs/abf93c5f/ntr, dataset ~/data/label-plan-dataset/ipc-ntr):
  1499 tasks, sigma_bs 60 s 1700 MB, orders computed per representation (atomic: GC-R(20k) fails on 22, baselines 12).
  Solved atomic/shr: tsort 768/971, relaxed 820/970, GC-R(20k) 854/1009. Steps shr/atomic 0.94-0.96 (CIs incl. 1).
  GC-R/relaxed 0.85 atomic vs 0.84 shr (793 tasks). Clauses/step x0.37-0.41, search time x0.12-0.13; labels x0.26,
  states x0.79. FDR high-fallback group (116): GC-R/relaxed atomic 1.15 vs shr 0.91, fallback share 0.64 vs 0.20 (C++
  GOALCHAINS stats, ntr/gc and ntr/shr_gc). => transformation = smaller formulas (label reduction), orders unaffected.
  Analysis: ntr/analysis/compare.py. Miconic 600 s (fdr_bench/analysis/miconic600.jsonl): the 30-s unfinished call is
  UNSAT on 43/68; 15 solved (14 above relaxed's horizon), 53 unsolved.
  Pipeline corollary hypotheses (serial/serial.jsonl): goal chains serialisable on 201/1443 shr tasks, bound loose.

Paper status 2026-12-08: reviewer rounds 10-14 (15 pages allowed, clarity first, no Madagascar request):
  +1, +2, +2, +3, +3 (confirmation). New since round 10: Proposition transform (shrinking/label reduction/pruning),
  Corollary pipeline, distance to best known order (161 random dev tasks, FF/LAMA reference: GC-R(20k) 1.07,
  GC-R(100k) 1.03, relaxed 1.35, tsort 1.69), shr-vs-atomic section, atomic-FTS vs FDR horizon agreement (734/735,
  769/770), FTS plan validation sample (600/600 valid, ntr/validate). Backups: ~/data/claude-jobs/abf93c5f/paper_r8/.

Upper-case bug (fixed 2026-12-08): eval_orders.py passed the FTS dump path with the task's own case to load_fts; the
option parser lower-cases it, so the 56 tasks with upper-case names (19 dev, 37 held-out: airport MUC, blocks, satellite
HC) failed with exit code 33 in every FTS real-run batch (shr and atomic). Rerun with the same settings
(~/data/claude-jobs/abf93c5f/rerun_case/; backups results.jsonl.bak_case). Coverage +12..+27 per order; GC-R vs
relaxed: dev 14.0% (was 14.6), held 26.7% (24.8); literature orders 34-54% (31-48); shr vs atomic: tsort 794/1005,
relaxed 859/1010, GC-R 893/1050; truncation group 129 tasks, paired 1.27 [1.04, 1.49]. All numbers in the paper were
recomputed with rerun_case/paper_numbers.py (validated to reproduce the old numbers from the backups).

Ablation of -shr (2026-12-08..11; ~/data/claude-jobs/abf93c5f/abl, dumps ~/data/label-plan-dataset/ipc-{lr,sh,mrg,d100,m100},
analysis abl/analyse.py): same 1499 tasks, sigma_bs 60 s, orders recomputed per representation.
  solved tsort/relaxed/GC-R: atomic 794/859/893, lr 890/887/927, sh 836/879/968, shr 1005/1010/1050,
  mrg (shr + merge_local_guard 1000) 997/1002/1048, DFP-100 689/709/763, MIASM-100 695/698/737 (IJCAI -fwb-lr-d100/m100;
  transformation > 600 s on 275/407 tasks, solved outright 75/135 counted solved).
  GC-R steps vs atomic: lr 1.29, sh 0.88, shr 0.95, mrg 0.94 (DFP 1.09, MIASM 1.01 on finished tasks);
  clauses/step: lr 0.56, sh 0.81, shr 0.41; time: 0.57, 0.42, 0.13; d100/m100 clauses x3.3/x1.7, time x14/x4.
  GC/relaxed 0.79-0.87 everywhere. Labels: lr x0.36, sh x0.88, shr x0.27. Fallback share: atomic .35, lr .35, sh .32, shr .31.
  => directions of the transformation proposition confirmed; components synergistic; aggressive merging bad for sigma_bs.

## Review round 9 (2026-12-11/12): ablation confounds, reconstruction validation

Data/scripts: `~/data/claude-jobs/abf93c5f/{abl/pr,abl/atomic100k,recon,review9}`; queue `abl/queue3.sh`.

* **Pruning only** (`pr`: transform_merge_and_shrink without label reduction and shrinking, shr's pruning): coverage
  tsort/relaxed/GC-R 798/857/892 (atomic 794/859/893); GC-R steps x0.99, clauses/step x0.97, time x0.99, labels x0.99.
  Pruning does not confound the lr/sh rows.
* **Interaction lr x sh** (853 tasks all four solve): steps lr 1.285, sh 0.891 (product 1.145), shr 0.963. Mechanism:
  labels relevant in exactly one factor are in 38% of GC-R plan breaks on atomic, 23% on lr, ~0 after shrinking (weak
  bisimulation makes them silent; reconstruction inserts 15-17% of the operators after shrinking, 28/33% for d100/m100).
* lr has fewer steps than atomic on 19-51 tasks per order (impossible for the optimum by Prop. transform -> order effects).
* Limited merging merges on 134/1492 tasks; there GC-R steps x0.955 (8/1), clauses/step x0.92-0.94, coverage 73 vs 72.
* d100/m100 per factor 7.6/6.9x states and transitions of atomic factors (188-task common sample).
* **Total-time coverage** (translation+transformation from dump logs, GC-R order time, search) within 120 s: atomic 893,
  pr 892, lr 898, sh 961, shr 1041, mrg 1015, d100 649, m100 544.
* **GC-R(100k) on the atomic FTS** for the truncated group (149 tasks): fallback 0.65 -> 0.46, GC/relaxed 1.13 -> 0.97
  (128 tasks), 100k vs 20k fewer/more 38/7 (p=3e-6), 413 -> 348 steps.
* **Reconstruction validation** (`recon/recon.py`): every GC-R(20k)-solved run of atomic/pr/lr/sh/shr/mrg plus 200 each
  of d100/m100 (6178) repeated from PDDL with transform + order file + sigma_bs + plan reconstruction (frozen binary
  downward-real-1121), plan checked with validate_sas_plan.py and VAL. 6155 reproduced the dumped transformed task
  (label plan replays on the dump) -> all valid; 23 runs on 13 tasks (airport MUC p25-p27/p39/p40, organic p06, trucks
  p18-p22, woodworking p15/p16) did not reproduce the labels with either binary; the 9 plans found there are valid. 0
  invalid plans of 6169. Needs 5 GB for agricola p01 (translation + transformation + search in one process).
* Headline intervals (domain bootstrap, ratio of sums): rnd200 vs input/disabling/tsort 41/42/36% [23-52], vs relaxed
  19.9% [8.4, 31.0]; dev 34-37%, relaxed 14.0% [7.3, 23.4]; held 49-54%, relaxed 26.7% [17.8, 35.1]
  (`review9/headline_ci.py`).

### Review rounds 10-13 (2026-12-12): reached +3
* Dev set frame: the 200 random dev tasks were drawn from the 717 non-gap tasks GC2D had solved in the earlier runs
  (1,093 solved there incl. tidybot p03 only with sigma_bs); held-out = other 517 solved + 406 unsolved. Paper now leads
  with all 1,499 tasks (pairwise ratio of summed steps): 40-43% vs literature, 19% [12,27] vs relaxed
  (`review9/all1499.py`); Table S1 has an "all" column.
* Distance to the FF/LAMA reference over all 951 tasks: GC-R(20k) 1.26, GC-R(100k) 1.22, relaxed 1.56, tsort 2.11
  (gap 1.52, non-gap 1.06).
* Atomic FTS: GC-R vs tsort 42.7% [25,60] fewer steps, vs relaxed 15.3% [7,26].
* GC-R(20k) order time over 1,499: median 0.3 s, p90 3.9, max 190 s; counted against 60 s -> 1047 of 1050.
* The 37 library tasks without a GC2D order: no order solves any (GC-R order on 18, baselines on 35; review9/nogc2d).
* Intervention control (abl/atomic100k_ctrl, 150 random low-diff tasks): 100k/20k 0.96 [0.91,1.00] (8/3), fallback
  0.31 -> 0.28; group 0.86 [0.76,0.99]; difference 0.90 [0.79,1.05] n.s.
* Validation extras: 400 shr baseline runs (100 each input/disabling/tsort/relaxed) all valid from PDDL; 200/297 GC-RC
  plans replay on the copy FTS and, via rho, on the shr FTS.
* Paper backups: ~/data/claude-jobs/abf93c5f/paper_r8 .. paper_r13, paper_final_r13.

## Relaxed h^add (2026-12-18)

`label_order_relaxed(hadd=true)`: order by the h^add cost of a label's precondition (unit costs; per factor the cheapest
reached source state, a state costs 1 + label cost with the factor's term replaced by the source; fixpoint), ties by id.
Checked against a Python reimplementation (`hadd_orders.py --check`) on 12 tasks; default relaxed order unchanged.
FDR port `relaxed(hadd=true)` identical formula; default unchanged on 8 tasks (eval4 vs eval7).

FTS shr, 1,499 tasks, one batch with relaxed layers (60 s, sigma_bs, `~/data/claude-jobs/abf93c5f/hadd/fts`):
relaxed 1012 vs hadd 1002 solved (21/11 only-one, p=0.11; losses pipesworld-notankage 6, freecell 4, data-network 3);
on 991 both: 3285 vs 3242 steps (1.3% [-1.3, 4.9]; 92/74 tasks p=0.19; domains 13/9), airport -41, parcprinter +25,
trucks +10; time ratio 1.09 (195). The hadd order failed on 6 tasks (120 s / 1.2 GB, pipesworld p45, tidybot), none
solved by relaxed either. => no improvement on FTS.
Pending: FDR suite relaxed_s vs relaxed_hadd_s (eval7), GC-R with leftover_hadd (FTS) / placement_hadd (FDR, eval8):
`~/data/claude-jobs/abf93c5f/hadd/queue2.sh`.
