#ifndef SAT_BATCH_STEP_ENCODER_H
#define SAT_BATCH_STEP_ENCODER_H

#include <cstdint>
#include <memory>
#include <string>
#include <utility>
#include <vector>

#include "batches.h"

/**
 * Clause generation for schedules of batched micro-steps. Like batches.{h,cc}
 * this file does not depend on the planner.
 *
 * Constraint numbers refer to the paper draft of 21 December 2026
 * (handoff/IJCAI_batches.pdf).
 */
namespace batched_micro_steps {

/**
 * The constraints of a micro-step. They are fixed by the batching strategy,
 * not by properties a batch happens to have (draft, Appendix H).
 */
struct EncoderConfig {
    bool chains = true;          // (C2) by the chains constraints 13 to 15
    bool flexible = false;       // (C3 or) instead of (C3): clause 25, or the instances of 23 and 24 that remain valid
    bool binary = false;         // batches have no interaction zero: constraint 5 only for own zeros, duals of at most two literals
    bool forceTernary = false;   // testing: compute all ternary clauses also if binary is set
    bool sharing = true;         // variable sharing: new layer variables only for the states of M_k; otherwise a full layer per micro-step in every factor
    bool plainSingletons = true; // singleton batches are plain micro-steps (Section 3) with all duals of Appendix A
    int dualThreshold = 3;       // tau: a dual constraint is used iff it has at most tau literals; negative: infinity
    int frameSLThreshold = -1;   // self-loop variable instead of the frame clauses 22 if some state is left by more labels of the batch; negative: never
};

/// Receives the variables and clauses of a formula.
class ClauseSink {
public:
    virtual ~ClauseSink() = default;
    virtual int newVariable() = 0;
    virtual int numVariables() const = 0;
    virtual void addClause(const std::vector<int> &literals) = 0;
    /// Only called in debug builds.
    virtual void nameVariable(int /*variable*/, const std::string & /*name*/) {}
};

/// A set of clauses. Clearing it costs time linear in its size.
class ClauseSet {
    std::vector<int> arena;       // length, literals, length, literals, ...
    std::vector<uint32_t> table;  // offset + 1 into arena, 0: empty
    std::vector<uint32_t> usedSlots;
public:
    ClauseSet();
    /// Returns false if the clause is already in the set.
    bool insert(const int *literals, int size);
    void clear();
    size_t size() const {return usedSlots.size();}
};

/**
 * Passes every clause to the sink once.
 *
 * With variable sharing many clauses coincide (for example a transition
 * clause with an at-most-one clause). Two equal clauses have the same
 * variables. A clause generated for micro-step k of factor f at time step t (a
 * "block") that contains a variable created in this block, or a label variable
 * of the time step together with another variable, can only be generated
 * again in the same block: later blocks never use the label and helper
 * variables of this one, and their clauses over state variables alone contain
 * a state variable that they create (ScheduleEncoder never generates a clause
 * over older state variables only; such a clause would be an at-most-one clause
 * of an earlier layer). A store per block is therefore enough, and it stays
 * small. Clauses without such a variable are counted in oldOnly and kept in a
 * store for the whole formula.
 *
 * For testing, verify keeps a second store of all clauses of the formula and
 * counts in missed the duplicates that only this store finds. It must stay 0.
 */
class Emitter {
    ClauseSink &sink;
    const bool verify;
    ClauseSet blockStore, formulaStore, verifyStore;
    int blockFirstVariable = 1;
    int firstLabelVariable = 0, lastLabelVariable = -1;
    std::vector<int> buffer;

    bool addCanonical();

public:
    long long emitted = 0, duplicates = 0, tautologies = 0, oldOnly = 0, missed = 0;

    Emitter(ClauseSink &sink, bool verify);

    int newVariable() {return sink.newVariable();}
    void nameVariable(int variable, const std::string &name) {sink.nameVariable(variable, name);}

    /// The label variables of the time step that is encoded next.
    void beginTimeStep(int firstLabelVariable, int numLabelVariables);
    void beginBlock();

    /// Each returns true iff the clause was passed to the sink.
    bool add(const std::vector<int> &literals);
    bool add(int a);
    bool add(int a, int b);
    bool add(int a, int b, int c);
};

/// Numbers of variables and clauses by kind, for the statistics output.
struct Statistics {
    long long layerVars = 0, helperVars = 0, selfLoopVars = 0, amoAuxVars = 0;
    long long atLeastOne = 0, atMostOne = 0;
    long long frame = 0, frameSelfLoop = 0;
    long long projSource = 0, projTarget = 0, projPair = 0, ternary = 0;
    long long dualSource = 0, dualTarget = 0, dualRow = 0, dualColumn = 0;
    long long chains = 0;
    long long loopPrimal = 0, loopDual = 0, loopFlexible = 0, loopSound = 0, loopTernary = 0;
    long long plain = 0; // clauses of plain micro-steps (singleton batches) other than exactly-one
    long long links = 0;
    void print(std::ostream &out) const;
};

/// A batch in a factor for which one of its labels is relevant.
struct BatchInFactor {
    int batch = -1;
    bool plain = false;                         // singleton batch: plain micro-step (draft, Section 3)
    std::vector<const LabelInFactor *> moving;  // in batch order
    std::vector<int> movingPosition;            // their positions in the batch
    std::vector<const LabelInFactor *> looping;
    std::vector<int> loopingPosition;
    std::vector<int> moved;                     // M_k: states moved by a label of the batch, sorted
};

/**
 * The micro-steps of one time step for all factors, and their encoding.
 * Immutable after construction and shared by all formulas.
 *
 * Label variables are per occurrence: every micro-step has its own variable
 * for every label of its batch. The label variables of a time step are
 * numbered consecutively; labelRank gives the offset of an occurrence. All
 * first occurrences come first, in the order of the label ids, so that a
 * schedule in which every label occurs once numbers them like the other
 * encodings of the planner do.
 */
class ScheduleEncoder {
public:
    /// The variables created in one micro-step of a factor.
    struct NewLayer {
        int step;
        std::vector<std::pair<int, int>> newVars; // (state, variable)
    };

    ScheduleEncoder(std::shared_ptr<const TaskInfo> task, std::vector<Batch> batches, std::vector<int> schedule,
                    const EncoderConfig &config);

    const TaskInfo &getTask() const {return *task;}
    const EncoderConfig &getConfig() const {return config;}
    const std::vector<Batch> &getBatches() const {return batches;}
    const std::vector<int> &getSchedule() const {return schedule;}
    int numSteps() const {return (int)schedule.size();}
    const Batch &batchOfStep(int step) const {return batches[schedule[step]];}
    int numLabelVariables() const {return totalLabelVariables;}
    int labelRank(int step, int positionInBatch) const {return ranks[step][positionInBatch];}
    /// (label, step) of the occurrence with the given rank.
    std::pair<int, int> occurrenceOfRank(int rank) const {return occurrences[rank];}
    /// Number of state variables created per time step.
    long long layerVariablesPerTimeStep() const;

    /**
     * Encodes all micro-steps of a factor for one time step. layer0 holds the
     * state variables of the factor at the time step, the label variables of
     * the time step are labelVariableBase + 1 + rank. Returns the variables of
     * the last layer and appends the created layers to newLayers.
     */
    std::vector<int> encodeFactor(int factor, const std::vector<int> &layer0, int labelVariableBase,
                                  Emitter &out, std::vector<NewLayer> &newLayers, Statistics &stats,
                                  const std::string &debugTag) const;

private:
    struct StepInFactor {
        int step;
        int index; // into batchInFactor[factor]
    };
    struct Scratch;

    std::shared_ptr<const TaskInfo> task;
    std::vector<Batch> batches;
    std::vector<int> schedule;
    EncoderConfig config;

    std::vector<std::vector<int>> ranks;            // [step][position in batch]
    std::vector<std::pair<int, int>> occurrences;   // [rank] -> (label, step)
    int totalLabelVariables = 0;
    std::vector<std::vector<BatchInFactor>> batchInFactor; // [factor], in batch order
    std::vector<std::vector<StepInFactor>> stepsOfFactor;  // [factor], in schedule order

    static bool useDual(int threshold, size_t literals);

    void encodeLayerExactlyOne(const std::vector<int> &layer, const std::vector<int> &newStates,
                               Scratch &sc, Emitter &out, Statistics &stats) const;
    void encodePlainStep(const LabelInFactor &lf, const std::vector<int> &newStates, int labelVariable,
                         const std::vector<int> &prev,
                         const std::vector<int> &next, Scratch &sc, Emitter &out, Statistics &stats) const;
    void encodeBatchStep(const BatchInFactor &bf, const std::vector<int> &movingVars,
                         const std::vector<int> &loopingVars, const std::vector<int> &prev,
                         const std::vector<int> &next, Scratch &sc, Emitter &out, Statistics &stats,
                         const std::string &debugTag) const;
    void encodeMovingLabel(const BatchInFactor &bf, const LabelInFactor &lf, int labelVariable,
                           const std::vector<int> &prev, const std::vector<int> &next, Scratch &sc,
                           Emitter &out, Statistics &stats) const;
    void encodeChains(const BatchInFactor &bf, const std::vector<int> &movingVars, const std::vector<int> &next,
                      Scratch &sc, Emitter &out, Statistics &stats, const std::string &debugTag) const;
    void encodeLoopingLabel(const BatchInFactor &bf, const LabelInFactor &lf, int labelVariable,
                            const std::vector<int> &prev, const std::vector<int> &next, Scratch &sc,
                            Emitter &out, Statistics &stats) const;
};

}

#endif
