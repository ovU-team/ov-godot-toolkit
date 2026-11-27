#include "native_core/ordered_workers.hpp"

#include <algorithm>
#include <cmath>
#include <condition_variable>
#include <exception>
#include <queue>
#include <stdexcept>

namespace native_core {
namespace {

thread_local const OrderedWorkers *active_executor{};

class ExecutorScope {
public:
    explicit ExecutorScope(const OrderedWorkers *executor)
        : previous_(active_executor) { active_executor = executor; }
    ~ExecutorScope() { active_executor = previous_; }
private:
    const OrderedWorkers *previous_;
};

struct SweptAABB {
    double min_x{}, max_x{};
    double min_y{}, max_y{};
    double min_z{}, max_z{};
};

SweptAABB compute_swept_aabb(const InteractionActorInput &input, double seconds) {
    const auto motion = prepare_motion(
        input.actor.state,
        input.actor.intent,
        input.actor.jump,
        seconds,
        input.rooted,
        input.static_grounded,
        input.parameters
    );
    const Vec3 disp = motion.velocity * seconds;
    const Vec3 pos = input.actor.state.position;

    SweptAABB box;
    box.min_x = std::min(pos.x, pos.x + disp.x);
    box.max_x = std::max(pos.x, pos.x + disp.x);
    box.min_y = std::min(pos.y, pos.y + disp.y);
    box.max_y = std::max(pos.y, pos.y + disp.y);
    box.min_z = std::min(pos.z, pos.z + disp.z);
    box.max_z = std::max(pos.z, pos.z + disp.z);
    return box;
}

bool swept_aabbs_overlap(const SweptAABB &a, const SweptAABB &b) {
    constexpr double eps = 1e-3;
    const bool overlap_x = (a.min_x <= b.max_x + 2.0 * player_size.x + eps) &&
                           (b.min_x <= a.max_x + 2.0 * player_size.x + eps);
    const bool overlap_y = (a.min_y <= b.max_y + 2.0 * player_size.y + eps) &&
                           (b.min_y <= a.max_y + 2.0 * player_size.y + eps);
    const bool overlap_z = (a.min_z <= b.max_z + 2.0 * player_size.z + eps) &&
                           (b.min_z <= a.max_z + 2.0 * player_size.z + eps);
    return overlap_x && overlap_y && overlap_z;
}

} // namespace

struct OrderedWorkers::Impl {
    struct Batch {
        std::size_t count{};
        std::size_t next{};
        std::size_t remaining{};
        std::function<void(std::size_t)> job;
        std::vector<std::exception_ptr> failures;
        std::condition_variable completed;
    };

    std::mutex mutex;
    std::condition_variable available;
    Batch *batch{};
    bool stopping{};
    std::vector<std::thread> threads;

    void run() {
        std::unique_lock lock(mutex);
        for (;;) {
            available.wait(lock, [this] { return stopping || batch != nullptr; });
            if (stopping) return;
            Batch *current = batch;
            if (current->next == current->count) {
                available.wait(lock, [this, current] {
                    return stopping || batch != current || current->next < current->count;
                });
                if (stopping) return;
                continue;
            }
            const std::size_t index = current->next++;
            lock.unlock();
            std::exception_ptr failure;
            try {
                ExecutorScope scope(owner);
                current->job(index);
            } catch (...) {
                failure = std::current_exception();
            }
            lock.lock();
            current->failures[index] = failure;
            if (--current->remaining == 0) {
                batch = nullptr;
                current->completed.notify_one();
                available.notify_all();
            }
        }
    }

    const OrderedWorkers *owner{};
};

OrderedWorkers::OrderedWorkers(std::size_t worker_count)
    : worker_count_(worker_count) {
    if (worker_count == 0 || worker_count > maximum_worker_count)
        throw std::invalid_argument("worker_count must be in [1, 64]");
    if (worker_count == 1) return;
    impl_ = std::make_unique<Impl>();
    impl_->owner = this;
    try {
        impl_->threads.reserve(worker_count);
        for (std::size_t i = 0; i < worker_count; ++i)
            impl_->threads.emplace_back([this] { impl_->run(); });
    } catch (...) {
        {
            std::lock_guard lock(impl_->mutex);
            impl_->stopping = true;
        }
        impl_->available.notify_all();
        for (auto &thread : impl_->threads) if (thread.joinable()) thread.join();
        throw;
    }
}

OrderedWorkers::~OrderedWorkers() {
    if (!impl_) return;
    {
        std::lock_guard lock(impl_->mutex);
        impl_->stopping = true;
    }
    impl_->available.notify_all();
    for (auto &thread : impl_->threads) if (thread.joinable()) thread.join();
}

void OrderedWorkers::for_each_index(
    std::size_t count, const std::function<void(std::size_t)> &job) {
    if (active_executor == this)
        throw std::logic_error("recursive invocation of the same OrderedWorkers instance");
    std::lock_guard invocation_lock(invocation_mutex_);
    if (count == 0) return;
    if (worker_count_ == 1) {
        std::exception_ptr failure;
        for (std::size_t i = 0; i < count; ++i) {
            try {
                ExecutorScope scope(this);
                job(i);
            } catch (...) {
                if (!failure) failure = std::current_exception();
            }
        }
        if (failure) std::rethrow_exception(failure);
        return;
    }

    Impl::Batch batch;
    batch.count = count;
    batch.remaining = count;
    batch.job = job;
    batch.failures.resize(count);
    {
        std::unique_lock lock(impl_->mutex);
        batch.next = 0;
        impl_->batch = &batch;
        impl_->available.notify_all();
        batch.completed.wait(lock, [&batch] { return batch.remaining == 0; });
    }
    for (const auto &failure : batch.failures)
        if (failure) std::rethrow_exception(failure);
}

std::vector<PreparedMotion> prepare_motions_ordered(
    OrderedWorkers &workers, const std::vector<MotionPreparationInput> &inputs) {
    std::vector<PreparedMotion> results(inputs.size());
    workers.for_each_index(inputs.size(), [&inputs, &results](std::size_t index) {
        const auto &input = inputs[index];
        results[index] = prepare_motion(input.state, input.intent, input.jump,
                                        input.seconds, input.rooted,
                                        input.static_grounded, input.parameters);
    });
    return results;
}

std::vector<std::vector<std::size_t>> partition_interaction_groups(
    const std::vector<InteractionActorInput> &inputs,
    double seconds) {
    const std::size_t n = inputs.size();
    if (n == 0) return {};

    std::vector<SweptAABB> aabbs(n);
    for (std::size_t i = 0; i < n; ++i) {
        aabbs[i] = compute_swept_aabb(inputs[i], seconds);
    }

    std::vector<std::vector<std::size_t>> adj(n);
    for (std::size_t i = 0; i < n; ++i) {
        for (std::size_t j = i + 1; j < n; ++j) {
            if (swept_aabbs_overlap(aabbs[i], aabbs[j])) {
                adj[i].push_back(j);
                adj[j].push_back(i);
            }
        }
    }

    std::vector<bool> visited(n, false);
    std::vector<std::vector<std::size_t>> components;

    for (std::size_t i = 0; i < n; ++i) {
        if (visited[i]) continue;
        std::vector<std::size_t> comp;
        std::queue<std::size_t> q;
        q.push(i);
        visited[i] = true;

        while (!q.empty()) {
            std::size_t u = q.front();
            q.pop();
            comp.push_back(u);

            for (std::size_t v : adj[u]) {
                if (!visited[v]) {
                    visited[v] = true;
                    q.push(v);
                }
            }
        }

        std::sort(comp.begin(), comp.end());
        components.push_back(std::move(comp));
    }

    std::sort(components.begin(), components.end(),
              [](const std::vector<std::size_t> &a, const std::vector<std::size_t> &b) {
                  return a[0] < b[0];
              });

    return components;
}

std::vector<ActorStepResult> advance_interaction_groups_ordered(
    std::vector<InteractionActorInput> &inputs,
    double seconds,
    OrderedWorkerPool &pool,
    const StaticQuery &static_query) {
    if (!(seconds > 0.0) || !std::isfinite(seconds)) {
        throw std::invalid_argument("seconds must be finite and positive");
    }
    const std::size_t n = inputs.size();
    if (n == 0) return {};

    const std::vector<std::vector<std::size_t>> groups =
        partition_interaction_groups(inputs, seconds);

    struct StepOutcome {
        std::size_t actor_index{};
        ActorStepResult result;
        MovementState updated_state;
        bool apply_state{};
    };

    auto group_worker = [&](const std::vector<std::size_t> &group,
                            std::size_t) -> std::vector<StepOutcome> {
        std::vector<StepOutcome> outcomes;
        outcomes.reserve(group.size());

        // Snapshot group member positions
        const std::size_t group_size = group.size();
        std::vector<Vec3> current_pos(group_size);
        for (std::size_t k = 0; k < group_size; ++k) {
            current_pos[k] = inputs[group[k]].actor.state.position;
        }

        for (std::size_t k = 0; k < group_size; ++k) {
            const std::size_t actor_idx = group[k];
            const auto &in = inputs[actor_idx];
            MovementState state = in.actor.state;

            const PreparedMotion prep = prepare_motion(
                state,
                in.actor.intent,
                in.actor.jump,
                seconds,
                in.rooted,
                in.static_grounded,
                in.parameters
            );

            const Vec3 requested_disp = prep.velocity * seconds;
            Vec3 origin = state.position;
            Vec3 accepted_disp = requested_disp;
            bool static_grounded = false;

            if (static_query) {
                const QueryResult q = resolve_static_motion(
                    origin,
                    requested_disp,
                    state.grounded,
                    static_query
                );
                if (!q.ok) {
                    outcomes.push_back({actor_idx, ActorStepResult{false, q.error, state}, state, false});
                    continue;
                }
                origin = q.position;
                accepted_disp = Vec3{};
                static_grounded = q.grounded;
            }

            std::vector<Vec3> other_feet;
            other_feet.reserve(group_size > 0 ? group_size - 1 : 0);
            for (std::size_t m = 0; m < group_size; ++m) {
                if (m != k) {
                    other_feet.push_back(current_pos[m]);
                }
            }

            const BoxMoveResult box = move_player_box(origin, accepted_disp, other_feet);
            current_pos[k] = box.position;

            MovementState new_state;
            new_state.position = box.position;
            new_state.velocity = (box.position - state.position) / seconds;
            new_state.vertical_velocity = prep.velocity.y;
            new_state.grounded = static_grounded || box.grounded;
            new_state.static_grounded = static_grounded;
            new_state.player_grounded = box.grounded;
            new_state.ceiling = box.ceiling;
            new_state.jump = prep.jump;

            outcomes.push_back({actor_idx, ActorStepResult{true, {}, new_state}, new_state, true});
        }

        return outcomes;
    };

    const std::vector<std::vector<StepOutcome>> group_results =
        pool.run_ordered<std::vector<std::size_t>, std::vector<StepOutcome>>(
            groups,
            group_worker
        );

    std::vector<ActorStepResult> final_results(n);
    for (const auto &outcomes : group_results) {
        for (const auto &out : outcomes) {
            final_results[out.actor_index] = out.result;
            if (out.apply_state) {
                inputs[out.actor_index].actor.state = out.updated_state;
            }
        }
    }

    return final_results;
}

} // namespace native_core
