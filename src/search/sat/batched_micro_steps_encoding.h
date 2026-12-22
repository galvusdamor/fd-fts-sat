#ifndef BATCHED_MICRO_STEPS_ENCODING_H
#define BATCHED_MICRO_STEPS_ENCODING_H

#include <map>
#include <memory>
#include <string>
#include <vector>

#include "batch_step_encoder.h"
#include "batches.h"
#include "state_encoding.h"

namespace utils {
class RandomNumberGenerator;
}

namespace batched_micro_steps {

/**
 * Batched micro-steps (paper draft handoff/IJCAI_batches.pdf, Sections 4 to 6).
 *
 * The labels are partitioned into batches. Every time step is divided into
 * micro-steps, one per batch (or two with the palindrome schedule), and a
 * micro-step may execute any subset of its batch. The state of every factor
 * after every micro-step is represented by a layer of state variables, with
 * variable sharing: a micro-step creates variables only for the states moved
 * by a label of its batch.
 *
 * Hierarchy:
 *   SATEncoding -> StateEncoding -> BatchedMicroStepsEncoding
 *
 * The batches and the clauses of a micro-step are computed by the
 * planner-independent classes of batches.h and batch_step_encoder.h. This
 * class connects them to the planner: options, label variables per
 * occurrence, the link between time steps, and plan extraction.
 *
 * With batching=SINGLETON the formula is that of micro_steps_sat with
 * use_self_loop_optimisation=true, without its duplicate clauses.
 */
class BatchedMicroStepsEncoding : public sat_search::StateEncoding {
    class CapsuleSink : public ClauseSink {
        std::shared_ptr<sat_capsule> sat;
    public:
        explicit CapsuleSink(std::shared_ptr<sat_capsule> sat) : sat(std::move(sat)) {}
        int newVariable() override;
        int numVariables() const override;
        void addClause(const std::vector<int> &literals) override;
        void nameVariable(int variable, const std::string &name) override;
    };

    std::shared_ptr<const ScheduleEncoder> encoder;
    CapsuleSink sink;
    Emitter emitter;
    bool statisticsPrinted;
    int encodedTimeSteps = 0;

    std::map<int, int> labelVariableBase; // [time step]: its label variables are base + 1 + rank
    // [time step][factor] -> layers with new variables, in schedule order
    std::map<int, std::vector<std::vector<ScheduleEncoder::NewLayer>>> allTimesLayers;

    std::vector<int> readState(int time) const;

public:
    BatchedMicroStepsEncoding(std::shared_ptr<sat_capsule> capsule,
                              const std::shared_ptr<task_representation::FTSTask> &fts,
                              bool forceAtLeastOneAction,
                              std::shared_ptr<const ScheduleEncoder> encoder,
                              bool verifyClauseStore,
                              bool statisticsPrinted);
    ~BatchedMicroStepsEncoding() override = default;

    void encode(int fromTime, int toTime) override;
    void encodeGoal(int toTime, bool retractable) override;
    std::tuple<PlanState, std::vector<PlanState>, std::vector<int>, std::set<int>> extractSolution(
        int initTime, std::vector<std::pair<int, int>> time_step_order) override;
};

enum class Batching {
    SINGLETON,  // one label per batch: the micro-step encoding
    BASELINE,   // no property required; micro-steps enforce (C1) to (C4)
    CHAIN_FREE, // chain-free batches; no chains constraints
    BINARY,     // binary batches; no chains constraints, binary constraints for (C1)
    RANDOM      // random partition; micro-steps enforce (C1) to (C4)
};

class BatchedMicroStepsEncodingFactory : public sat_search::SATEncodingFactory {
    const Batching batching;
    const bool flexible;
    const NonBinaryLabels nonBinaryLabels;
    const ScheduleType scheduleType;
    const bool contiguousScan;
    const double maxBatchSize;      // 0: no limit; below 1: fraction of the number of labels
    const int randomSeed;
    const std::string partitionFile;
    const std::string partitionOutput;
    const int dualThreshold;
    const int frameSLThreshold;
    const bool variableSharing;
    const bool plainSingletons;
    const bool forceChains;
    const bool forceTernary;
    const bool verifyClauseStore;
    std::shared_ptr<utils::RandomNumberGenerator> rng;

    bool statisticsPrinted;
    std::shared_ptr<const ScheduleEncoder> encoder;

    void checkOptions() const;
    void printConfiguration() const;
    std::shared_ptr<TaskInfo> computeTaskInfo() const;
    void build();

public:
    explicit BatchedMicroStepsEncodingFactory(const options::Options &opts);

    void initialize() override;
    std::unique_ptr<sat_search::SATEncoding> createEncodingInstance(std::shared_ptr<sat_capsule> capsule) override;
    ~BatchedMicroStepsEncodingFactory() override = default;
};

}

#endif
