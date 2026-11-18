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
