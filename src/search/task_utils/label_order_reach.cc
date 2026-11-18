#include "label_order_finder.h"

#include "../task_representation/fts_task.h"
#include "../task_representation/transition_system.h"
#include "../option_parser.h"
#include "../plugin.h"

#include <algorithm>
#include <climits>
#include <deque>
#include <iostream>
#include <map>
#include <memory>
#include <set>
#include <unordered_map>

using namespace std;
using task_representation::FTSTask;
using task_representation::Transition;
using task_representation::TransitionSystem;

/*
  label_order_reach(base=...): leftover placement by reachability.

  The labels on the base order's abstract plans (its chain_pairs, e.g. the goal chains) keep their
  relative order. Replaying them on every factor as sets of states -- a label maps the set to its
  successors where it has transitions from it, and leaves it alone where it has none -- gives the
  states of every factor before each chain position. Every other label l moves into the gap p
  (between chain positions) minimising

      sum over the factors f where l has a precondition of
          the BFS distance in f from the states at p to the states where l is applicable,

  i.e. where a state in which l can be executed is easiest to reach. Ties go to the gap closest to
  l's own gap in the base order; with direction=later, only l's own gap and later ones are
  considered; with min_gain > 1, l stays in its own gap unless that costs at least min_gain more.
  Within a gap the moved labels keep their base order. Same algorithm as
  experiments/label_plans/reach_placement.py.
*/
namespace label_order_finder {
namespace {
const long long INF = 1LL << 30;

bool is_noop(const TransitionSystem &ts, int label) {
    const vector<Transition> &tr = ts.get_transitions_with_label(label);
    if ((int)tr.size() != ts.get_size())
        return false;
    for (const Transition &t : tr)
        if (t.src != t.target)
            return false;
    set<int> src;
    for (const Transition &t : tr)
        src.insert(t.src);
    return (int)src.size() == ts.get_size();
}

class LabelOrderFinderReach : public LabelOrderFinder {
    shared_ptr<LabelOrderFinder> base;
    bool later;
    int min_gain;
    int max_factor;
public:
    explicit LabelOrderFinderReach(const options::Options &opts)
        : base(opts.get<shared_ptr<LabelOrderFinder>>("base")),
          later(opts.get<bool>("later")),
          min_gain(opts.get<int>("min_gain")),
          max_factor(opts.get<int>("max_factor")) {
    }

    vector<int> find_order(const FTSTask &task) override {
        vector<int> order = base->find_order(task);
        chain_pairs = base->chain_pairs;
        const int L = task.get_num_labels();
        const int F = task.get_size();
        vector<char> chain(L, 0);
        for (auto [a, b] : chain_pairs) { chain[a] = 1; chain[b] = 1; }
        vector<int> corder, cpos;
        for (size_t i = 0; i < order.size(); i++)
            if (chain[order[i]]) { corder.push_back(order[i]); cpos.push_back(i); }
        if (corder.empty()) {
            cout << "REACHORDER chain_labels 0 moved 0" << endl;
            return order;
        }
        // per factor: successors by label, the (non-self-loop) graph, preconditions
        vector<vector<char>> relevant(F, vector<char>(L, 0));
        vector<vector<vector<int>>> graph(F);
        vector<map<int, vector<int>>> pre(L);   // l -> f -> states where l is applicable (if not all)
        for (int f = 0; f < F; f++) {
            const TransitionSystem &ts = task.get_ts(f);
            graph[f].assign(ts.get_size(), {});
            for (int l = 0; l < L; l++) {
                if (is_noop(ts, l))
                    continue;
                relevant[f][l] = 1;
                set<int> src;
                for (const Transition &t : ts.get_transitions_with_label(l)) {
                    src.insert(t.src);
                    if (t.src != t.target)
                        graph[f][t.src].push_back(t.target);
                }
                if ((int)src.size() < ts.get_size())
                    pre[l][f] = vector<int>(src.begin(), src.end());
            }
            for (auto &v : graph[f]) { sort(v.begin(), v.end()); v.erase(unique(v.begin(), v.end()), v.end()); }
        }
        // replay the chain labels: snapshots before every chain position and after the last
        vector<set<int>> cur(F);
        for (int f = 0; f < F; f++)
            cur[f] = {task.get_ts(f).get_init_state()};
        vector<vector<set<int>>> snaps{cur};
        for (int c : corder) {
            for (int f = 0; f < F; f++) {
                if (!relevant[f][c])
                    continue;
                set<int> nxt;
                for (const Transition &t : task.get_ts(f).get_transitions_with_label(c))
                    if (cur[f].count(t.src))
                        nxt.insert(t.target);
                if (!nxt.empty())
                    cur[f] = move(nxt);
            }
            snaps.push_back(cur);
        }
        // multi-source BFS distances, cached per (factor, state set)
        map<pair<int, set<int>>, unordered_map<int, int>> cache;
        auto dist = [&](int f, const set<int> &S) -> const unordered_map<int, int> & {
            auto key = make_pair(f, S);
            auto it = cache.find(key);
            if (it != cache.end())
                return it->second;
            unordered_map<int, int> d;
            deque<int> q;
            for (int s : S) { d[s] = 0; q.push_back(s); }
            while (!q.empty()) {
                int v = q.front(); q.pop_front();
                for (int w : graph[f][v])
                    if (!d.count(w)) { d[w] = d[v] + 1; q.push_back(w); }
            }
            return cache.emplace(key, move(d)).first->second;
        };
        auto cost = [&](int l, const vector<int> &fs, int p, long long bound) {
            long long c = 0;
            for (int f : fs) {
                const unordered_map<int, int> &d = dist(f, snaps[p][f]);
                long long m = INF;
                for (int s : pre[l][f]) {
                    auto it = d.find(s);
                    if (it != d.end() && it->second < m)
                        m = it->second;
                }
                c += m;
                if (c > bound)
                    break;
            }
            return c;
        };
        vector<vector<int>> placed(corder.size() + 1);
        int moved = 0;
        for (size_t i = 0; i < order.size(); i++) {
            int l = order[i];
            if (chain[l])
                continue;
            vector<int> fs;
            for (auto &[f, states] : pre[l])
                if (task.get_ts(f).get_size() <= max_factor)
                    fs.push_back(f);
            int home = lower_bound(cpos.begin(), cpos.end(), (int)i) - cpos.begin();
            long long best_c = LLONG_MAX;
            int best_d = INT_MAX, best_p = home;
            for (int p = later ? home : 0; p <= (int)corder.size(); p++) {
                long long c = cost(l, fs, p, best_c == LLONG_MAX ? LLONG_MAX : best_c);
                int dd = abs(p - home);
                if (c < best_c || (c == best_c && dd < best_d)) {
                    best_c = c; best_d = dd; best_p = p;
                }
            }
            if (best_p != home && min_gain > 1 && cost(l, fs, home, LLONG_MAX) - best_c < min_gain)
                best_p = home;
            moved += best_p != home;
            placed[best_p].push_back(l);
        }
        vector<int> result;
        for (size_t p = 0; p <= corder.size(); p++) {
            for (int l : placed[p])
                result.push_back(l);
            if (p < corder.size())
                result.push_back(corder[p]);
        }
        cout << "REACHORDER chain_labels " << corder.size() << " moved " << moved << endl;
        return result;
    }
};

shared_ptr<LabelOrderFinder> _parse(OptionParser &parser) {
    parser.document_synopsis("Leftover placement by reachability",
        "Labels on the base order's abstract plans keep their order; every other label moves to "
        "the gap where a state in which it is applicable is easiest to reach.");
    parser.add_option<shared_ptr<LabelOrderFinder>>("base", "base order (with chain_pairs)");
    parser.add_option<bool>("later", "a label only moves to its own gap or a later one", "true");
    parser.add_option<int>("min_gain", "move only if the own gap costs at least this much more", "1");
    parser.add_option<int>("max_factor", "factors with more states are ignored in the cost", "3000");
    options::Options opts = parser.parse();
    if (parser.help_mode() || parser.dry_run())
        return nullptr;
    return make_shared<LabelOrderFinderReach>(opts);
}

PluginShared<LabelOrderFinder> _plugin("label_order_reach", _parse);
}
}
