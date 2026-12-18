#ifndef LABEL_ORDER_FINDER_H
#define LABEL_ORDER_FINDER_H

#include <utility>
#include <vector>
#include <memory>
#include <string>


namespace task_representation {
    class FTSTask;
}

namespace options {
    class Options;
}

namespace utils {
    class RandomNumberGenerator;
}

namespace label_order_finder {
    /*
      Relaxed-reachability layer of every label (see LabelOrderFinderRelaxed),
      -1 for labels never applicable under the delete relaxation. Writes the
      number of non-empty layers to *num_layers if given.
    */
    std::vector<int> relaxed_layers(const task_representation::FTSTask &fts_task, int *num_layers = nullptr);
    // h^add of every label's precondition (unit costs); numeric_limits<long long>::max() / 4 if never applicable
    std::vector<long long> relaxed_hadd_costs(const task_representation::FTSTask &fts_task);

    class LabelOrderFinder {
    public:
        virtual std::vector<int> find_order(const task_representation::FTSTask &fts_task) = 0;
        // consecutive labels of the abstract plans the order was built from, if the finder has any
        // (label_order_goal_chains); filled by find_order
        std::vector<std::pair<int, int>> chain_pairs;
    };

    class LabelOrderFinderRandom : public LabelOrderFinder {
        std::shared_ptr<utils::RandomNumberGenerator> rng;
    public:
        LabelOrderFinderRandom(const options::Options &opts);
        std::vector<int> find_order(const task_representation::FTSTask &fts_task) override;
    };

    class LabelOrderFinderLinear : public LabelOrderFinder{
        public:
        LabelOrderFinderLinear(const options::Options &opts);
        std::vector<int> find_order(const task_representation::FTSTask &fts_task) override;
    };

    class LabelOrderFinderReverse : public LabelOrderFinder{
        public:
        LabelOrderFinderReverse(const options::Options &opts);
        std::vector<int> find_order(const task_representation::FTSTask &fts_task) override;
    };

    /*
      Orders labels causally: if a label can be applied in state s of some
      factor, labels that can move *into* s there are preferred earlier.

      Self-loops are excluded -- they do not move into anything, and since a
      label that is irrelevant for a factor self-loops on every one of its
      states, including them would make almost every label its own
      predecessor.

      The relation is cyclic in general, so this is not a topological sort. It
      is Kahn's algorithm with forced placement: whenever nothing is free of
      unplaced predecessors, the label with the fewest unmet ones is placed
      anyway and those constraints are counted as violated. The violation
      count is reported, since it says how causal the resulting order really
      is.

      The label-to-label relation is never built. It is kept as producer and
      consumer sets per (factor, state), which is linear in the number of
      transitions; the explicit relation would be quadratic in the label count
      and hopeless for the label-rich tasks (cavediving has 14160 labels,
      matrix-multiplication 59535).
    */
    /*
      Orders labels by the layer of the relaxed planning graph in which they
      first become applicable.

      Start from the initial state of every factor. A label is applicable when
      each factor has some transition for it out of a state already reached.
      All applicable labels form the next layer; applying them adds their
      targets to the reached sets, which only ever grow -- this is the delete
      relaxation, so a state once reached stays reached and the layering is
      acyclic by construction. Labels never applicable go last, in label order.

      Labels within a layer are unordered with respect to each other and are
      emitted by index. Unlike the causal order this cannot contradict itself,
      because a label's layer is strictly greater than that of whatever first
      made it applicable.
    */
    class LabelOrderFinderRelaxed : public LabelOrderFinder{
        bool hadd;
        public:
        LabelOrderFinderRelaxed(const options::Options &opts);
        std::vector<int> find_order(const task_representation::FTSTask &fts_task) override;
    };

    class LabelOrderFinderCausal : public LabelOrderFinder{
        public:
        LabelOrderFinderCausal(const options::Options &opts);
        std::vector<int> find_order(const task_representation::FTSTask &fts_task) override;
    };

    /*
      Balyo's "Topological Ranking" (PhD thesis, 2013, sec. 3.4.2): depth-first
      post-order over the enabling graph, so that every label comes after the
      labels supporting it, and back edges (cycles) are ignored. A label l'
      supports l if in some factor l has a precondition on, l' has a
      non-self-loop transition into one of l's source states there. Roots are
      taken in label order; with goal_first, the labels that move a goal
      factor into a goal state are taken first, which addresses Balyo's own
      caveat that the ranking ignores the goal. Being depth-first, it keeps a
      label's supporter chain contiguous, which layering does not.
      strict_enabling: l' supports l only through a transition that enables
      l, i.e. starts in a state where l is not applicable and ends in one where
      it is. The post-order respects the order between strongly connected
      components (a label's supporters' components finish first); inside a
      component the order follows the DFS.
    */
    class LabelOrderFinderTSort : public LabelOrderFinder{
        bool goal_first;
        bool strict_enabling;
        public:
        LabelOrderFinderTSort(const options::Options &opts);
        std::vector<int> find_order(const task_representation::FTSTask &fts_task) override;
    };

    /*
      Approximates the plan-optimal order (experiments/optimal_label_order.py)
      without a plan.

      For every goal-relevant factor g, take g together with its direct
      causal ancestors -- factors on which a label that moves g has a
      precondition -- build their explicit product and find a shortest path
      to g's goal (and the goals of the other included factors) by BFS. Every
      such abstract plan is a chain of labels. Ancestors are added strongest
      first (most shared labels) and dropped again from the weakest end
      whenever the product exceeds max_states reachable states.

      The chains are then merged into one order by minimising the number of
      consecutive chain pairs (a,b) with b before a -- the same linear
      ordering problem the plan-optimal inferrer solves, on the multigraph of
      all chains together. The precedence graph is split into strongly
      connected components, which are ordered topologically at no cost; each
      component is ordered by exact MaxSAT (kissat, bef(x,y) variables,
      no-3-cycle clauses, bounded totalizer, descending bound) when it has at
      most exact_max_size labels, otherwise and as the MaxSAT's starting
      bound by the Eades-Lin-Smyth heuristic plus insertion local search.
      Labels in no chain follow `leftover`.

      The chains from different goals ignore each other, so unlike a
      plan-derived order this gives no horizon guarantee.
    */
    class LabelOrderFinderGoalChains : public LabelOrderFinder{
        int max_states;
        int exact_max_size;
        int step_optimal_rounds;
        int exact_conflicts;
        double exact_time_limit;
        int exact_max_calls;
        std::shared_ptr<LabelOrderFinder> leftover;
        bool verbose;
        int ancestor_depth;
        int subgoal_depth;
        int plans_per_goal;
        int plan_slack;
        int selection_rounds;
        bool leftover_support;
        bool leftover_layer;
        bool leftover_hadd;
        int goal_pairs;
        int state_budget;
        bool all_plans;
        int deep_giveup;
        int work_budget;
        // Incremental products per goal factor (merge one factor at a time,
        // prune unreachable and dead-end states after every merge):
        // 0 NONE (the product_bfs above), 1 RANKED, 2 CEGAR, 3 DFP_ROOT, 4 DFP
        int merge_strategy;
        bool merge_other_goals;
        bool merge_until_covered;
        int max_merges;
        bool merge_skip_too_big;
        double merge_build_factor;
        // Variant D: 0 NONE, 1 EXACT, 2 PRUNE, 3 PAIRS, 4 GREEDY
        int shrink;
        int prune_slack;
        double time_budget;
        // pairs for the MaxSAT: 0 PLAN (the chains only), 1 OPTIMAL, 2 SLACK, 3 ALL
        int exact_max_weight;
        int pair_source;
        int pair_slack;
        int pair_weight;
        int chain_weight;
        // 0 ALL: state pairs go into the MaxSAT; 1 LEFTOVER: the MaxSAT sees the
        // chains only, and the state pairs only move labels no chain mentions
        int pair_scope;
        bool pair_uncovered;
        bool report_flaws;
        // ties between independent components: 0 CHAIN (chain index, then position: chains
        // stay contiguous), 1 POSITION (relative position within the chain: chains interleave)
        int chain_tiebreak;
        int chain_order;          // 0 NONE, 1 AGENDA (reasonable goal orderings)
        long agenda_max_states;
        double agenda_time_limit;
        int chain_edges;      // 0 BASE, 1 DEPENDENCE, 2 INTERACTION
        int chain_schedule;   // 0 CHAIN, 1 INTERACTION (A), 2 SIMULATE (B)
        int dep_weight;
        int global_abstraction;   // 0 NONE, 1 ONLY, 2 ADD
        int global_shrink;        // as shrink
        int global_max_states;
        int global_samples;
        public:
        LabelOrderFinderGoalChains(const options::Options &opts);
        std::vector<int> find_order(const task_representation::FTSTask &fts_task) override;
    };

    /*
      Reads a (partial) label order from a file: one label id per line, lines
      starting with ';' are comments. Labels not mentioned in the file are
      appended in the order given by `leftover` (default: label_order_relaxed).

      Meant for experiments/optimal_label_order.py, which computes the order
      that packs a given plan into the fewest time steps; the labels that do
      not occur in that plan are exactly the ones the file leaves out.
    */
    class LabelOrderFinderFile : public LabelOrderFinder{
        std::string filename;
        std::shared_ptr<LabelOrderFinder> leftover;
        public:
        LabelOrderFinderFile(const options::Options &opts);
        std::vector<int> find_order(const task_representation::FTSTask &fts_task) override;
    };


}

#endif