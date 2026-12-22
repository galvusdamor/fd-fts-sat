#include "batched_micro_steps_encoding.h"

#include <algorithm>
#include <cassert>
#include <cmath>
#include <fstream>
#include <functional>
#include <limits>
#include <map>
#include <queue>
#include <set>

#include "../task_representation/label_equivalence_relation.h"
#include "../utils/logging.h"
#include "../utils/rng.h"
#include "../utils/rng_options.h"
#include "../utils/system.h"
#include "../utils/timer.h"
#include "ipasir.h"
#include "sat_encoder.h"

#include "../options/plugin.h"

using namespace std;
using namespace task_representation;

namespace batched_micro_steps {

static const char *const PREFIX = "Batched micro-steps: ";

static const vector<string> BATCHING_NAMES = {"SINGLETON", "BASELINE", "CHAIN_FREE", "BINARY", "RANDOM"};
static const vector<string> NON_BINARY_NAMES = {"SINGLETON", "MIXED", "MIXED_ONE"};
static const vector<string> SCHEDULE_NAMES = {"ONCE", "PALINDROME"};
static const vector<string> SCAN_NAMES = {"ALL", "CONTIGUOUS"};

// ---------------------------------------------------------------------------
// Factory / plugin
// ---------------------------------------------------------------------------

/// File name options use "none" for "no file": the option parser has no empty strings.
static string fileOption(const string &value) {
    return value == "none" ? "" : value;
}

BatchedMicroStepsEncodingFactory::BatchedMicroStepsEncodingFactory(const options::Options &opts)
    : SATEncodingFactory(opts.get<bool>("force_at_least_one_action")),
      batching(Batching(opts.get_enum("batching"))),
      flexible(opts.get<bool>("flexible")),
      nonBinaryLabels(NonBinaryLabels(opts.get_enum("non_binary_labels"))),
      scheduleType(ScheduleType(opts.get_enum("schedule"))),
      contiguousScan(opts.get_enum("greedy_scan") == 1),
      maxBatchSize(opts.get<double>("max_batch_size")),
      randomSeed(opts.get<int>("random_seed")),
      partitionFile(fileOption(opts.get<string>("partition_file"))),
      partitionOutput(fileOption(opts.get<string>("partition_output"))),
      dualThreshold(opts.get<int>("dual_threshold")),
      frameSLThreshold(opts.get<int>("frame_sl_threshold")),
      variableSharing(opts.get<bool>("variable_sharing")),
      plainSingletons(opts.get<bool>("plain_singletons")),
      forceChains(opts.get<bool>("force_chains")),
      forceTernary(opts.get<bool>("force_ternary")),
      verifyClauseStore(opts.get<bool>("verify_clause_store")),
      rng(utils::parse_rng_from_options(opts)),
      statisticsPrinted(false) {
    checkOptions();
}

static shared_ptr<sat_search::SATEncodingFactory> _parse_batched_micro_steps_sat_factory(options::OptionParser &parser) {
    parser.add_enum_option(
        "batching",
        BATCHING_NAMES,
        "batching strategy: how the labels are partitioned into batches, and with it which "
        "conditions a micro-step enforces on the labels selected from its batch",
        "SINGLETON",
        {"one label per batch, in label order: the micro-step encoding",
         "no property is required of a batch; micro-steps enforce (C1) to (C4), with the chains "
         "constraints. Without flexible and max_batch_size this is a single batch with all labels",
         "chain-free batches; micro-steps enforce (C1), (C3), (C4), without chains constraints",
         "binary batches (which are chain-free); as CHAIN_FREE, and (C1) needs no ternary clause",
         "random partition of the labels (random_seed, max_batch_size); "
         "micro-steps enforce (C1) to (C4), with the chains constraints"});

    parser.add_option<bool>(
        "flexible",
        "require flexible batches in addition (with BINARY also condition (FB)) and weaken (C3): "
        "a looping label needs its self-loop in the state of one of the two layers only. The "
        "selected labels of a micro-step are ordered when the plan is extracted. Not available "
        "with SINGLETON and RANDOM",
        "false");

    parser.add_enum_option(
        "non_binary_labels",
        NON_BINARY_NAMES,
        "with batching=BINARY: treatment of labels that are not binary on their own",
        "SINGLETON",
        {"each of them forms a singleton batch, encoded as a plain micro-step",
         "they join batches without interaction zero; one ternary clause per own zero",
         "as MIXED, with at most one such label per batch"});

    parser.add_enum_option(
        "schedule",
        SCHEDULE_NAMES,
        "sequence of the micro-steps of a time step",
        "ONCE",
        {"every batch once: B_1 ... B_K",
         "the palindrome B_1 ... B_K B_K ... B_1"});

    parser.add_enum_option(
        "greedy_scan",
        SCAN_NAMES,
        "which labels the greedy construction tries for a batch",
        "ALL",
        {"all remaining labels: a label joins the first batch it fits in",
         "a batch ends at the first label that does not fit, so the batches follow the label order"});

    parser.add_option<double>(
        "max_batch_size",
        "maximum number of labels in a batch. 0: no limit. A value strictly between 0 and 1 is a "
        "fraction of the number of labels of the task (rounded up, for example 0.05 for batches "
        "of at most 5% of the labels). A value of 1 or more is a number of labels and must be an "
        "integer. With batching=RANDOM it is required and all batches have this size, except "
        "that the last one may be smaller",
        "0",
        options::Bounds("0", "infinity"));

    utils::add_rng_options(parser);

    parser.add_option<int>(
        "dual_threshold",
        "arity threshold tau: a dual constraint is generated iff it has at most tau literals, and "
        "the primal instances it replaces otherwise. 0 yields a fully primal encoding, a negative "
        "value a fully dual one (tau = infinity). With batching=BINARY, batches of two or more "
        "labels use at most tau = 2, since larger dual constraints are not binary",
        "3");

    parser.add_option<int>(
        "frame_sl_threshold",
        "the frame clause of a state lists the labels of the batch that leave this state. The "
        "frame axioms of a micro-step in a factor use a self-loop variable instead iff some state "
        "is left by more than this many labels of the batch. -1: never",
        "-1",
        options::Bounds("-1", "infinity"));

    parser.add_option<bool>(
        "variable_sharing",
        "share the variable of a state between two consecutive layers unless a label of the "
        "micro-step moves the state (use_self_loop_optimisation of micro_steps_sat). If false, "
        "every micro-step has a full layer of state variables in every factor",
        "true");

    parser.add_option<bool>(
        "plain_singletons",
        "encode singleton batches as plain micro-steps, exactly as micro_steps_sat does, with all "
        "dual constraints of the micro-step encoding. If false, they are encoded like larger batches",
        "true");

    parser.add_option<bool>(
        "force_chains",
        "for testing: generate the chains constraints although the batching strategy "
        "(CHAIN_FREE or BINARY) does not need them",
        "false");

    parser.add_option<bool>(
        "force_ternary",
        "for testing, with batching=BINARY: compute the ternary (C1) clauses as for arbitrary batches "
        "instead of relying on the batches being binary",
        "false");

    parser.add_option<string>(
        "partition_file",
        "for testing: read the batches from this file instead of constructing them (one batch per "
        "line, label ids separated by blanks, '#' starts a comment). batching and flexible then "
        "only fix the conditions; every batch must have the properties they require. The planner "
        "turns its arguments into lower case, so the path must not contain capital letters",
        "none");

    parser.add_option<string>(
        "partition_output",
        "for testing: write the batches to this file, in the format of partition_file (lower-case "
        "path, see there)",
        "none");

    parser.add_option<bool>(
        "verify_clause_store",
        "for testing: keep all clauses of a formula and report duplicates that the clause store "
        "per micro-step does not find",
        "false");

    parser.add_option<bool>(
        "force_at_least_one_action",
        "force that every time step contains at least one action",
        "false");

    options::Options opts = parser.parse();
    if (parser.dry_run())
        return nullptr;
    else
        return make_shared<BatchedMicroStepsEncodingFactory>(opts);
}

static options::PluginShared<sat_search::SATEncodingFactory> _plugin_batched_micro_steps_sat_factory(
    "batched_micro_steps_sat", _parse_batched_micro_steps_sat_factory);

[[noreturn]] static void inputError(const string &message) {
    cerr << "batched_micro_steps_sat: " << message << endl;
    utils::exit_with(utils::ExitCode::INPUT_ERROR);
}

/// A batch size option: a number of labels, or below 1 a fraction of all labels (rounded up).
static int resolveBatchSize(double value, int numLabels) {
    if (value <= 0)
        return 0;
    if (value < 1)
        return max(1, (int)ceil(value * numLabels - 1e-9));
    return (int)min(value, (double)max(1, numLabels));
}

void BatchedMicroStepsEncodingFactory::checkOptions() const {
    const bool greedy = partitionFile.empty() && batching != Batching::SINGLETON && batching != Batching::RANDOM;
    if (flexible && (batching == Batching::SINGLETON || batching == Batching::RANDOM))
        inputError("flexible=true needs batching BASELINE, CHAIN_FREE or BINARY: singleton batches gain "
                   "nothing from it, and random batches are not flexible in general");
    if (nonBinaryLabels != NonBinaryLabels::SINGLETON && batching != Batching::BINARY)
        inputError("non_binary_labels only applies to batching=BINARY");
    if (batching == Batching::RANDOM) {
        if (maxBatchSize <= 0)
            inputError("batching=RANDOM needs max_batch_size: a number of labels per batch, or a "
                       "fraction of the labels strictly between 0 and 1");
        if (!partitionFile.empty())
            inputError("partition_file cannot be combined with batching=RANDOM");
    } else {
        if (randomSeed != -1)
            inputError("random_seed only applies to batching=RANDOM");
    }
    if (!partitionFile.empty() && batching == Batching::SINGLETON)
        inputError("partition_file needs batching BASELINE, CHAIN_FREE or BINARY, which fix the conditions "
                   "of the micro-steps");
    if (maxBatchSize >= 1 && maxBatchSize != floor(maxBatchSize))
        inputError("max_batch_size must be 0, a fraction strictly between 0 and 1, or an integer");
    if (!greedy && batching != Batching::RANDOM && maxBatchSize > 0)
        inputError("max_batch_size only applies to batching=RANDOM and to the greedy construction (BASELINE, CHAIN_FREE "
                   "or BINARY without partition_file)");
    if (!greedy && contiguousScan)
        inputError("greedy_scan only applies to the greedy construction (batching BASELINE, CHAIN_FREE "
                   "or BINARY without partition_file)");
    if (forceChains && batching != Batching::CHAIN_FREE && batching != Batching::BINARY)
        inputError("force_chains only applies to batching CHAIN_FREE and BINARY; the other strategies "
                   "generate the chains constraints anyway");
    if (forceTernary && batching != Batching::BINARY)
        inputError("force_ternary only applies to batching=BINARY");
}

void BatchedMicroStepsEncodingFactory::printConfiguration() const {
    cout << PREFIX << "configuration:"
         << " batching=" << BATCHING_NAMES[int(batching)]
         << " flexible=" << (flexible ? "true" : "false")
         << " non_binary_labels=" << NON_BINARY_NAMES[int(nonBinaryLabels)]
         << " schedule=" << SCHEDULE_NAMES[int(scheduleType)]
         << " greedy_scan=" << SCAN_NAMES[contiguousScan ? 1 : 0]
         << " max_batch_size=" << maxBatchSize
         << " random_seed=" << randomSeed
         << " dual_threshold=" << dualThreshold
         << " frame_sl_threshold=" << frameSLThreshold
         << " variable_sharing=" << (variableSharing ? "true" : "false")
         << " plain_singletons=" << (plainSingletons ? "true" : "false")
         << " force_chains=" << (forceChains ? "true" : "false")
         << " force_ternary=" << (forceTernary ? "true" : "false")
         << " partition_file=" << (partitionFile.empty() ? "none" : partitionFile)
         << " partition_output=" << (partitionOutput.empty() ? "none" : partitionOutput)
         << " verify_clause_store=" << (verifyClauseStore ? "true" : "false")
         << " force_at_least_one_action=" << (forceAtLeastOneAction ? "true" : "false")
         << endl;
}

shared_ptr<TaskInfo> BatchedMicroStepsEncodingFactory::computeTaskInfo() const {
    auto info = make_shared<TaskInfo>();
    const int numLabels = fts->get_num_labels();
    vector<int> numStates(fts->get_size());
    for (int ts = 0; ts < fts->get_size(); ts++)
        numStates[ts] = fts->get_ts(ts).get_size();
    // Same (reversed) default label order as the micro-step, TAV and TAC encodings.
    vector<int> labelOrder(numLabels);
    for (int pos = 0; pos < numLabels; pos++)
        labelOrder[pos] = numLabels - 1 - pos;
    try {
        info->init(numLabels, numStates, labelOrder);
    } catch (const exception &e) {
        inputError(e.what());
    }

    vector<pair<int, int>> transitions;
    for (int ts = 0; ts < fts->get_size(); ts++) {
        const TransitionSystem &tss = fts->get_ts(ts);
        // labels of a group have the same transitions in this factor
        for (const GroupAndTransitions &gat : tss) {
            bool irrelevant = (int)gat.transitions.size() == tss.get_size();
            for (const Transition &t : gat.transitions)
                if (t.src != t.target)
                    irrelevant = false;
            if (irrelevant)
                continue;
            transitions.clear();
            for (const Transition &t : gat.transitions)
                transitions.push_back({t.src, t.target});
            for (int label : gat.label_group)
                info->addLabelInFactor(ts, label, transitions);
        }
    }
    info->finalize();
    return info;
}

void BatchedMicroStepsEncodingFactory::build() {
    utils::Timer timer;
    printConfiguration();
    shared_ptr<TaskInfo> info = computeTaskInfo();

    // The strategy fixes the required properties and the conditions of a micro-step.
    Requirements requirements;
    requirements.chainFree = batching == Batching::CHAIN_FREE || batching == Batching::BINARY;
    requirements.binary = batching == Batching::BINARY;
    requirements.flexible = flexible;
    requirements.nonBinary = nonBinaryLabels;

    EncoderConfig config;
    config.chains = !requirements.chainFree || forceChains;
    config.flexible = flexible;
    config.binary = requirements.binary;
    config.forceTernary = forceTernary;
    config.sharing = variableSharing;
    config.plainSingletons = plainSingletons;
    config.dualThreshold = dualThreshold;
    config.frameSLThreshold = frameSLThreshold;

    cout << PREFIX << "conditions of a micro-step: (C1)"
         << (config.chains ? ", (C2) by chains constraints" : "")
         << (config.flexible ? ", (C3) weakened to either layer" : ", (C3)")
         << ", (C4); required of a batch:"
         << (requirements.binary ? " binary" : (requirements.chainFree ? " chain-free" : ""))
         << (requirements.flexible ? " flexible" : "")
         << (requirements.binary && requirements.flexible ? " (FB)" : "")
         << (!requirements.chainFree && !requirements.flexible ? " nothing" : "") << endl;

    if (requirements.binary && (dualThreshold < 0 || dualThreshold > 2))
        cout << PREFIX << "dual threshold 2 in batches of two or more labels, since batching=BINARY allows "
             << "binary constraints only" << (plainSingletons ? "; singleton batches use dual_threshold" : "")
             << endl;

    vector<Batch> batches;
    if (!partitionFile.empty()) {
        ifstream in(partitionFile);
        if (!in)
            inputError("cannot read partition_file " + partitionFile);
        string error;
        if (!readBatches(in, *info, batches, error))
            inputError("partition_file " + partitionFile + ": " + error);
        BatchBuilder builder(*info, requirements);
        for (size_t b = 0; b < batches.size(); b++) {
            if (batches[b].size() <= 1)
                continue; // single labels have all properties
            builder.reset();
            for (int label : batches[b])
                if (!builder.tryAdd(label))
                    inputError("partition_file " + partitionFile + ": batch " + to_string(b + 1) +
                               " does not have the properties that the batching strategy requires; label " +
                               to_string(label) + " breaks: " + builder.rejection());
        }
    } else if (batching == Batching::SINGLETON) {
        batches = singletonBatches(*info);
    } else if (batching == Batching::RANDOM) {
        vector<int> labels = info->labelOrder;
        rng->shuffle(labels);
        const int size = resolveBatchSize(maxBatchSize, info->numLabels);
        cout << PREFIX << "random batches of " << size << " labels (max_batch_size=" << maxBatchSize
                 << ", " << info->numLabels << " labels)" << endl;
        batches = chunkBatches(*info, labels, size);
    } else {
        GreedyOptions greedy;
        greedy.contiguous = contiguousScan;
        greedy.maxBatchSize = resolveBatchSize(maxBatchSize, info->numLabels);
        if (maxBatchSize > 0)
            cout << PREFIX << "batches of at most " << greedy.maxBatchSize << " labels (max_batch_size="
                 << maxBatchSize << ", " << info->numLabels << " labels)" << endl;
        batches = greedyBatches(*info, requirements, greedy);
    }

    if (!partitionOutput.empty()) {
        ofstream out(partitionOutput);
        out << "# " << batches.size() << " batches, " << info->numLabels << " labels" << endl;
        for (const Batch &batch : batches) {
            for (size_t i = 0; i < batch.size(); i++)
                out << (i ? " " : "") << batch[i];
            out << endl;
        }
        if (!out)
            inputError("cannot write partition_output " + partitionOutput);
    }

    // Number and sizes of the batches.
    map<size_t, int> histogram;
    size_t largest = 0;
    for (const Batch &batch : batches) {
        histogram[batch.size()]++;
        largest = max(largest, batch.size());
    }
    size_t median = 0;
    int seen = 0;
    for (auto [size, number] : histogram) {
        seen += number;
        if (2 * seen >= (int)batches.size()) {
            median = size;
            break;
        }
    }
    cout << PREFIX << batches.size() << " batches for " << info->numLabels << " labels; batch sizes: mean "
         << (batches.empty() ? 0.0 : double(info->numLabels) / batches.size())
         << ", median " << median << ", max " << largest
         << ", singleton batches " << (histogram.count(1) ? histogram[1] : 0) << endl;
    cout << PREFIX << "batch size histogram (size:number):";
    for (auto [size, number] : histogram)
        cout << " " << size << ":" << number;
    cout << endl;

    vector<int> schedule = makeSchedule((int)batches.size(), scheduleType);
    auto scheduleEncoder = make_shared<ScheduleEncoder>(info, std::move(batches), std::move(schedule), config);

    long long singletonVars = 0, fullVars = 0;
    for (size_t f = 0; f < info->byFactor.size(); f++) {
        for (const LabelInFactor &lf : info->byFactor[f])
            singletonVars += (long long)lf.moved.size();
        fullVars += (long long)info->numLabels * info->numStates[f];
    }
    const int repetitions = scheduleType == ScheduleType::PALINDROME ? 2 : 1;
    cout << PREFIX << "micro-steps per time step " << scheduleEncoder->numSteps()
         << ", label variables per time step " << scheduleEncoder->numLabelVariables() << endl;
    cout << PREFIX << "layer variables per time step " << scheduleEncoder->layerVariablesPerTimeStep()
         << " (singleton batches with the same schedule: " << repetitions * singletonVars
         << ", without sharing: " << repetitions * fullVars << ")" << endl;
    cout << PREFIX << "batching time: " << timer << endl;
    encoder = scheduleEncoder;
}

void BatchedMicroStepsEncodingFactory::initialize() {
    utils::Timer sat_init_timer;
    cout << "Initialising" << fts << endl;
    cout << "My FTS task has " << fts->get_size() << " systems and " << fts->get_num_labels() << " labels." << endl;
    build();
    cout << "SAT init time: " << sat_init_timer << endl;
}

unique_ptr<sat_search::SATEncoding> BatchedMicroStepsEncodingFactory::createEncodingInstance(
    std::shared_ptr<sat_capsule> capsule) {
    if (!encoder)
        build();
    bool oldStatisticsPrinted = statisticsPrinted;
    statisticsPrinted = true;
    return make_unique<BatchedMicroStepsEncoding>(capsule, fts, forceAtLeastOneAction, encoder,
                                                  verifyClauseStore, oldStatisticsPrinted);
}

// ---------------------------------------------------------------------------
// Encoding
// ---------------------------------------------------------------------------

int BatchedMicroStepsEncoding::CapsuleSink::newVariable() {
    return sat->new_variable();
}

int BatchedMicroStepsEncoding::CapsuleSink::numVariables() const {
    return sat->number_of_variables;
}

void BatchedMicroStepsEncoding::CapsuleSink::addClause(const vector<int> &literals) {
    sat->atLeastOne(literals);
}

void BatchedMicroStepsEncoding::CapsuleSink::nameVariable(int variable, const string &name) {
    DEBUG(sat->registerVariable(variable, name));
    (void)variable;
    (void)name;
}

BatchedMicroStepsEncoding::BatchedMicroStepsEncoding(
    shared_ptr<sat_capsule> capsule,
    const shared_ptr<FTSTask> &fts,
    bool forceAtLeastOneAction,
    shared_ptr<const ScheduleEncoder> encoder,
    bool verifyClauseStore,
    bool statisticsPrinted)
    : StateEncoding(capsule, fts, forceAtLeastOneAction),
      encoder(std::move(encoder)),
      sink(capsule),
      emitter(sink, verifyClauseStore),
      statisticsPrinted(statisticsPrinted) {
}

void BatchedMicroStepsEncoding::encode(int fromTime, int toTime) {
    // layer 0: state variables of fromTime (generate if necessary)
    auto preStateVarFind = allTimesStateVars.find(fromTime);
    const vector<vector<int>> &previousStateVars = (preStateVarFind == allTimesStateVars.end()) ?
        (allTimesStateVars[fromTime] = generateStateVars()) :
        preStateVarFind->second;

    // label variables, one per occurrence of a label in the schedule
    assert(!labelVariableBase.count(fromTime));
    const int base = sat->number_of_variables;
    const int numLabelVariables = encoder->numLabelVariables();
    vector<int> labelVars(numLabelVariables);
    for (int rank = 0; rank < numLabelVariables; rank++) {
        labelVars[rank] = sat->new_variable();
        assert(labelVars[rank] == base + 1 + rank);
        DEBUG(sat->registerVariable(labelVars[rank], "Label:" + to_string(encoder->occurrenceOfRank(rank).first) +
                                    ";Step:" + to_string(encoder->occurrenceOfRank(rank).second) +
                                    "@" + to_string(fromTime)));
    }
    labelVariableBase[fromTime] = base;
    if (forceAtLeastOneAction)
        sat->atLeastOne(labelVars);

    emitter.beginTimeStep(base + 1, numLabelVariables);
    Statistics stats;
    vector<vector<ScheduleEncoder::NewLayer>> &layers = allTimesLayers[fromTime];
    layers.resize(fts->get_size());
    vector<vector<int>> lastLayers(fts->get_size());
    const string debugTag = "@" + to_string(fromTime);
    for (int ts = 0; ts < fts->get_size(); ts++)
        lastLayers[ts] = encoder->encodeFactor(ts, previousStateVars[ts], base, emitter, layers[ts], stats, debugTag);

    auto nextStateVarFind = allTimesStateVars.find(toTime);
    if (nextStateVarFind == allTimesStateVars.end()) {
        // the last layer of each factor is the state of time step toTime
        allTimesStateVars[toTime] = std::move(lastLayers);
    } else {
        // The state variables of toTime already exist. Link them to the last layer.
        const vector<vector<int>> &nextStateVars = nextStateVarFind->second;
        for (int ts = 0; ts < fts->get_size(); ts++) {
            for (size_t s = 0; s < nextStateVars[ts].size(); s++) {
                if (lastLayers[ts][s] == nextStateVars[ts][s])
                    continue;
                sat->implies(lastLayers[ts][s], nextStateVars[ts][s]);
                sat->implies(nextStateVars[ts][s], lastLayers[ts][s]);
                stats.links += 2;
            }
        }
    }
    encodedTimeSteps++;

    if (!statisticsPrinted) {
        statisticsPrinted = true;
        stats.print(cout);
    }
}

void BatchedMicroStepsEncoding::encodeGoal(int toTime, bool retractable) {
    if (retractable) {
        StateEncoding::encodeGoal(toTime, retractable);
    } else {
        // As StateEncoding::encodeGoal, except that a factor in which every
        // state is a goal state gets no clause: it would repeat the
        // at-least-one clause of the last layer of the factor.
        auto found = allTimesStateVars.find(toTime);
        const vector<vector<int>> &goalStateVars =
            found == allTimesStateVars.end() ? (allTimesStateVars[toTime] = generateStateVars()) : found->second;
        for (int ts = 0; ts < fts->get_size(); ts++) {
            const vector<int> goals = fts->get_ts(ts).get_goal_states();
            if ((int)goals.size() == fts->get_ts(ts).get_size())
                continue;
            vector<int> goalVars;
            for (int goal : goals)
                goalVars.push_back(goalStateVars[ts][goal]);
            sat->atLeastOne(goalVars);
        }
    }
    // The search engines encode the goal last: report on the formula.
    cout << PREFIX << "formula with " << encodedTimeSteps << " time steps: " << emitter.emitted
         << " clauses from micro-steps, " << emitter.duplicates << " duplicate clauses dropped, "
         << emitter.tautologies << " tautologies dropped" << endl;
    if (emitter.oldOnly > 0)
        cout << PREFIX << "WARNING: " << emitter.oldOnly << " clauses contain neither a label variable nor a "
             << "variable of their own micro-step; duplicates of them may have been emitted" << endl;
    if (emitter.missed > 0)
        cout << PREFIX << "WARNING: verify_clause_store found " << emitter.missed
             << " duplicate clauses that the clause store per micro-step did not find" << endl;
}

// ---------------------------------------------------------------------------
// Plan extraction
// ---------------------------------------------------------------------------

[[noreturn]] static void extractionError(const string &message) {
    cerr << "batched_micro_steps_sat: plan extraction failed: " << message << endl;
    utils::exit_with(utils::ExitCode::CRITICAL_ERROR);
}

vector<int> BatchedMicroStepsEncoding::readState(int time) const {
    const vector<vector<int>> &vars = allTimesStateVars.at(time);
    vector<int> state(vars.size(), -1);
    for (size_t ts = 0; ts < vars.size(); ts++) {
        for (size_t s = 0; s < vars[ts].size(); s++) {
            if (ipasir_val(sat->solver, vars[ts][s]) > 0) {
                if (state[ts] != -1)
                    extractionError("factor " + to_string(ts) + " is in two states at time " + to_string(time));
                state[ts] = (int)s;
            }
        }
        if (state[ts] == -1)
            extractionError("factor " + to_string(ts) + " is in no state at time " + to_string(time));
    }
    return state;
}

/*
  The plan is read off occurrence by occurrence: the micro-steps in schedule
  order, and within a micro-step its selected labels in batch order, or, for
  flexible batches, in an order that respects the ordering constraints (draft,
  Section 5.2). Which transition a label takes in a factor is not part of the
  model. It is found by a path search through the selected labels between the
  states of the two layers; this also checks the plan.
*/
tuple<PlanState, vector<PlanState>, vector<int>, set<int>> BatchedMicroStepsEncoding::extractSolution(
    int initTime, vector<pair<int, int>> time_step_order) {
    const TaskInfo &task = encoder->getTask();
    const int numFactors = fts->get_size();
    const int numSteps = encoder->numSteps();
    const bool flexible = encoder->getConfig().flexible;

    vector<int> state = readState(initTime);
    vector<vector<int>> statesPerStep{state};
    vector<int> labels;
    set<int> timesteps_with_labels;

    struct Entry {
        int index; // into selected
        const LabelInFactor *lf;
    };
    vector<vector<pair<int, int>>> layersOfStep(numSteps); // (factor, index of its layer)
    vector<vector<Entry>> relevant(numFactors);           // selected labels relevant for a factor
    vector<vector<int>> path(numFactors);                 // states of a factor after each of them
    vector<size_t> cursor(numFactors, 0);
    vector<int> target(numFactors, -1), touched, selected, order, position;
    vector<pair<int, int>> changed;

    for (auto [labelTime, stateAfterTime] : time_step_order) {
        cout << "Time " << labelTime << endl;
        const int base = labelVariableBase.at(labelTime);
        const vector<vector<ScheduleEncoder::NewLayer>> &layers = allTimesLayers.at(labelTime);
        for (auto &list : layersOfStep)
            list.clear();
        for (int ts = 0; ts < numFactors; ts++)
            for (size_t i = 0; i < layers[ts].size(); i++)
                layersOfStep[layers[ts][i].step].push_back({ts, (int)i});

        for (int step = 0; step < numSteps; step++) {
            const Batch &batch = encoder->batchOfStep(step);
            selected.clear();
            for (size_t pos = 0; pos < batch.size(); pos++)
                if (ipasir_val(sat->solver, base + 1 + encoder->labelRank(step, (int)pos)) > 0)
                    selected.push_back(batch[pos]);

            // The state of each factor after the micro-step. If none of the
            // new variables of a layer is true, the factor is in a shared
            // state and did not move.
            changed.clear();
            for (auto [ts, i] : layersOfStep[step]) {
                for (auto [s, var] : layers[ts][i].newVars) {
                    if (ipasir_val(sat->solver, var) > 0) {
                        if (s != state[ts])
                            changed.push_back({ts, s});
                        break;
                    }
                }
            }
            const string where = " (time " + to_string(labelTime) + ", micro-step " + to_string(step) + ")";
            if (selected.empty()) {
                if (!changed.empty())
                    extractionError("factor " + to_string(changed[0].first) + " changes its state although no "
                                    "label is selected" + where);
                continue;
            }
            timesteps_with_labels.insert(labelTime);

            touched.clear();
            for (size_t i = 0; i < selected.size(); i++) {
                for (auto [ts, index] : task.byLabel[selected[i]]) {
                    if (relevant[ts].empty()) {
                        touched.push_back(ts);
                        target[ts] = state[ts];
                    }
                    relevant[ts].push_back({(int)i, &task.byFactor[ts][index]});
                }
            }
            for (auto [ts, s] : changed) {
                if (relevant[ts].empty())
                    extractionError("factor " + to_string(ts) + " changes its state although no selected "
                                    "label is relevant for it" + where);
                target[ts] = s;
            }

            // Order of the selected labels.
            order.resize(selected.size());
            for (size_t i = 0; i < selected.size(); i++)
                order[i] = (int)i;
            if (flexible && selected.size() > 1) {
                // A selected looping label without a self-loop at s_j precedes
                // all selected moving labels of the factor, one without a
                // self-loop at s_i succeeds all of them.
                vector<vector<int>> successors(selected.size());
                vector<int> indegree(selected.size(), 0);
                for (int ts : touched) {
                    const int si = state[ts], sj = target[ts];
                    if (si == sj)
                        continue;
                    for (const Entry &looping : relevant[ts]) {
                        if (looping.lf->moving)
                            continue;
                        const bool atSource = looping.lf->loopsAt(si), atTarget = looping.lf->loopsAt(sj);
                        if (atSource && atTarget)
                            continue;
                        if (!atSource && !atTarget)
                            extractionError("label " + to_string(looping.lf->label) + " has no self-loop in "
                                            "either state of factor " + to_string(ts) + where);
                        for (const Entry &moving : relevant[ts]) {
                            if (!moving.lf->moving)
                                continue;
                            const int first = atSource ? looping.index : moving.index;
                            const int second = atSource ? moving.index : looping.index;
                            successors[first].push_back(second);
                            indegree[second]++;
                        }
                    }
                }
                priority_queue<int, vector<int>, greater<int>> ready;
                for (size_t i = 0; i < selected.size(); i++)
                    if (indegree[i] == 0)
                        ready.push((int)i);
                order.clear();
                while (!ready.empty()) {
                    const int i = ready.top();
                    ready.pop();
                    order.push_back(i);
                    for (int j : successors[i])
                        if (--indegree[j] == 0)
                            ready.push(j);
                }
                if (order.size() != selected.size())
                    extractionError("the ordering constraints of the selected labels are cyclic" + where);
                position.assign(selected.size(), 0);
                for (size_t p = 0; p < order.size(); p++)
                    position[order[p]] = (int)p;
                for (int ts : touched)
                    sort(relevant[ts].begin(), relevant[ts].end(), [&](const Entry &a, const Entry &b) {
                        return position[a.index] < position[b.index];
                    });
            }

            // Per factor: a path from its state through the selected labels to
            // its state after the micro-step.
            for (int ts : touched) {
                const vector<Entry> &entries = relevant[ts];
                vector<vector<int>> reach(entries.size() + 1);
                reach[0] = {state[ts]};
                for (size_t p = 0; p < entries.size(); p++) {
                    for (auto [from, to] : entries[p].lf->transitions)
                        if (binary_search(reach[p].begin(), reach[p].end(), from))
                            reach[p + 1].push_back(to);
                    sort(reach[p + 1].begin(), reach[p + 1].end());
                    reach[p + 1].erase(unique(reach[p + 1].begin(), reach[p + 1].end()), reach[p + 1].end());
                }
                if (!binary_search(reach.back().begin(), reach.back().end(), target[ts])) {
                    string names;
                    for (const Entry &entry : entries)
                        names += " " + to_string(entry.lf->label);
                    extractionError("in factor " + to_string(ts) + " the selected labels" + names +
                                    " do not lead from state " + to_string(state[ts]) + " to state " +
                                    to_string(target[ts]) + " in this order" + where);
                }
                path[ts].assign(entries.size(), -1);
                int current = target[ts];
                for (size_t p = entries.size(); p-- > 0;) {
                    path[ts][p] = current;
                    for (auto [from, to] : entries[p].lf->transitions) {
                        if (to == current && binary_search(reach[p].begin(), reach[p].end(), from)) {
                            current = from;
                            break;
                        }
                    }
                }
                cursor[ts] = 0;
            }

            for (int i : order) {
                const int label = selected[i];
                cout << "Label : " << label << endl;
                for (auto [ts, index] : task.byLabel[label])
                    state[ts] = path[ts][cursor[ts]++];
                labels.push_back(label);
                statesPerStep.push_back(state);
            }
            for (int ts : touched)
                relevant[ts].clear();
        }

        if (state != readState(stateAfterTime))
            extractionError("the micro-steps of time " + to_string(labelTime) + " do not lead to the state "
                            "of time " + to_string(stateAfterTime));
    }

    cout << "Total states: " << statesPerStep.size() << endl;
    cout << "Total labels: " << labels.size() << endl;
    cout << "Total timesteps with label: " << timesteps_with_labels.size() << endl;

    PlanState goalState = PlanState(vector<int>(statesPerStep.back()));
    vector<PlanState> states;
    for (vector<int> &s : statesPerStep)
        states.push_back(PlanState(std::move(s)));
    return make_tuple(goalState, states, labels, timesteps_with_labels);
}

}
