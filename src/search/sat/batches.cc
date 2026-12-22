#include "batches.h"

#include <algorithm>
#include <cassert>
#include <istream>
#include <sstream>
#include <stdexcept>

using namespace std;

namespace batched_micro_steps {

namespace {
bool containsSorted(const vector<int> &sorted, int x) {
    return binary_search(sorted.begin(), sorted.end(), x);
}

const int STATE_BITS = 21;

uint64_t key2(int factor, int state) {
    return (uint64_t(factor) << STATE_BITS) | uint64_t(state);
}

uint64_t key3(int factor, int source, int target) {
    return (uint64_t(factor) << (2 * STATE_BITS)) | (uint64_t(source) << STATE_BITS) | uint64_t(target);
}

template<class Map>
void resetMap(Map &m) {
    // clear() is linear in the number of buckets, which stays large after one large batch
    if (m.bucket_count() > 1024)
        Map().swap(m);
    else
        m.clear();
}
}

// ---------------------------------------------------------------------------
// Task description
// ---------------------------------------------------------------------------

bool LabelInFactor::isSource(int state) const {
    return containsSorted(sources, state);
}

bool LabelInFactor::isTarget(int state) const {
    return containsSorted(targets, state);
}

bool LabelInFactor::loopsAt(int state) const {
    return containsSorted(loops, state);
}

bool LabelInFactor::hasTransition(int source, int target) const {
    return binary_search(transitions.begin(), transitions.end(), make_pair(source, target));
}

void TaskInfo::init(int numLabels_, const vector<int> &numStates_, const vector<int> &labelOrder_) {
    numLabels = numLabels_;
    numStates = numStates_;
    labelOrder = labelOrder_;
    if ((int)labelOrder.size() != numLabels)
        throw runtime_error("the label order must contain every label once");
    labelPosition.assign(numLabels, -1);
    for (int pos = 0; pos < numLabels; pos++) {
        int label = labelOrder[pos];
        if (label < 0 || label >= numLabels || labelPosition[label] != -1)
            throw runtime_error("the label order must contain every label once");
        labelPosition[label] = pos;
    }
    if (numStates.size() >= (size_t(1) << (64 - 2 * STATE_BITS)))
        throw runtime_error("too many factors for the batch construction");
    for (int n : numStates)
        if (n >= (1 << STATE_BITS))
            throw runtime_error("a factor has too many states for the batch construction");
    byFactor.assign(numStates.size(), {});
    byLabel.assign(numLabels, {});
}

void TaskInfo::addLabelInFactor(int factor, int label, vector<pair<int, int>> transitions) {
    sort(transitions.begin(), transitions.end());
    transitions.erase(unique(transitions.begin(), transitions.end()), transitions.end());

    LabelInFactor lf;
    lf.label = label;
    lf.factor = factor;
    vector<int> leaves, enters; // through non-self-loop transitions
    for (auto [s, t] : transitions) {
        lf.sources.push_back(s);
        lf.targets.push_back(t);
        if (s == t) {
            lf.loops.push_back(s);
        } else {
            lf.moving = true;
            lf.moved.push_back(s);
            lf.moved.push_back(t);
            leaves.push_back(s);
            enters.push_back(t);
        }
    }
    if (!lf.moving && (int)lf.loops.size() == numStates[factor])
        return; // irrelevant for the factor

    auto sortUnique = [](vector<int> &v) {
        sort(v.begin(), v.end());
        v.erase(unique(v.begin(), v.end()), v.end());
    };
    sortUnique(lf.sources);
    sortUnique(lf.targets);
    sortUnique(lf.loops);
    sortUnique(lf.moved);
    sortUnique(leaves);
    sortUnique(enters);
    for (int s : leaves)
        if (containsSorted(enters, s) && !containsSorted(lf.loops, s))
            lf.ownZeros.push_back(s);
    lf.transitions = std::move(transitions);
    byFactor[factor].push_back(std::move(lf));
}

void TaskInfo::finalize() {
    for (auto &occurrences : byLabel)
        occurrences.clear();
    for (size_t f = 0; f < byFactor.size(); f++)
        for (size_t i = 0; i < byFactor[f].size(); i++)
            byLabel[byFactor[f][i].label].push_back({(int)f, (int)i});
}

int TaskInfo::maxNumStates() const {
    int result = 0;
    for (int n : numStates)
        result = max(result, n);
    return result;
}

// ---------------------------------------------------------------------------
// Property checks
// ---------------------------------------------------------------------------

BatchBuilder::BatchBuilder(const TaskInfo &task, const Requirements &requirements)
    : task(task), req(requirements) {
    if (req.binary)
        req.chainFree = true;
    factors.resize(task.numStates.size());
    const int nodes = task.numLabels + (int)task.numStates.size();
    parent.resize(nodes);
    for (int i = 0; i < nodes; i++)
        parent[i] = i;
    treeSize.assign(nodes, 1);
    const int maxStates = task.maxNumStates();
    stampLoop.assign(maxStates, 0);
    stamp23.assign(maxStates, 0);
    stamp24.assign(maxStates, 0);
}

void BatchBuilder::reset() {
    undoUnions(0);
    for (int f : touchedFactors) {
        FactorState &fs = factors[f];
        fs.moving.clear();
        fs.looping.clear();
        fs.edges.clear();
        fs.inFB = false;
    }
    touchedFactors.clear();
    resetMap(owners);
    resetMap(successors);
    resetMap(bySource);
    batch.clear();
    labelsWithOwnZero = 0;
    rejectedBy = "";
}

/*
  Chain-free (draft, Definition 2): any two labels of the batch that share a
  non-self-loop transition from s_i to s_j both have a self-loop at s_j, or
  both have one at s_i.
*/
bool BatchBuilder::chainFreeWith(const LabelInFactor &lf) const {
    for (auto [a, b] : lf.transitions) {
        if (a == b)
            continue;
        auto it = owners.find(key3(lf.factor, a, b));
        if (it == owners.end())
            continue;
        const bool loopsAtSource = lf.loopsAt(a), loopsAtTarget = lf.loopsAt(b);
        for (const LabelInFactor *other : it->second)
            if (!(loopsAtTarget && other->loopsAt(b)) && !(loopsAtSource && other->loopsAt(a)))
                return false;
    }
    return true;
}

/*
  Interaction zero (draft, Section 5.3): different states s_i, s_j such that a
  label has a transition from s_i and one into s_j but none from s_i to s_j,
  while another label of the batch has one. Adding a label can create such an
  entry in its own slice (first loop) or in the slice of a label of the batch
  (second loop).
*/
bool BatchBuilder::noInteractionZeroWith(const LabelInFactor &lf) const {
    for (int a : lf.sources) {
        auto it = successors.find(key2(lf.factor, a));
        if (it == successors.end())
            continue;
        for (int b : it->second)
            if (lf.isTarget(b) && !lf.hasTransition(a, b))
                return false;
    }
    for (auto [a, b] : lf.transitions) {
        if (a == b || owners.count(key3(lf.factor, a, b)))
            continue;
        // no label of the batch has the transition from a to b
        auto it = bySource.find(key2(lf.factor, a));
        if (it == bySource.end())
            continue;
        for (const LabelInFactor *other : it->second)
            if (other->isTarget(b))
                return false;
    }
    return true;
}

/*
  Condition (FB) for one looping label (draft, Appendix F). For a state s
  without a self-loop of the label, the clause "s in the earlier layer implies
  not l" is sound iff no transition of the batch leads from s to a state with a
  self-loop of l, and the clause "l implies not s in the later layer" is sound
  iff none leads to s from such a state. (FB) requires, for all s_i, s_j
  without a self-loop of l that are equal or connected by a transition of the
  batch, that the first clause is sound for s_i or the second for s_j.
*/
bool BatchBuilder::fbHolds(const vector<pair<int, int>> &edges, const LabelInFactor &looping) {
    ++epoch;
    for (int s : looping.loops)
        stampLoop[s] = epoch;
    for (auto [a, b] : edges) {
        const bool loopA = stampLoop[a] == epoch, loopB = stampLoop[b] == epoch;
        if (!loopA && loopB)
            stamp23[a] = epoch; // first clause unsound for a
        if (loopA && !loopB)
            stamp24[b] = epoch; // second clause unsound for b
    }
    for (auto [a, b] : edges) {
        if (stamp23[a] == epoch && stamp24[b] == epoch)
            return false; // s_i = a, s_j = b
        if (stamp23[a] == epoch && stamp24[a] == epoch)
            return false; // s_i = s_j = a
        if (stamp23[b] == epoch && stamp24[b] == epoch)
            return false; // s_i = s_j = b
    }
    return true;
}

bool BatchBuilder::fbWith(const LabelInFactor &lf) {
    const FactorState &fs = factors[lf.factor];
    if (!lf.moving)
        return fs.edges.empty() || fbHolds(fs.edges, lf);
    if (fs.looping.empty())
        return true;
    edgeBuffer = fs.edges;
    for (auto [a, b] : lf.transitions)
        if (a != b && !owners.count(key3(lf.factor, a, b)))
            edgeBuffer.push_back({a, b});
    for (const LabelInFactor *looping : fs.looping)
        if (!fbHolds(edgeBuffer, *looping))
            return false;
    return true;
}

int BatchBuilder::find(int node) const {
    while (parent[node] != node)
        node = parent[node];
    return node;
}

bool BatchBuilder::link(int a, int b) {
    int ra = find(a), rb = find(b);
    if (ra == rb)
        return false;
    if (treeSize[ra] < treeSize[rb])
        swap(ra, rb);
    parent[rb] = ra;
    treeSize[ra] += treeSize[rb];
    unions.push_back({rb, ra});
    return true;
}

void BatchBuilder::undoUnions(size_t downTo) {
    while (unions.size() > downTo) {
        auto [child, root] = unions.back();
        unions.pop_back();
        parent[child] = child;
        treeSize[root] -= treeSize[child];
    }
}

/*
  Flexible (draft, Definition 3): F_B is the set of factors in which the batch
  has both a moving and a looping label; the dependency graph joins a label and
  a factor of F_B iff the label is relevant for the factor; the batch is
  flexible iff this graph has no cycle. Adding a label adds its edges to the
  factors of F_B, and all edges of every factor that enters F_B. The graph
  stays a forest iff no added edge joins two connected nodes. On success the
  edges stay in the union-find structure.
*/
bool BatchBuilder::forestWith(int label) {
    const size_t before = unions.size();
    for (auto [f, index] : task.byLabel[label]) {
        const LabelInFactor &lf = task.byFactor[f][index];
        const FactorState &fs = factors[f];
        const bool hasMoving = lf.moving || !fs.moving.empty();
        const bool hasLooping = !lf.moving || !fs.looping.empty();
        if (!hasMoving || !hasLooping)
            continue;
        const int factorNode = task.numLabels + f;
        bool ok = true;
        if (!fs.inFB) {
            for (const LabelInFactor *other : fs.moving)
                ok = ok && link(other->label, factorNode);
            for (const LabelInFactor *other : fs.looping)
                ok = ok && link(other->label, factorNode);
        }
        ok = ok && link(label, factorNode);
        if (!ok) {
            undoUnions(before);
            return false;
        }
    }
    return true;
}

void BatchBuilder::commit(int label, bool hasOwnZero) {
    batch.push_back(label);
    if (hasOwnZero)
        labelsWithOwnZero++;
    for (auto [f, index] : task.byLabel[label]) {
        const LabelInFactor &lf = task.byFactor[f][index];
        FactorState &fs = factors[f];
        if (fs.moving.empty() && fs.looping.empty())
            touchedFactors.push_back(f);
        (lf.moving ? fs.moving : fs.looping).push_back(&lf);
        fs.inFB = !fs.moving.empty() && !fs.looping.empty();
        if (!lf.moving)
            continue;
        for (auto [a, b] : lf.transitions) {
            if (a == b)
                continue;
            vector<const LabelInFactor *> &sharing = owners[key3(f, a, b)];
            if (sharing.empty()) {
                fs.edges.push_back({a, b});
                if (req.binary)
                    successors[key2(f, a)].push_back(b);
            }
            sharing.push_back(&lf);
        }
        if (req.binary)
            for (int a : lf.sources)
                bySource[key2(f, a)].push_back(&lf);
    }
}

bool BatchBuilder::tryAdd(int label) {
    rejectedBy = "";
    bool hasOwnZero = false;
    for (auto [f, index] : task.byLabel[label]) {
        const LabelInFactor &lf = task.byFactor[f][index];
        if (!lf.ownZeros.empty())
            hasOwnZero = true;
        if (!lf.moving)
            continue;
        if (req.chainFree && !chainFreeWith(lf)) {
            rejectedBy = "chain-free";
            return false;
        }
        if (req.binary && !noInteractionZeroWith(lf)) {
            rejectedBy = "binary (interaction zero)";
            return false;
        }
    }
    if (req.binary && hasOwnZero) {
        if (req.nonBinary == NonBinaryLabels::SINGLETON) {
            rejectedBy = "binary (own zero)";
            return false;
        }
        if (req.nonBinary == NonBinaryLabels::MIXED_ONE && labelsWithOwnZero >= 1) {
            rejectedBy = "binary (second label with an own zero)";
            return false;
        }
    }
    if (req.binary && req.flexible) {
        for (auto [f, index] : task.byLabel[label]) {
            if (!fbWith(task.byFactor[f][index])) {
                rejectedBy = "condition (FB)";
                return false;
            }
        }
    }
    if (req.flexible && !forestWith(label)) {
        rejectedBy = "flexible";
        return false;
    }
    commit(label, hasOwnZero);
    return true;
}

bool hasProperties(const TaskInfo &task, const Requirements &requirements, const Batch &batch, string *why) {
    if (batch.size() <= 1)
        return true;
    BatchBuilder builder(task, requirements);
    for (int label : batch) {
        if (!builder.tryAdd(label)) {
            if (why)
                *why = "label " + to_string(label) + " breaks the property: " + builder.rejection();
            return false;
        }
    }
    return true;
}

// ---------------------------------------------------------------------------
// Partitions and schedules
// ---------------------------------------------------------------------------

vector<Batch> greedyBatches(const TaskInfo &task, const Requirements &requirements,
                            const GreedyOptions &options) {
    vector<Batch> result;
    BatchBuilder builder(task, requirements);
    const int maxSize = options.maxBatchSize;
    auto full = [&]() {
        return maxSize > 0 && (int)builder.labels().size() >= maxSize;
    };

    if (options.contiguous) {
        // A batch ends at the first label that does not fit: the sequence of
        // the batches follows the label order.
        const vector<int> &order = task.labelOrder;
        size_t i = 0;
        while (i < order.size()) {
            builder.reset();
            const size_t start = i;
            while (i < order.size() && !full() && builder.tryAdd(order[i]))
                i++;
            if (i == start)
                result.push_back({order[i++]}); // step 3: not even alone
            else
                result.push_back(builder.labels());
        }
        return result;
    }

    vector<int> remaining = task.labelOrder, rest;
    while (!remaining.empty()) {
        builder.reset();
        rest.clear();
        size_t i = 0;
        for (; i < remaining.size() && !full(); i++)
            if (!builder.tryAdd(remaining[i]))
                rest.push_back(remaining[i]);
        rest.insert(rest.end(), remaining.begin() + i, remaining.end());
        if (builder.labels().empty()) {
            // Step 3: no remaining label has the required properties on its
            // own. The properties are hereditary, so this stays true: all
            // remaining labels form singleton batches, in label order.
            for (int label : rest)
                result.push_back({label});
            break;
        }
        result.push_back(builder.labels());
        remaining.swap(rest);
    }
    return result;
}

vector<Batch> singletonBatches(const TaskInfo &task) {
    vector<Batch> result;
    result.reserve(task.labelOrder.size());
    for (int label : task.labelOrder)
        result.push_back({label});
    return result;
}

static void sortByPosition(const TaskInfo &task, Batch &batch) {
    sort(batch.begin(), batch.end(), [&](int a, int b) {
        return task.labelPosition[a] < task.labelPosition[b];
    });
}

vector<Batch> chunkBatches(const TaskInfo &task, const vector<int> &labels, int batchSize) {
    vector<Batch> result;
    const int n = (int)labels.size();
    batchSize = max(1, batchSize);
    for (int start = 0; start < n; start += batchSize)
        result.emplace_back(labels.begin() + start, labels.begin() + min(n, start + batchSize));
    for (Batch &batch : result)
        sortByPosition(task, batch);
    return result;
}

bool readBatches(istream &in, const TaskInfo &task, vector<Batch> &batches, string &error) {
    batches.clear();
    vector<char> seen(task.numLabels, 0);
    int numSeen = 0;
    string line;
    int lineNumber = 0;
    while (getline(in, line)) {
        lineNumber++;
        const size_t comment = line.find('#');
        if (comment != string::npos)
            line.erase(comment);
        istringstream tokens(line);
        Batch batch;
        string token;
        while (tokens >> token) {
            size_t used = 0;
            int label = -1;
            try {
                label = stoi(token, &used);
            } catch (const exception &) {
                used = 0;
            }
            if (used != token.size() || label < 0 || label >= task.numLabels) {
                error = "line " + to_string(lineNumber) + ": '" + token + "' is not a label (labels are 0 to " +
                        to_string(task.numLabels - 1) + ")";
                return false;
            }
            if (seen[label]) {
                error = "line " + to_string(lineNumber) + ": label " + to_string(label) + " occurs twice";
                return false;
            }
            seen[label] = 1;
            numSeen++;
            batch.push_back(label);
        }
        if (!batch.empty()) {
            sortByPosition(task, batch);
            batches.push_back(std::move(batch));
        }
    }
    if (numSeen != task.numLabels) {
        for (int label = 0; label < task.numLabels; label++) {
            if (!seen[label]) {
                error = to_string(task.numLabels - numSeen) + " labels are in no batch, the first one is label " +
                        to_string(label);
                break;
            }
        }
        return false;
    }
    return true;
}

vector<int> makeSchedule(int numBatches, ScheduleType type) {
    vector<int> schedule;
    for (int b = 0; b < numBatches; b++)
        schedule.push_back(b);
    if (type == ScheduleType::PALINDROME)
        for (int b = numBatches - 1; b >= 0; b--)
            schedule.push_back(b);
    return schedule;
}

}
