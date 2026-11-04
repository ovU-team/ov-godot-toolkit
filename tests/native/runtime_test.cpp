#include "native_core/runtime.hpp"

#include <cassert>
#include <cmath>
#include <iostream>
#include <vector>

using namespace native_core;

static bool near(double first, double second, double tolerance = 1e-9) {
    return std::abs(first - second) <= tolerance;
}

int main() {
    TimingScheduler scheduler;
    scheduler.advance(31'999);
    assert(scheduler.pending(TimingScheduler::Clock::Simulation) == 0);
    scheduler.advance(1);
    assert(scheduler.pending(TimingScheduler::Clock::Simulation) == 1);
    assert(scheduler.pending(TimingScheduler::Clock::ClientSend) == 1);
    assert(scheduler.drain(TimingScheduler::Clock::Simulation, 0) == 0);
    assert(scheduler.drain(TimingScheduler::Clock::Simulation, 1) == 1);
    scheduler.advance(46'000);
    assert(scheduler.pending(TimingScheduler::Clock::ServerSend) == 1);
    assert(scheduler.next_deadline_us(TimingScheduler::Clock::ServerSend) == 78'000);
    scheduler.advance(780'000);
    assert(scheduler.pending(TimingScheduler::Clock::Simulation) == 25); // Backlog retained.
    assert(scheduler.drain(TimingScheduler::Clock::Simulation, 4) == 4);
    assert(scheduler.pending(TimingScheduler::Clock::Simulation) == 21);
    bool rejected_negative_delta = false;
    try { scheduler.advance(-1); } catch (const std::invalid_argument &) { rejected_negative_delta = true; }
    assert(rejected_negative_delta);

    MovementState grounded;
    grounded.grounded = true;
    grounded.static_grounded = true;
    const auto launch = prepare_motion(grounded, {10.0, 0.0, 0.0}, true, 0.032, true, true);
    assert(launch.launched);
    assert(near(launch.velocity.x, 1.28));
    assert(near(launch.velocity.y, 85.0 / 9.0));
    const auto falling = prepare_motion(MovementState{}, {}, false, 0.032, false, false);
    assert(near(falling.velocity.y, -0.64));

    const auto hit = sweep_relative({0, 0, 0}, {2, 0, 0}, {2, 0, 0}, {});
    assert(hit.hit && near(hit.fraction, 0.79));
    assert(hit.normals.size() == 1 && hit.normals[0].x == -1.0);
    const auto overlap = sweep_relative({0, 0, 0}, {1, 0, 0}, {0.1, 0.1, 0.1}, {});
    assert(!overlap.hit && overlap.initial_overlap);

    const auto clipped = clip_contact_motion({{"a", {3, 0, 0}}, {"b", {1, 0, 0}}},
                                              {{"a", "b", 0}});
    assert(near(clipped[0].motion.x, 1.0));
    assert(near(clipped[1].motion.x, 1.0));
    assert(select_support({0, 1.8, 0}, {{"z", {0, 0, 0}}, {"a", {0, 0, 0}}}, "z") == "z");
    assert(select_support({0, 1.8, 0}, {{"z", {0, 0, 0}}, {"a", {0, 0, 0}}}) == "a");

    const auto box = move_player_box({0, 0, 0}, {2, 0, 0}, {{1.0, 0, 0}});
    assert(box.position.x < 0.58 && box.position.x > 0.57);
    assert(!box.grounded && !box.ceiling);

    // Component fallback must not publish an earlier accepted axis when a later
    // axis reports a fatal query error.
    std::vector<int> query_axes;
    StaticQuery fatal_query = [&query_axes](Vec3 origin, Vec3 motion, bool) {
        query_axes.push_back(motion.y != 0.0 ? 1 : motion.x != 0.0 ? 0 : 2);
        if (motion == Vec3{1, 0, 1}) return QueryResult{false, "static_object_collision", {}, false};
        if (motion.z != 0.0) return QueryResult{false, "unknown_world", {}, false};
        return QueryResult{true, {}, origin + motion, false};
    };
    const QueryResult failed = resolve_static_motion({}, {1, 0, 1}, false, fatal_query);
    assert(!failed.ok && failed.error == "unknown_world");
    assert(failed.position == Vec3{});

    // Sequential order is observable: actor 2 sees actor 1's committed pose.
    std::vector<ActorStep> actors{
        {"first", MovementState{{0, 0, 0}, {}, 0, true, true, false, false}, {1, 0, 0}, false},
        {"second", MovementState{{3, 0, 0}, {}, 0, true, true, false, false}, {0, 0, 0}, false}};
    double observed_by_second = -1.0;
    const auto results = advance_sequential(actors, 0.032,
        [&observed_by_second](const ActorStep &actor, const std::vector<ActorStep> &live, double) {
            MovementState next = actor.state;
            if (actor.id == "first") next.position.x = 1.0;
            else observed_by_second = live[0].state.position.x;
            return ActorStepResult{true, {}, next};
        });
    assert(results.size() == 2 && results[0].ok && results[1].ok);
    assert(near(actors[0].state.position.x, 1.0));
    assert(near(observed_by_second, 1.0));

    MovementState unchanged{{5, 6, 7}, {1, 2, 3}, 4, true, true, false, false};
    std::vector<ActorStep> rejected{{"rejected", unchanged, {2, 0, 0}, false}};
    const auto rejected_results = advance_sequential(rejected, 0.032,
        [](const ActorStep &, const std::vector<ActorStep> &, double) {
            return ActorStepResult{false, "unknown_world", {}};
        });
    assert(!rejected_results[0].ok);
    assert(rejected[0].state.position == unchanged.position);
    assert(rejected[0].state.velocity == unchanged.velocity);
    assert(rejected[0].state.vertical_velocity == unchanged.vertical_velocity);
    assert(rejected[0].state.grounded == unchanged.grounded);

    std::cout << "native runtime checks passed\n";
}
