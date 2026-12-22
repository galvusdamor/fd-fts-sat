#include "batch_step_encoder.h"

#include <algorithm>
#include <cassert>
#include <cmath>
#include <cstdlib>
#include <ostream>
#include <stdexcept>

using namespace std;

namespace batched_micro_steps {

// ---------------------------------------------------------------------------
// Clause store
// ---------------------------------------------------------------------------

ClauseSet::ClauseSet() : table(64, 0) {
}

static uint64_t hashClause(const int *literals, int size) {
    uint64_t h = 1469598103934665603ULL ^ uint64_t(size);
    for (int i = 0; i < size; i++) {
        h ^= uint64_t(uint32_t(literals[i]));
        h *= 1099511628211ULL;
    }
    return h ^ (h >> 31);
}

bool ClauseSet::insert(const int *literals, int size) {
    if ((usedSlots.size() + 1) * 2 > table.size()) {
        // rehash into a table of twice the size
        vector<uint32_t> bigger(table.size() * 2, 0);
        const size_t mask = bigger.size() - 1;
        usedSlots.clear();
        for (size_t offset = 0; offset < arena.size(); offset += arena[offset] + 1) {
            size_t slot = hashClause(&arena[offset + 1], arena[offset]) & mask;
            while (bigger[slot])
                slot = (slot + 1) & mask;
            bigger[slot] = uint32_t(offset + 1);
            usedSlots.push_back(uint32_t(slot));
        }
        table.swap(bigger);
    }
    const size_t mask = table.size() - 1;
    size_t slot = hashClause(literals, size) & mask;
    while (table[slot]) {
        const int *other = &arena[table[slot] - 1];
        if (other[0] == size && equal(literals, literals + size, other + 1))
            return false;
        slot = (slot + 1) & mask;
    }
    if (arena.size() + size_t(size) + 2 >= size_t(UINT32_MAX))
        throw runtime_error("clause store: too many clauses");
    table[slot] = uint32_t(arena.size() + 1);
    usedSlots.push_back(uint32_t(slot));
    arena.push_back(size);
    arena.insert(arena.end(), literals, literals + size);
    return true;
}

void ClauseSet::clear() {
    for (uint32_t slot : usedSlots)
        table[slot] = 0;
    usedSlots.clear();
    arena.clear();
}

Emitter::Emitter(ClauseSink &sink, bool verify) : sink(sink), verify(verify) {
}

void Emitter::beginTimeStep(int firstLabelVariable_, int numLabelVariables) {
    firstLabelVariable = firstLabelVariable_;
    lastLabelVariable = firstLabelVariable_ + numLabelVariables - 1;
}

void Emitter::beginBlock() {
    blockStore.clear();
    blockFirstVariable = sink.numVariables() + 1;
}

bool Emitter::addCanonical() {
    vector<int> &clause = buffer;
    // canonical form: sorted by variable, no repeated literal
    sort(clause.begin(), clause.end(), [](int a, int b) {
        const int va = abs(a), vb = abs(b);
        return va < vb || (va == vb && a < b);
    });
    size_t size = 0;
    for (size_t i = 0; i < clause.size(); i++) {
        if (size > 0 && clause[size - 1] == clause[i])
            continue;
        if (size > 0 && clause[size - 1] == -clause[i]) {
            tautologies++;
            return false;
        }
        clause[size++] = clause[i];
    }
    clause.resize(size);

    bool hasNew = false, hasLabel = false, hasOther = false;
    for (int literal : clause) {
        const int variable = abs(literal);
        if (variable >= blockFirstVariable)
            hasNew = true;
        else if (variable >= firstLabelVariable && variable <= lastLabelVariable)
            hasLabel = true;
        else
            hasOther = true;
    }
    const bool blockLocal = hasNew || (hasLabel && hasOther);
    ClauseSet &store = blockLocal ? blockStore : formulaStore;
    if (!store.insert(clause.data(), (int)clause.size())) {
        duplicates++;
        return false;
    }
    if (verify && !verifyStore.insert(clause.data(), (int)clause.size())) {
        missed++;
        return false;
    }
    if (!blockLocal && !hasLabel)
        oldOnly++;
    sink.addClause(clause);
    emitted++;
    return true;
}

bool Emitter::add(const vector<int> &literals) {
    buffer.assign(literals.begin(), literals.end());
    return addCanonical();
}

bool Emitter::add(int a) {
    buffer.assign({a});
    return addCanonical();
}

bool Emitter::add(int a, int b) {
    buffer.assign({a, b});
    return addCanonical();
}

bool Emitter::add(int a, int b, int c) {
    buffer.assign({a, b, c});
    return addCanonical();
}

void Statistics::print(ostream &out) const {
    out << "Batched micro-steps statistics (first time step):" << endl;
    out << "  layer variables            : " << layerVars << endl;
    out << "  chain helper variables     : " << helperVars << endl;
    out << "  self-loop variables        : " << selfLoopVars << endl;
    out << "  at-most-one aux variables  : " << amoAuxVars << endl;
    out << "  at-least-one (16)          : " << atLeastOne << endl;
    out << "  at-most-one (16)           : " << atMostOne << endl;
    out << "  frame clauses (22)         : " << frame << endl;
    out << "  frame via self-loop var    : " << frameSelfLoop << endl;
    out << "  src -> -label (6)          : " << projSource << endl;
    out << "  label -> -tgt (7)          : " << projTarget << endl;
    out << "  src -> -tgt (8)            : " << projPair << endl;
    out << "  ternary (5)                : " << ternary << endl;
    out << "  dual label -> src (26)     : " << dualSource << endl;
    out << "  dual label -> tgt (27)     : " << dualTarget << endl;
    out << "  dual src+label -> tgt (9)  : " << dualRow << endl;
    out << "  dual label+tgt -> src      : " << dualColumn << endl;
    out << "  chains (13-15)             : " << chains << endl;
    out << "  looping primal (23, 24)    : " << loopPrimal << endl;
    out << "  looping dual               : " << loopDual << endl;
    out << "  looping flexible (25)      : " << loopFlexible << endl;
    out << "  looping valid (23, 24)     : " << loopSound << endl;
    out << "  looping ternary            : " << loopTernary << endl;
    out << "  plain micro-steps (17-31)  : " << plain << endl;
    out << "  links to next state        : " << links << endl;
}

// ---------------------------------------------------------------------------
// Structure of a time step
// ---------------------------------------------------------------------------

struct ScheduleEncoder::Scratch {
    // per state; everything is reset after use, for the touched states only
    vector<vector<int>> tgtOf, srcOf;   // transitions of one label
    vector<vector<int>> successors;     // targets of the non-self-loop transitions of the batch
    vector<vector<int>> entering;       // indices in bf.moving of the labels that enter the state from another one
    vector<vector<int>> leaving;        // indices in bf.moving of the labels that leave the state
    vector<char> selfLoop, isSrc, isTgt, isNew, dualSrc, dualTgt, mark, unsound23, unsound24, rowDual, colDual;
    vector<int> clause, helpers, backHelpers;
    vector<pair<int, int>> zeros;

    explicit Scratch(int numStates)
        : tgtOf(numStates), srcOf(numStates), successors(numStates), entering(numStates), leaving(numStates),
          selfLoop(numStates, 0), isSrc(numStates, 0), isTgt(numStates, 0), isNew(numStates, 0),
          dualSrc(numStates, 0), dualTgt(numStates, 0), mark(numStates, 0), unsound23(numStates, 0),
          unsound24(numStates, 0), rowDual(numStates, 0), colDual(numStates, 0) {
    }
};

ScheduleEncoder::ScheduleEncoder(shared_ptr<const TaskInfo> task_, vector<Batch> batches_, vector<int> schedule_,
                                 const EncoderConfig &config_)
    : task(std::move(task_)), batches(std::move(batches_)), schedule(std::move(schedule_)), config(config_) {
    const int numFactors = (int)task->numStates.size();

    // Label variables per occurrence, numbered by (occurrence number, label id).
    struct Occurrence {
        int number, label, step, position;
    };
    vector<Occurrence> all;
    vector<int> count(task->numLabels, 0);
    ranks.resize(schedule.size());
    for (size_t step = 0; step < schedule.size(); step++) {
        const Batch &batch = batches[schedule[step]];
        ranks[step].resize(batch.size());
        for (size_t position = 0; position < batch.size(); position++)
            all.push_back({count[batch[position]]++, batch[position], (int)step, (int)position});
    }
    sort(all.begin(), all.end(), [](const Occurrence &a, const Occurrence &b) {
        return a.number < b.number || (a.number == b.number && a.label < b.label);
    });
    totalLabelVariables = (int)all.size();
    occurrences.resize(all.size());
    for (size_t rank = 0; rank < all.size(); rank++) {
        ranks[all[rank].step][all[rank].position] = (int)rank;
        occurrences[rank] = {all[rank].label, all[rank].step};
    }

    // The batches in the factors.
    batchInFactor.resize(numFactors);
    vector<vector<pair<int, int>>> factorsOfBatch(batches.size());
    for (size_t b = 0; b < batches.size(); b++) {
        const Batch &batch = batches[b];
        for (size_t position = 0; position < batch.size(); position++) {
            for (auto [f, index] : task->byLabel[batch[position]]) {
                vector<BatchInFactor> &list = batchInFactor[f];
                if (list.empty() || list.back().batch != (int)b) {
                    list.emplace_back();
                    list.back().batch = (int)b;
                    list.back().plain = config.plainSingletons && batch.size() == 1;
                    if (!config.sharing)
                        for (int s = 0; s < task->numStates[f]; s++)
                            list.back().moved.push_back(s);
                    factorsOfBatch[b].push_back({f, (int)list.size() - 1});
                }
                BatchInFactor &bf = list.back();
                const LabelInFactor *lf = &task->byFactor[f][index];
                if (lf->moving) {
                    bf.moving.push_back(lf);
                    bf.movingPosition.push_back((int)position);
                    if (config.sharing)
                        bf.moved.insert(bf.moved.end(), lf->moved.begin(), lf->moved.end());
                } else {
                    bf.looping.push_back(lf);
                    bf.loopingPosition.push_back((int)position);
                }
            }
        }
        if (!config.sharing) {
            // Without sharing every micro-step has a full layer in every
            // factor, also where no label of the batch is relevant; the
            // frame clauses then carry the state through.
            vector<char> has(numFactors, 0);
            for (auto [f, index] : factorsOfBatch[b])
                has[f] = 1;
            for (int f = 0; f < numFactors; f++) {
                if (has[f])
                    continue;
                batchInFactor[f].emplace_back();
                BatchInFactor &bf = batchInFactor[f].back();
                bf.batch = (int)b;
                for (int s = 0; s < task->numStates[f]; s++)
                    bf.moved.push_back(s);
                factorsOfBatch[b].push_back({f, (int)batchInFactor[f].size() - 1});
            }
        }
        for (auto [f, index] : factorsOfBatch[b]) {
            vector<int> &moved = batchInFactor[f][index].moved;
            sort(moved.begin(), moved.end());
            moved.erase(unique(moved.begin(), moved.end()), moved.end());
        }
    }
    stepsOfFactor.resize(numFactors);
    for (size_t step = 0; step < schedule.size(); step++)
        for (auto [f, index] : factorsOfBatch[schedule[step]])
            stepsOfFactor[f].push_back({(int)step, index});
}

long long ScheduleEncoder::layerVariablesPerTimeStep() const {
    long long result = 0;
    for (size_t f = 0; f < stepsOfFactor.size(); f++)
        for (const StepInFactor &sf : stepsOfFactor[f])
            result += (long long)batchInFactor[f][sf.index].moved.size();
    return result;
}

bool ScheduleEncoder::useDual(int threshold, size_t literals) {
    return threshold < 0 || literals <= (size_t)threshold;
}

vector<int> ScheduleEncoder::encodeFactor(int factor, const vector<int> &layer0, int labelVariableBase,
                                          Emitter &out, vector<NewLayer> &newLayers, Statistics &stats,
                                          const string &debugTag) const {
    Scratch sc(task->numStates[factor]);
    // prev and next differ only in the states moved by the current micro-step
    vector<int> prev = layer0, next = layer0;
    vector<int> movingVars, loopingVars;
    auto labelVariable = [&](int step, int position) {
        return labelVariableBase + 1 + ranks[step][position];
    };

    for (const StepInFactor &sf : stepsOfFactor[factor]) {
        const BatchInFactor &bf = batchInFactor[factor][sf.index];
        out.beginBlock();

        // Layer k: new variables for the states of M_k, all others are shared.
        NewLayer layer{sf.step, {}};
        for (int s : bf.moved) {
            next[s] = out.newVariable();
            sc.isNew[s] = 1;
            layer.newVars.push_back({s, next[s]});
#ifndef NDEBUG
            out.nameVariable(next[s], "BMS TS:" + to_string(factor) + ";Val:" + to_string(s) + ";Step:" +
                             to_string(sf.step) + debugTag);
#endif
        }
        stats.layerVars += (long long)bf.moved.size();
        if (!bf.moved.empty())
            encodeLayerExactlyOne(next, bf.moved, sc, out, stats);

        if (bf.plain) {
            const bool isMoving = !bf.moving.empty();
            const LabelInFactor &lf = isMoving ? *bf.moving[0] : *bf.looping[0];
            const int position = isMoving ? bf.movingPosition[0] : bf.loopingPosition[0];
            encodePlainStep(lf, bf.moved, labelVariable(sf.step, position), prev, next, sc, out, stats);
        } else {
            movingVars.clear();
            loopingVars.clear();
            for (int position : bf.movingPosition)
                movingVars.push_back(labelVariable(sf.step, position));
            for (int position : bf.loopingPosition)
                loopingVars.push_back(labelVariable(sf.step, position));
            encodeBatchStep(bf, movingVars, loopingVars, prev, next, sc, out, stats,
                            ";TS:" + to_string(factor) + ";Step:" + to_string(sf.step) + debugTag);
        }

        for (int s : bf.moved) {
            sc.isNew[s] = 0;
            prev[s] = next[s];
        }
        if (!bf.moved.empty())
            newLayers.push_back(std::move(layer));
    }
    return prev;
}

/*
  Constraint 16: exactly one state in a layer with new variables. The
  at-most-one constraint between two shared states is that of an earlier
  layer, so only pairs with a new variable are generated. Layers with 256
  states or more use auxiliary variables, as in the micro-step encoder.
*/
void ScheduleEncoder::encodeLayerExactlyOne(const vector<int> &layer, const vector<int> &newStates, Scratch &sc,
                                            Emitter &out, Statistics &stats) const {
    if (out.add(layer))
        stats.atLeastOne++;

    auto binomial = [&](const vector<int> &vars) {
        for (size_t i = 0; i < vars.size(); i++)
            for (size_t j = i + 1; j < vars.size(); j++)
                if (out.add(-vars[i], -vars[j]))
                    stats.atMostOne++;
    };
    auto atMostOne = [&](const vector<int> &vars) {
        if (vars.size() <= 1)
            return;
        if (vars.size() < 256) {
            binomial(vars);
            return;
        }
        const int bits = (int)ceil(log(vars.size()) / log(2));
        const int base = out.newVariable();
        for (int b = 1; b < bits; b++)
            out.newVariable();
        stats.amoAuxVars += bits;
        for (size_t i = 0; i < vars.size(); i++)
            for (int b = 0; b < bits; b++)
                if (out.add(-vars[i], (i & (size_t(1) << b)) ? -(base + b) : (base + b)))
                    stats.atMostOne++;
    };

    if (newStates.size() == layer.size()) {
        atMostOne(layer);
        return;
    }
    vector<int> newVars, sharedVars;
    for (size_t s = 0; s < layer.size(); s++)
        (sc.isNew[s] ? newVars : sharedVars).push_back(layer[s]);
    if (layer.size() < 256) {
        binomial(newVars);
        for (int a : newVars)
            for (int b : sharedVars)
                if (out.add(-a, -b))
                    stats.atMostOne++;
    } else {
        // one variable "some shared state is true", exclusive with the new states
        const int someShared = out.newVariable();
        stats.amoAuxVars++;
#ifndef NDEBUG
        out.nameVariable(someShared, "BMS-some-shared-state");
#endif
        for (int b : sharedVars)
            if (out.add(-b, someShared))
                stats.atMostOne++;
        newVars.push_back(someShared);
        atMostOne(newVars);
    }
}

// ---------------------------------------------------------------------------
// Plain micro-step: a singleton batch (draft, Section 3 and Appendix A)
// ---------------------------------------------------------------------------

/*
  The constraints 17 to 21 of the single label of the micro-step with the dual
  constraints 26 to 31, chosen per row by the threshold tau exactly as
  MicroStepsEncoding::encodeFactor does with variable sharing. Without the
  duplicates, the clauses are those of that encoder.
*/
void ScheduleEncoder::encodePlainStep(const LabelInFactor &lf, const vector<int> &newStates, int lab,
                                      const vector<int> &prev,
                                      const vector<int> &next, Scratch &sc, Emitter &out,
                                      Statistics &stats) const {
    const int numStates = (int)prev.size();
    const int tau = config.dualThreshold;
    auto count = [&](bool added) {
        if (added)
            stats.plain++;
    };

    for (auto [s, t] : lf.transitions) {
        sc.tgtOf[s].push_back(t);
        sc.srcOf[t].push_back(s);
        if (s == t)
            sc.selfLoop[s] = 1;
    }
    for (int s : lf.sources)
        sc.isSrc[s] = 1;
    for (int t : lf.targets)
        sc.isTgt[t] = 1;

    // Row choices: dual iff the dual clause has at most tau literals. The
    // source row of s is unguarded (29) if l loops at s and guarded (28)
    // otherwise; symmetric for targets (31, 30).
    for (int s = 0; s < numStates; s++) {
        sc.dualSrc[s] = useDual(tau, (sc.selfLoop[s] ? 1 : 2) + sc.tgtOf[s].size());
        sc.dualTgt[s] = useDual(tau, (sc.selfLoop[s] ? 1 : 2) + sc.srcOf[s].size());
    }
    const bool dual26 = useDual(tau, 1 + lf.sources.size());
    const bool dual27 = useDual(tau, 1 + lf.targets.size());
    vector<int> &clause = sc.clause;

    // (17) frame axioms
    for (int s : newStates)
        count(out.add(-prev[s], lab, next[s]));

    // (26) l -> OR src, (27) l -> OR tgt
    if (dual26) {
        clause.assign({-lab});
        for (int s : lf.sources)
            clause.push_back(prev[s]);
        count(out.add(clause));
    }
    if (dual27) {
        clause.assign({-lab});
        for (int t : lf.targets)
            clause.push_back(next[t]);
        count(out.add(clause));
    }

    // (18) s -> -l for s not in src(l); it is also the guarded dual of the row of s
    for (int s = 0; s < numStates; s++)
        if (!sc.isSrc[s] && (sc.dualSrc[s] || !dual26))
            count(out.add(-prev[s], -lab));

    // (19) l -> -t for t not in tgt(l); for shared states it is (18)
    for (int t : newStates)
        if (!sc.isTgt[t] && (sc.dualTgt[t] || !dual27))
            count(out.add(-lab, -next[t]));

    // (28), (29): dual source rows; those of shared states are tautologies
    for (int s : lf.sources) {
        if (!sc.isNew[s] || !sc.dualSrc[s])
            continue;
        clause.assign({-prev[s]});
        if (!sc.selfLoop[s])
            clause.push_back(-lab);
        for (int t : sc.tgtOf[s])
            clause.push_back(next[t]);
        count(out.add(clause));
    }

    // (30), (31): dual target rows
    for (int t : lf.targets) {
        if (!sc.isNew[t] || !sc.dualTgt[t])
            continue;
        clause.assign({-next[t]});
        if (!sc.selfLoop[t])
            clause.push_back(-lab);
        for (int s : sc.srcOf[t])
            clause.push_back(prev[s]);
        count(out.add(clause));
    }

    // (20) s -> -t for s != t without transition, unless a row is dual. Pairs
    // with a shared state are at-most-one clauses of layer k-1 or k.
    for (int s : newStates) {
        if (sc.dualSrc[s])
            continue;
        for (int t : sc.tgtOf[s])
            sc.mark[t] = 1;
        for (int t : newStates)
            if (t != s && !sc.mark[t] && !sc.dualTgt[t])
                count(out.add(-prev[s], -next[t]));
        for (int t : sc.tgtOf[s])
            sc.mark[t] = 0;
    }

    // (21) s & l -> -s for sources without self-loop, unless a row is dual
    for (int s : lf.sources)
        if (sc.isNew[s] && !sc.selfLoop[s] && !sc.dualSrc[s] && !sc.dualTgt[s])
            count(out.add(-prev[s], -lab, -next[s]));

    for (auto [s, t] : lf.transitions) {
        sc.tgtOf[s].clear();
        sc.srcOf[t].clear();
        sc.selfLoop[s] = 0;
    }
    for (int s : lf.sources)
        sc.isSrc[s] = 0;
    for (int t : lf.targets)
        sc.isTgt[t] = 0;
}

// ---------------------------------------------------------------------------
// Micro-step of a batch (draft, Sections 4 and 5, Appendices B and F)
// ---------------------------------------------------------------------------

void ScheduleEncoder::encodeBatchStep(const BatchInFactor &bf, const vector<int> &movingVars,
                                      const vector<int> &loopingVars, const vector<int> &prev,
                                      const vector<int> &next, Scratch &sc, Emitter &out, Statistics &stats,
                                      const string &debugTag) const {
    const int numMoving = (int)bf.moving.size();

    // The non-self-loop transitions of the batch. All their states are in M_k.
    for (int i = 0; i < numMoving; i++) {
        for (auto [s, t] : bf.moving[i]->transitions) {
            if (s == t)
                continue;
            sc.successors[s].push_back(t);
            if (sc.entering[t].empty() || sc.entering[t].back() != i)
                sc.entering[t].push_back(i);
            if (sc.leaving[s].empty() || sc.leaving[s].back() != i)
                sc.leaving[s].push_back(i);
        }
    }
    for (int s : bf.moved) {
        vector<int> &successors = sc.successors[s];
        sort(successors.begin(), successors.end());
        successors.erase(unique(successors.begin(), successors.end()), successors.end());
    }

    // (C4): the frame clause 22 of a state s_i lists the labels of the batch
    // that leave s_i (those with a non-self-loop transition from s_i): by (C1)
    // no other label can be selected when the factor leaves s_i. A state of
    // M_k that no label leaves gets the binary clause s_i -> s_i'. Only the
    // states of M_k need a clause; the others share their variable.
    // Alternatively the self-loop variable (constraints 10 and 11) per
    // micro-step, if some state is left by many labels.
    if (!bf.moved.empty()) {
        vector<int> &clause = sc.clause;
        size_t mostLeaving = 0;
        for (int s : bf.moved)
            mostLeaving = max(mostLeaving, sc.leaving[s].size());
        if (config.frameSLThreshold >= 0 && mostLeaving > (size_t)config.frameSLThreshold) {
            const int selfLoop = out.newVariable();
            stats.selfLoopVars++;
#ifndef NDEBUG
            out.nameVariable(selfLoop, "BMS-SL" + debugTag);
#endif
            clause.assign({selfLoop});
            clause.insert(clause.end(), movingVars.begin(), movingVars.end());
            if (out.add(clause))
                stats.frameSelfLoop++;
            for (int s : bf.moved) {
                if (out.add(-selfLoop, -prev[s], next[s]))
                    stats.frameSelfLoop++;
                if (out.add(selfLoop, -prev[s], -next[s]))
                    stats.frameSelfLoop++;
            }
        } else {
            for (int s : bf.moved) {
                clause.assign({-prev[s], next[s]});
                for (int i : sc.leaving[s])
                    clause.push_back(movingVars[i]);
                if (out.add(clause))
                    stats.frame++;
            }
        }
    }

    // Projection 8: s_i -> -s_j for s_i != s_j if no label of the batch has
    // the transition. Pairs with a shared state are at-most-one clauses.
    for (int s : bf.moved) {
        for (int t : sc.successors[s])
            sc.mark[t] = 1;
        for (int t : bf.moved)
            if (t != s && !sc.mark[t] && out.add(-prev[s], -next[t]))
                stats.projPair++;
        for (int t : sc.successors[s])
            sc.mark[t] = 0;
    }

    for (int i = 0; i < numMoving; i++)
        encodeMovingLabel(bf, *bf.moving[i], movingVars[i], prev, next, sc, out, stats);
    if (config.chains)
        encodeChains(bf, movingVars, next, sc, out, stats, debugTag);
    for (size_t i = 0; i < bf.looping.size(); i++)
        encodeLoopingLabel(bf, *bf.looping[i], loopingVars[i], prev, next, sc, out, stats);

    for (int s : bf.moved) {
        sc.successors[s].clear();
        sc.entering[s].clear();
        sc.leaving[s].clear();
    }
}

/*
  (C1) for one moving label: the projections 6 and 7, and constraint 5 for the
  zero entries that no projection covers ("uncovered zeros"). An uncovered
  zero is a pair s_i, s_j such that the label has a transition from s_i and
  one into s_j but none from s_i to s_j, and s_i = s_j (own zero) or another
  label of the batch has the transition (interaction zero).

  Dual constraints (Appendix B) have the label on the left-hand side and
  state variables on the right-hand side: 26 and 27 replace the instances of
  6 and 7, and the duals of a source row (constraint 9) or of a target row
  replace the instances of constraint 5 of that row. A dual is generated iff
  it has at most tau literals and replaces an instance that would otherwise be
  generated. Under binary batching tau is at most 2.
*/
void ScheduleEncoder::encodeMovingLabel(const BatchInFactor &bf, const LabelInFactor &lf, int lab,
                                        const vector<int> &prev, const vector<int> &next, Scratch &sc,
                                        Emitter &out, Statistics &stats) const {
    const int numStates = (int)prev.size();
    int tau = config.dualThreshold;
    if (config.binary && (tau < 0 || tau > 2))
        tau = 2;
    vector<int> &clause = sc.clause;

    for (int s : lf.sources)
        sc.isSrc[s] = 1;
    for (int t : lf.targets)
        sc.isTgt[t] = 1;

    // projection 6 or dual 26
    if ((int)lf.sources.size() < numStates) {
        if (useDual(tau, 1 + lf.sources.size())) {
            clause.assign({-lab});
            for (int s : lf.sources)
                clause.push_back(prev[s]);
            if (out.add(clause))
                stats.dualSource++;
        } else {
            for (int s = 0; s < numStates; s++)
                if (!sc.isSrc[s] && out.add(-prev[s], -lab))
                    stats.projSource++;
        }
    }

    // Projection 7 or dual 27. A shared state that is not a target is not a
    // source either, so its instance is one of projection 6 or implied by 26.
    bool newNonTarget = false;
    for (int t : bf.moved)
        if (!sc.isTgt[t])
            newNonTarget = true;
    if (newNonTarget) {
        if (useDual(tau, 1 + lf.targets.size())) {
            clause.assign({-lab});
            for (int t : lf.targets)
                clause.push_back(next[t]);
            if (out.add(clause))
                stats.dualTarget++;
        } else {
            for (int t : bf.moved)
                if (!sc.isTgt[t] && out.add(-lab, -next[t]))
                    stats.projTarget++;
        }
    }

    // constraint 5 for the uncovered zeros
    if (!config.binary || config.forceTernary) {
        vector<pair<int, int>> &zeros = sc.zeros;
        zeros.clear();
        for (int s : lf.ownZeros)
            zeros.push_back({s, s});
        for (int s : lf.sources)
            for (int t : sc.successors[s])
                if (sc.isTgt[t] && !lf.hasTransition(s, t))
                    zeros.push_back({s, t});
        if (!zeros.empty()) {
            sort(zeros.begin(), zeros.end());
            // rowDual, colDual: 0 not looked at, 1 dual generated, 2 no dual
            if (tau < 0 || tau >= 3) {
                for (auto [s, t] : zeros) {
                    if (sc.rowDual[s])
                        continue;
                    auto first = lower_bound(lf.transitions.begin(), lf.transitions.end(), make_pair(s, -1));
                    auto last = first;
                    while (last != lf.transitions.end() && last->first == s)
                        ++last;
                    sc.rowDual[s] = 2;
                    if (useDual(tau, 2 + (last - first))) {
                        clause.assign({-prev[s], -lab});
                        for (auto it = first; it != last; ++it)
                            clause.push_back(next[it->second]);
                        if (out.add(clause))
                            stats.dualRow++;
                        sc.rowDual[s] = 1;
                    }
                }
                for (auto [s, t] : zeros) {
                    if (sc.rowDual[s] == 1 || sc.colDual[t])
                        continue;
                    clause.assign({-lab, -next[t]});
                    for (auto [from, to] : lf.transitions)
                        if (to == t)
                            clause.push_back(prev[from]);
                    sc.colDual[t] = 2;
                    if (useDual(tau, clause.size())) {
                        if (out.add(clause))
                            stats.dualColumn++;
                        sc.colDual[t] = 1;
                    }
                }
            }
            for (auto [s, t] : zeros)
                if (sc.rowDual[s] != 1 && sc.colDual[t] != 1 && out.add(-prev[s], -lab, -next[t]))
                    stats.ternary++;
            for (auto [s, t] : zeros) {
                sc.rowDual[s] = 0;
                sc.colDual[t] = 0;
            }
        }
    } else {
        // Binary batches have no interaction zero. Own zeros only occur in
        // labels that are not binary on their own (singleton or mixed batches).
        for (int s : lf.ownZeros)
            if (out.add(-prev[s], -lab, -next[s]))
                stats.ternary++;
    }

    for (int s : lf.sources)
        sc.isSrc[s] = 0;
    for (int t : lf.targets)
        sc.isTgt[t] = 0;
}

/*
  (C2): the chains constraints 13 to 15 with helper variables per micro-step.
  The chain c_1 ... c_n of a state s_j consists of the moving labels of the
  batch that enter s_j from another state, in batch order:
    (13) c_q & s_j -> h^q & hb^(q-1)
    (14) h^q -> h^(q+1),  hb^(q+1) -> hb^q
    (15) h^(q-1) | hb^q -> -c_q      if c_q has no self-loop at s_j
  where h^q and hb^q exist for 1 <= q < n. The helper variables are only
  forced to be true. A chain without an instance of (15) restricts nothing and
  is omitted.
*/
void ScheduleEncoder::encodeChains(const BatchInFactor &bf, const vector<int> &movingVars,
                                   const vector<int> &next, Scratch &sc, Emitter &out, Statistics &stats,
                                   const string &debugTag) const {
    (void)debugTag;
    vector<int> &h = sc.helpers, &hb = sc.backHelpers;
    for (int target : bf.moved) {
        const vector<int> &chain = sc.entering[target];
        const int n = (int)chain.size();
        if (n < 2)
            continue;
        bool restricts = false;
        for (int member : chain)
            if (!bf.moving[member]->loopsAt(target))
                restricts = true;
        if (!restricts)
            continue;

        h.assign(n + 1, 0);
        hb.assign(n + 1, 0);
        for (int q = 1; q < n; q++)
            h[q] = out.newVariable();
        for (int q = 1; q < n; q++)
            hb[q] = out.newVariable();
        stats.helperVars += 2 * (n - 1);
#ifndef NDEBUG
        for (int q = 1; q < n; q++) {
            out.nameVariable(h[q], "BMS-helper" + to_string(q) + ";Val:" + to_string(target) + debugTag);
            out.nameVariable(hb[q], "BMS-helper'" + to_string(q) + ";Val:" + to_string(target) + debugTag);
        }
#endif
        auto count = [&](bool added) {
            if (added)
                stats.chains++;
        };
        for (int q = 1; q <= n; q++) {
            const int c = movingVars[chain[q - 1]];
            if (q < n)
                count(out.add(-c, -next[target], h[q]));
            if (q > 1)
                count(out.add(-c, -next[target], hb[q - 1]));
            if (q < n - 1) {
                count(out.add(-h[q], h[q + 1]));
                count(out.add(-hb[q + 1], hb[q]));
            }
            if (!bf.moving[chain[q - 1]]->loopsAt(target)) {
                if (q > 1)
                    count(out.add(-h[q - 1], -c));
                if (q < n)
                    count(out.add(-hb[q], -c));
            }
        }
    }
}

/*
  (C3) or (C3 or) for one looping label l.

  (C3): constraints 23 and 24, or their dual forms, which list the states
  with a self-loop, if these have at most tau literals.

  (C3 or), in a factor that the batch can change: l needs its self-loop at
  s_i or at s_j. The dual form is clause 25. The primal form consists of
    - the instances of 23 and 24 that remain valid: 23 for a state s_i without
      self-loop from which no label of the batch leads to a state with a
      self-loop of l, and 24 for a state s_j without self-loop into which no
      label of the batch leads from a state with a self-loop of l;
    - the ternary clause l & s_i -> -s_j for every other pair of states
      without self-loop such that s_i = s_j or the batch has a transition from
      s_i to s_j.
  Clause 25 is used iff it has at most tau literals. Batches that are binary
  as well satisfy condition (FB): every such pair is covered by a valid
  instance of 23 or 24, and no ternary clause is generated (tau is at most 2).
  In a factor in which the batch has no moving label, the state cannot change
  and (C3 or) is (C3).
*/
void ScheduleEncoder::encodeLoopingLabel(const BatchInFactor &bf, const LabelInFactor &lf, int lab,
                                         const vector<int> &prev, const vector<int> &next, Scratch &sc,
                                         Emitter &out, Statistics &stats) const {
    const int numStates = (int)prev.size();
    int tau = config.dualThreshold;
    if (config.binary && (tau < 0 || tau > 2))
        tau = 2;
    vector<int> &clause = sc.clause;
    for (int s : lf.loops)
        sc.mark[s] = 1;

    if (config.flexible && !bf.moved.empty()) {
        clause.assign({-lab});
        for (int s : lf.loops) {
            clause.push_back(prev[s]);
            if (next[s] != prev[s])
                clause.push_back(next[s]);
        }
        if (useDual(tau, clause.size())) {
            if (out.add(clause))
                stats.loopFlexible++;
        } else {
            for (int s : bf.moved) {
                for (int t : sc.successors[s]) {
                    if (!sc.mark[s] && sc.mark[t])
                        sc.unsound23[s] = 1;
                    if (sc.mark[s] && !sc.mark[t])
                        sc.unsound24[t] = 1;
                }
            }
            for (int s = 0; s < numStates; s++)
                if (!sc.mark[s] && !sc.unsound23[s] && out.add(-prev[s], -lab))
                    stats.loopSound++;
            for (int s : bf.moved)
                if (!sc.mark[s] && !sc.unsound24[s] && out.add(-lab, -next[s]))
                    stats.loopSound++;
            if (!config.binary || config.forceTernary) {
                for (int s : bf.moved) {
                    if (sc.mark[s] || !sc.unsound23[s])
                        continue;
                    if (sc.unsound24[s] && out.add(-prev[s], -lab, -next[s]))
                        stats.loopTernary++;
                    for (int t : sc.successors[s])
                        if (!sc.mark[t] && sc.unsound24[t] && out.add(-prev[s], -lab, -next[t]))
                            stats.loopTernary++;
                }
            }
            for (int s : bf.moved) {
                sc.unsound23[s] = 0;
                sc.unsound24[s] = 0;
            }
        }
    } else {
        const bool dual = useDual(tau, 1 + lf.loops.size());
        if (dual) {
            clause.assign({-lab});
            for (int s : lf.loops)
                clause.push_back(prev[s]);
            if (out.add(clause))
                stats.loopDual++;
        } else {
            for (int s = 0; s < numStates; s++)
                if (!sc.mark[s] && out.add(-prev[s], -lab))
                    stats.loopPrimal++;
        }
        // Later layer. A shared state without a self-loop is excluded by the
        // constraints of the earlier layer.
        bool newNonLoop = false;
        for (int s : bf.moved)
            if (!sc.mark[s])
                newNonLoop = true;
        if (newNonLoop) {
            if (dual) {
                clause.assign({-lab});
                for (int s : lf.loops)
                    clause.push_back(next[s]);
                if (out.add(clause))
                    stats.loopDual++;
            } else {
                for (int s : bf.moved)
                    if (!sc.mark[s] && out.add(-lab, -next[s]))
                        stats.loopPrimal++;
            }
        }
    }

    for (int s : lf.loops)
        sc.mark[s] = 0;
}

}
