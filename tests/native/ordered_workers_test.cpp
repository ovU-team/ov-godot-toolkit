#include "native_core/ordered_workers.hpp"

#include <cassert>
#include <chrono>
#include <cmath>
#include <iostream>
#include <random>
#include <thread>
#include <vector>

using namespace native_core;

static bool near(double a, double b, double eps = 1e-9) {
    return std::abs(a - b) <= eps;
}

static bool state_equals(const MovementState &a, const MovementState &b) {
    return near(a.position.x, b.position.x) &&
           near(a.position.y, b.position.y) &&
           near(a.position.z, b.position.z) &&
           near(a.velocity.x, b.velocity.x) &&
           near(a.velocity.y, b.velocity.y) &&
           near(a.velocity.z, b.velocity.z) &&
           near(a.vertical_velocity, b.vertical_velocity) &&
           (a.grounded == b.grounded) &&
           (a.static_grounded == b.static_grounded) &&
           (a.player_grounded == b.player_grounded) &&
           (a.ceiling == b.ceiling);
}

void test_worker_pool_basics() {
    OrderedWorkers pool(4);
    assert(pool.worker_count() == 4);

    // Invalid worker counts
    bool caught_invalid = false;
    try {
        OrderedWorkers bad(0);
    } catch (const std::invalid_argument &) {
        caught_invalid = true;
    }
    assert(caught_invalid);

    try {
        OrderedWorkers bad(65);
    } catch (const std::invalid_argument &) {
        caught_invalid = true;
    }
    assert(caught_invalid);

    // Recursive invocation check
    bool caught_recursive = false;
    pool.for_each_index(1, [&](std::size_t) {
        try {
            pool.for_each_index(1, [](std::size_t) {});
        } catch (const std::logic_error &) {
            caught_recursive = true;
        }
    });
    assert(caught_recursive);

    // Exception propagation with lowest index
    bool caught_ex = false;
    try {
        pool.for_each_index(10, [](std::size_t idx) {
            if (idx == 3) throw std::runtime_error("idx3");
            if (idx == 7) throw std::runtime_error("idx7");
        });
    } catch (const std::runtime_error &e) {
        caught_ex = true;
        assert(std::string(e.what()) == "idx3");
    }
    assert(caught_ex);

    // prepare_motions_ordered
    std::vector<MotionPreparationInput> prep_inputs(10);
    for (std::size_t i = 0; i < prep_inputs.size(); ++i) {
        prep_inputs[i].state.position = {static_cast<double>(i), 0, 0};
        prep_inputs[i].intent = {1.0, 0, 0};
        prep_inputs[i].seconds = 0.032;
        prep_inputs[i].rooted = true;
        prep_inputs[i].static_grounded = true;
    }
    OrderedWorkers single_worker(1);
    const auto ref_motions = prepare_motions_ordered(single_worker, prep_inputs);
    const auto par_motions = prepare_motions_ordered(pool, prep_inputs);
    assert(ref_motions.size() == par_motions.size());
    for (std::size_t i = 0; i < ref_motions.size(); ++i) {
        assert(ref_motions[i].velocity == par_motions[i].velocity);
        assert(ref_motions[i].launched == par_motions[i].launched);
    }
}

void test_partition_interaction_groups() {
    // Actor 0 at (0, 0, 0) moving to (0.1, 0, 0)
    // Actor 1 at (0.5, 0, 0) moving to (0.6, 0, 0) -> overlapping with Actor 0 (distance 0.5 <= 2*0.42 + 1e-3 = 0.841)
    // Actor 2 at (10, 0, 0) moving to (10.1, 0, 0) -> independent
    // Actor 3 at (20, 0, 0) moving to (20.5, 0, 0)
    // Actor 4 at (20.6, 0, 0) moving to (20.6, 0, 0) -> overlapping with Actor 3
    std::vector<InteractionActorInput> inputs(5);
    inputs[0].actor.id = "a0";
    inputs[0].actor.state.position = {0, 0, 0};
    inputs[0].actor.intent = {1.0, 0, 0};

    inputs[1].actor.id = "a1";
    inputs[1].actor.state.position = {0.5, 0, 0};
    inputs[1].actor.intent = {1.0, 0, 0};

    inputs[2].actor.id = "a2";
    inputs[2].actor.state.position = {10, 0, 0};
    inputs[2].actor.intent = {1.0, 0, 0};

    inputs[3].actor.id = "a3";
    inputs[3].actor.state.position = {20, 0, 0};
    inputs[3].actor.intent = {1.0, 0, 0};

    inputs[4].actor.id = "a4";
    inputs[4].actor.state.position = {20.6, 0, 0};
    inputs[4].actor.intent = {0, 0, 0};

    for (auto &in : inputs) {
        in.actor.state.grounded = true;
        in.actor.state.static_grounded = true;
        in.rooted = true;
        in.static_grounded = true;
    }

    const auto groups = partition_interaction_groups(inputs, 0.032);
    assert(groups.size() == 3);
    assert(groups[0] == (std::vector<std::size_t>{0, 1}));
    assert(groups[1] == (std::vector<std::size_t>{2}));
    assert(groups[2] == (std::vector<std::size_t>{3, 4}));
}

void test_sequential_observation_within_group() {
    // Within a single group, actor 0 moves from (0, 0, 0) forward.
    // Actor 1 starts behind actor 0 at (-0.5, 0, 0) and moves toward actor 0.
    // Because actor 0 executes first and updates its position, actor 1 must observe
    // actor 0's updated position during move_player_box.
    std::vector<InteractionActorInput> inputs(2);
    inputs[0].actor.id = "a0";
    inputs[0].actor.state.position = {0, 0, 0};
    inputs[0].actor.intent = {2.0, 0, 0}; // moves positive X

    inputs[1].actor.id = "a1";
    inputs[1].actor.state.position = {-0.6, 0, 0};
    inputs[1].actor.intent = {2.0, 0, 0}; // follows positive X

    for (auto &in : inputs) {
        in.actor.state.grounded = true;
        in.actor.state.static_grounded = true;
        in.rooted = true;
        in.static_grounded = true;
    }

    OrderedWorkers pool(1);
    auto inputs_copy = inputs;
    const auto results = advance_interaction_groups_ordered(inputs_copy, 0.032, pool);
    assert(results.size() == 2 && results[0].ok && results[1].ok);

    // Both should have progressed forward
    assert(inputs_copy[0].actor.state.position.x > 0.0);
    assert(inputs_copy[1].actor.state.position.x > -0.6);
}

void test_equivalence_1_vs_4_workers() {
    // Generate a set of 8 independent clusters of 2 interacting actors each (16 actors total).
    std::vector<InteractionActorInput> base_inputs(16);
    for (std::size_t g = 0; g < 8; ++g) {
        const double base_x = static_cast<double>(g) * 20.0;
        base_inputs[2 * g].actor.id = "actor_" + std::to_string(2 * g);
        base_inputs[2 * g].actor.state.position = {base_x, 0.0, 0.0};
        base_inputs[2 * g].actor.intent = {1.5, 0.0, 0.5};

        base_inputs[2 * g + 1].actor.id = "actor_" + std::to_string(2 * g + 1);
        base_inputs[2 * g + 1].actor.state.position = {base_x + 0.5, 0.0, 0.1};
        base_inputs[2 * g + 1].actor.intent = {-0.8, 0.0, -0.2};
    }
    for (auto &in : base_inputs) {
        in.actor.state.grounded = true;
        in.actor.state.static_grounded = true;
        in.rooted = true;
        in.static_grounded = true;
    }

    OrderedWorkers pool1(1);
    OrderedWorkers pool4(4);

    auto inputs1 = base_inputs;
    auto inputs4 = base_inputs;

    const auto results1 = advance_interaction_groups_ordered(inputs1, 0.032, pool1);
    const auto results4 = advance_interaction_groups_ordered(inputs4, 0.032, pool4);

    assert(results1.size() == results4.size());
    for (std::size_t i = 0; i < results1.size(); ++i) {
        assert(results1[i].ok == results4[i].ok);
        assert(state_equals(results1[i].state, results4[i].state));
        assert(state_equals(inputs1[i].actor.state, inputs4[i].actor.state));
    }
}

void benchmark_multigroup_workload() {
    // Multi-group workload: 64 groups of 4 interacting actors = 256 actors.
    // Each group is located at base_x = g * 50.0.
    // Static query performs obstacle bounds checks.
    const std::size_t num_groups = 64;
    const std::size_t actors_per_group = 4;
    const std::size_t total_actors = num_groups * actors_per_group;

    std::vector<InteractionActorInput> template_inputs(total_actors);
    for (std::size_t g = 0; g < num_groups; ++g) {
        const double base_x = static_cast<double>(g) * 50.0;
        for (std::size_t k = 0; k < actors_per_group; ++k) {
            const std::size_t idx = g * actors_per_group + k;
            template_inputs[idx].actor.id = "a_" + std::to_string(idx);
            template_inputs[idx].actor.state.position = {base_x + static_cast<double>(k) * 0.4, 0.0, 0.0};
            template_inputs[idx].actor.intent = {1.0 - static_cast<double>(k) * 0.2, 0.0, 0.1 * static_cast<double>(k)};
            template_inputs[idx].actor.state.grounded = true;
            template_inputs[idx].actor.state.static_grounded = true;
            template_inputs[idx].rooted = true;
            template_inputs[idx].static_grounded = true;
        }
    }

    StaticQuery static_query = [](Vec3 origin, Vec3 motion, bool grounded) {
        // Simple synthetic static query simulation with small work loop
        volatile double dummy = 0.0;
        for (int i = 0; i < 200; ++i) {
            dummy += std::sin(origin.x + motion.x + static_cast<double>(i));
        }
        (void)dummy;
        return QueryResult{true, {}, origin + motion, grounded};
    };

    OrderedWorkers pool1(1);
    OrderedWorkers pool4(4);

    constexpr int iterations = 12;
    std::vector<double> times1, times4;
    times1.reserve(iterations);
    times4.reserve(iterations);

    for (int iter = 0; iter < iterations; ++iter) {
        auto inputs1 = template_inputs;
        auto start1 = std::chrono::steady_clock::now();
        for (int tick = 0; tick < 8; ++tick) {
            advance_interaction_groups_ordered(inputs1, 0.032, pool1, static_query);
        }
        auto end1 = std::chrono::steady_clock::now();
        times1.push_back(std::chrono::duration<double, std::milli>(end1 - start1).count());

        auto inputs4 = template_inputs;
        auto start4 = std::chrono::steady_clock::now();
        for (int tick = 0; tick < 8; ++tick) {
            advance_interaction_groups_ordered(inputs4, 0.032, pool4, static_query);
        }
        auto end4 = std::chrono::steady_clock::now();
        times4.push_back(std::chrono::duration<double, std::milli>(end4 - start4).count());

        // Verify equivalence for every iteration
        for (std::size_t i = 0; i < total_actors; ++i) {
            assert(state_equals(inputs1[i].actor.state, inputs4[i].actor.state));
        }
    }

    std::sort(times1.begin(), times1.end());
    std::sort(times4.begin(), times4.end());
    const double median1 = times1[iterations / 2];
    const double median4 = times4[iterations / 2];
    const double speedup = median1 / median4;

    std::cout << "BENCHMARK (64 groups x 4 actors = 256 actors, 8 ticks):\n";
    std::cout << "  1 worker median: " << median1 << " ms\n";
    std::cout << "  4 workers median: " << median4 << " ms\n";
    std::cout << "  Speedup: " << speedup << "x\n";
}

int main() {
    test_worker_pool_basics();
    test_partition_interaction_groups();
    test_sequential_observation_within_group();
    test_equivalence_1_vs_4_workers();
    benchmark_multigroup_workload();
    std::cout << "ALL ORDERED WORKERS NATIVE TESTS PASSED\n";
    return 0;
}
