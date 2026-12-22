#ifndef SAT_BATCHES_H
#define SAT_BATCHES_H

#include <cstdint>
#include <iosfwd>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

/**
 * Batches and schedules for the batched micro-step encoding.
 *
 * This file and batch_step_encoder.{h,cc} do not depend on the planner: they
 * only use the description of the task below. The planner fills it from its
 * FTS task (batched_micro_steps_encoding.cc); a test program can fill it
 * from any other description of a task.
 *
 * Terms follow the paper draft: a label is *moving* in a factor if it has a
 * non-self-loop transition there, *looping* if it is relevant for the factor
 * but has only self-loops, and irrelevant if it has a self-loop in every state
 * and nothing else. Roles are per factor.
 */
namespace batched_micro_steps {

/// A label in a factor for which it is relevant.
struct LabelInFactor {
    int label = -1;
    int factor = -1;
    bool moving = false;
    std::vector<std::pair<int, int>> transitions; // (source, target); sorted, unique, with self-loops
    std::vector<int> sources;  // src(l): states with an outgoing transition, sorted
    std::vector<int> targets;  // tgt(l): states with an incoming transition, sorted
    std::vector<int> loops;    // states with a self-loop, sorted
    std::vector<int> moved;    // M_l: sources and targets of non-self-loop transitions, sorted
    std::vector<int> ownZeros; // states that l leaves and enters without a self-loop there, sorted

    bool isSource(int state) const;
    bool isTarget(int state) const;
    bool loopsAt(int state) const;
    bool hasTransition(int source, int target) const;
};

/// Time-independent description of the task.
struct TaskInfo {
    int numLabels = 0;
    std::vector<int> numStates;                             // [factor]
    std::vector<std::vector<LabelInFactor>> byFactor;       // [factor] -> its relevant labels
    std::vector<std::vector<std::pair<int, int>>> byLabel;  // [label] -> (factor, index in byFactor[factor])
    std::vector<int> labelOrder;                            // position -> label
    std::vector<int> labelPosition;                         // label -> position

    void init(int numLabels, const std::vector<int> &numStates, const std::vector<int> &labelOrder);
    /// Adds the transitions of a label in a factor. Irrelevant labels are dropped.
    void addLabelInFactor(int factor, int label, std::vector<std::pair<int, int>> transitions);
    /// Must be called after the last addLabelInFactor.
    void finalize();
    int maxNumStates() const;
};

/// Treatment of labels that are not binary on their own (they have an own zero).
enum class NonBinaryLabels {
    SINGLETON, // they never join a batch with another label
    MIXED,     // they join batches without interaction zero
    MIXED_ONE  // as MIXED, with at most one such label per batch
};

/// The properties a batching strategy requires of every batch.
struct Requirements {
    bool chainFree = false;
    bool flexible = false;
    bool binary = false; // includes chainFree; with flexible it includes condition (FB)
    NonBinaryLabels nonBinary = NonBinaryLabels::SINGLETON;
};

using Batch = std::vector<int>;

/**
 * A batch under construction. tryAdd(l) adds l iff the batch with l still has
 * the required properties. Only the interaction of l with the batch is
 * examined; all properties are hereditary, so a batch built by successful
 * calls of tryAdd has them, and a batch has them iff tryAdd succeeds for its
 * labels one after the other.
 *
 * All property checks are in this class, one function per property.
 */
class BatchBuilder {
public:
    BatchBuilder(const TaskInfo &task, const Requirements &requirements);

    void reset();
    bool tryAdd(int label);
    const Batch &labels() const {return batch;}
    /// The property that rejected the label in the last failed tryAdd.
    const char *rejection() const {return rejectedBy;}

private:
    struct FactorState {
        std::vector<const LabelInFactor *> moving, looping;
        std::vector<std::pair<int, int>> edges; // distinct non-self-loop transitions of the batch
        bool inFB = false;                      // batch has a moving and a looping label here
    };

    const TaskInfo &task;
    Requirements req;
    Batch batch;
    int labelsWithOwnZero = 0;
    const char *rejectedBy = "";

    std::vector<FactorState> factors;
    std::vector<int> touchedFactors;
    // (factor, source, target) -> labels of the batch with this non-self-loop transition
    std::unordered_map<uint64_t, std::vector<const LabelInFactor *>> owners;
    // (factor, source) -> targets of the non-self-loop transitions of the batch
    std::unordered_map<uint64_t, std::vector<int>> successors;
    // (factor, source) -> moving labels of the batch with a transition from source
    std::unordered_map<uint64_t, std::vector<const LabelInFactor *>> bySource;

    // dependency graph of the batch: union-find over labels and factors
    std::vector<int> parent, treeSize;
    std::vector<std::pair<int, int>> unions; // (child root, parent root), for undoing
    // scratch
    std::vector<int> stampLoop, stamp23, stamp24;
    int epoch = 0;
    std::vector<std::pair<int, int>> edgeBuffer;

    bool chainFreeWith(const LabelInFactor &lf) const;
    bool noInteractionZeroWith(const LabelInFactor &lf) const;
    bool fbWith(const LabelInFactor &lf);
    bool fbHolds(const std::vector<std::pair<int, int>> &edges, const LabelInFactor &looping);
    bool forestWith(int label);

    int find(int node) const;
    bool link(int a, int b);
    void undoUnions(size_t downTo);
    void commit(int label, bool hasOwnZero);
};

/// True iff the batch has the required properties. Single labels always have them.
bool hasProperties(const TaskInfo &task, const Requirements &requirements, const Batch &batch,
                   std::string *why = nullptr);

struct GreedyOptions {
    bool contiguous = false; // close a batch at the first label that does not fit (keeps the label order)
    int maxBatchSize = 0;    // 0: no limit
};

/// Greedy construction of the paper draft (Section 5.4).
std::vector<Batch> greedyBatches(const TaskInfo &task, const Requirements &requirements,
                                 const GreedyOptions &options);

/// One batch per label, in label order.
std::vector<Batch> singletonBatches(const TaskInfo &task);

/**
 * Cuts the given sequence of all labels into consecutive batches of batchSize
 * labels; the last one may be smaller.
 */
std::vector<Batch> chunkBatches(const TaskInfo &task, const std::vector<int> &labels, int batchSize);

/**
 * Reads a partition: one batch per line, labels separated by blanks, '#'
 * starts a comment. Returns false and sets error unless every label occurs
 * exactly once.
 */
bool readBatches(std::istream &in, const TaskInfo &task, std::vector<Batch> &batches, std::string &error);

enum class ScheduleType {
    ONCE,      // B_1 ... B_K
    PALINDROME // B_1 ... B_K B_K ... B_1
};

/// The sequence of micro-steps of a time step: for each one the index of its batch.
std::vector<int> makeSchedule(int numBatches, ScheduleType type);

}

#endif
