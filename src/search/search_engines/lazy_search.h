#ifndef SEARCH_ENGINES_LAZY_SEARCH_H
#define SEARCH_ENGINES_LAZY_SEARCH_H

#include "../evaluation_context.h"
#include "../evaluator.h"
#include "../global_state.h"
#include "../open_list.h"
#include "../search_engine.h"
#include "../search_progress.h"
#include "../search_space.h"

#include <memory>
#include <vector>

class GlobalOperator;
class Heuristic;

namespace options {
class Options;
}

namespace lazy_search {
class LazySearch : public SearchEngine {
protected:
    std::unique_ptr<EdgeOpenList> open_list;

    // Search behavior parameters
    bool reopen_closed_nodes; // whether to reopen closed nodes upon finding lower g paths
    bool randomize_successors;
    bool preferred_successors_first;
    std::shared_ptr<utils::RandomNumberGenerator> rng;

    std::vector<Heuristic *> heuristics;
    std::vector<Heuristic *> preferred_operator_heuristics;
    std::vector<Heuristic *> estimate_heuristics;

    GlobalState current_state;
    StateID current_predecessor_id;
    OperatorID current_operator;
    int current_operator_cost;
    int current_g;
    int current_real_g;
    EvaluationContext current_eval_context;
    // the evaluated node with the lowest h of the first heuristic (ties: larger g)
    StateID frontier_state_id = StateID::no_state;
    int frontier_h = -1;
    int frontier_g = -1;
    // every evaluated node with h == frontier_h (the plateau), at most frontier_cap
    std::vector<StateID> frontier_plateau;
    static const size_t frontier_cap = 1000;

    virtual void initialize() override;
    virtual SearchStatus step() override;
public:
    virtual bool get_frontier_plan(Plan &plan, int &h, int &g) const override;
    virtual int get_frontier_plateau(std::vector<Plan> &plans) const override;
protected:

    void generate_successors();
    SearchStatus fetch_next_state();

    void reward_progress();

    void insert_operators(const std::vector<OperatorID> & successor_operators,
                          std::function<bool(OperatorID)> is_preferred);
    std::vector<OperatorID> get_successor_operators(
        std::vector<OperatorID> & applicable_operators,
        const ordered_set::OrderedSet<OperatorID> &preferred_operators) const;

    // TODO: Move into SearchEngine?
    void print_checkpoint_line(int g) const;

public:
    explicit LazySearch(const options::Options &opts);
    virtual ~LazySearch() = default;

    void set_pref_operator_heuristics(std::vector<Heuristic *> &heur);

    virtual void print_statistics() const override;
};
}

#endif
