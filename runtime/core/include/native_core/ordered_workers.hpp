#pragma once

#include "native_core/runtime.hpp"

#include <cstddef>
#include <functional>
#include <memory>
#include <mutex>
#include <thread>
#include <vector>

namespace native_core {

/// Immutable inputs for one independent movement-preparation calculation.
struct MotionPreparationInput {
    MovementState state;
    Vec3 intent;
    bool jump{};
    double seconds{};
    bool rooted{};
    bool static_grounded{};
    MovementParameters parameters{};
};

/// Inputs for one interaction actor participating in grouped parallel simulation.
struct InteractionActorInput {
    ActorStep actor;
    bool rooted{true};
    bool static_grounded{true};
    MovementParameters parameters{};
};

class OrderedWorkers;
using OrderedWorkerPool = OrderedWorkers;

/// Persistent bounded executor for independent CPU-only preparation jobs.
///
/// Calls on one instance are serialized; each call owns its result storage and
/// publishes it only after every job succeeds. The one-worker configuration is
/// the synchronous reference path and creates no background thread. Worker
/// callbacks must use only their index and immutable values captured by value:
/// they must not call Godot APIs, mutate scene state, or access shared resources.
/// Destruction waits for queued and running jobs; the instance must not be
/// destroyed concurrently with a member call.
class OrderedWorkers {
public:
    static constexpr std::size_t maximum_worker_count = 64;

    /// Constructs an executor with exactly worker_count execution lanes.
    /// Counts outside [1, maximum_worker_count] are invalid.
    explicit OrderedWorkers(std::size_t worker_count);
    ~OrderedWorkers();

    OrderedWorkers(const OrderedWorkers &) = delete;
    OrderedWorkers &operator=(const OrderedWorkers &) = delete;
    OrderedWorkers(OrderedWorkers &&) = delete;
    OrderedWorkers &operator=(OrderedWorkers &&) = delete;

    /// Runs count callbacks. Concurrent calls from other threads are serialized;
    /// recursively invoking this same executor from a callback throws
    /// std::logic_error. A callback may write only to output storage exclusively
    /// assigned to its index. It must not call Godot APIs or mutate scene/shared
    /// resources. Exceptions are rethrown after all callbacks drain, selecting
    /// the lowest failing index. This generic callback API cannot roll back
    /// arbitrary callback side effects.
    void for_each_index(std::size_t count,
                        const std::function<void(std::size_t)> &job);

    /// Runs partitioned tasks across workers, accumulating results by task index.
    template <typename Task, typename ResultItem>
    std::vector<ResultItem> run_ordered(
        const std::vector<Task> &tasks,
        const std::function<ResultItem(const Task &, std::size_t)> &worker_func) {
        if (tasks.empty()) return {};
        std::vector<ResultItem> results(tasks.size());
        for_each_index(tasks.size(), [&](std::size_t index) {
            results[index] = worker_func(tasks[index], index);
        });
        return results;
    }

    std::size_t worker_count() const noexcept { return worker_count_; }

private:
    struct Impl;
    std::size_t worker_count_;
    std::unique_ptr<Impl> impl_;
    std::mutex invocation_mutex_;
};

/// Prepares independent movement requests in deterministic input order. Inputs
/// are read-only for the duration of the call and each result slot has one
/// writer. The local result vector is returned only after every preparation
/// succeeds, so a failure exposes no partial result.
/// Collision queries, actor ordering, and authoritative commit remain the
/// caller's responsibility; this function only calls prepare_motion.
std::vector<PreparedMotion> prepare_motions_ordered(
    OrderedWorkers &workers,
    const std::vector<MotionPreparationInput> &inputs);

/// Partitions interaction actors into independent connected components based
/// on swept AABB overlap along all three axes.
std::vector<std::vector<std::size_t>> partition_interaction_groups(
    const std::vector<InteractionActorInput> &inputs,
    double seconds);

/// Advances independent interaction groups in parallel using the worker pool,
/// with sequential observation and execution within each group.
std::vector<ActorStepResult> advance_interaction_groups_ordered(
    std::vector<InteractionActorInput> &inputs,
    double seconds,
    OrderedWorkerPool &pool,
    const StaticQuery &static_query = {});

} // namespace native_core
