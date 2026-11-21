// Protects: the core post-solve step (static ground, rooted support, player
//   grounding, ceiling, vertical velocity) and the order it queries the world,
//   which the Godot movement adapter relies on.
// Truth: hand-derived from the rules in world_movement_step.gd / player_contacts.gd
//   as the adapter applied them: player box 0.42 x 1.8 x 0.42, ground probe
//   (0, -0.001, 0) accepted within 0.002, head probe (0, +0.001, 0) blocked when
//   it ends below y + 0.001 - 0.00001. Each expected value is worked in place.
#include "native_core/post_solve.hpp"

#include <cstdio>
#include <string>
#include <vector>

using namespace native_core;

namespace {
int failures = 0;
void expect(bool condition, const char *label) {
    if (!condition) { ++failures; std::fprintf(stderr, "FAILED %s\n", label); }
}

std::vector<std::string> calls;

/// A world whose ground probe reports the given grounded flag at the probed
/// position and whose head probe ends at `head_y` (blocked when below y + 0.001).
StaticQuery world(const std::string &name, bool grounded, double head_y, const std::string &error = {}) {
    return [=](Vec3 origin, Vec3 displacement, bool) {
        QueryResult result;
        result.error = error;
        result.ok = error.empty();
        if (displacement.y > 0.0) { calls.push_back(name + ":head"); result.position = {origin.x, head_y, origin.z}; return result; }
        calls.push_back(name + ":ground");
        result.position = origin; result.grounded = grounded;
        result.has_normal = grounded; result.normal = {0.0, 1.0, 0.0};
        return result;
    };
}

PostSolveActor actor(const std::string &id, Vec3 position, double requested_y, double actual_y, StaticQuery query) {
    PostSolveActor a;
    a.id = id; a.position = position; a.requested = {0.0, requested_y, 0.0}; a.actual = {0.0, actual_y, 0.0};
    a.query = std::move(query);
    return a;
}
}

int main() {
    // Landing: probe grounded at the same height, falling request (-3) clipped to 0.
    // 0 <= 0.002 apart and request <= 0 -> static ground; grounded; vertical 0.
    {
        calls.clear();
        const auto result = post_solve({actor("a", {0, 0.5, 0}, -3.0, 0.0, world("a", true, 0.5))});
        expect(result.ok, "landing ok");
        const auto &a = result.actors.at(0);
        expect(a.static_grounded && a.grounded && !a.player_grounded, "landing static ground");
        expect(a.vertical_velocity == 0.0 && !a.ceiling && !a.ascent_cancelled && a.support.empty(), "landing vertical zero");
        expect(a.has_normal && a.normal.y == 1.0, "landing normal passed through");
        expect(calls == std::vector<std::string>{"a:ground"}, "landing makes only the ground probe");
    }
    // Standing on another actor: B (listed first) is 1.8 above A and 0.1 off in x and z
    // (|1.8 - 0 - 1.8| = 0 <= 0.001; 0.1 < 0.42). A is on static ground, so it is rooted
    // and supports B. B falls at -1 (<= 0) so it is player grounded on "a"; vertical 0.
    // A has no rooted actor 1.8 under it, so it is static grounded only.
    {
        calls.clear();
        const auto result = post_solve({actor("b", {0.1, 1.8, 0.1}, -1.0, -1.0, world("b", false, 0)),
                                        actor("a", {0, 0, 0}, -1.0, 0.0, world("a", true, 0))});
        expect(result.ok, "stacked ok");
        const auto &b = result.actors.at(0), &a = result.actors.at(1);
        expect(b.player_grounded && b.grounded && !b.static_grounded && b.support == "a", "stacked actor supported by a");
        expect(b.vertical_velocity == 0.0, "stacked vertical zero");
        expect(a.static_grounded && !a.player_grounded && a.support.empty(), "ground actor not supported");
        expect((calls == std::vector<std::string>{"b:ground", "a:ground"}), "ground probes run in actor order");
    }
    // Same stack with nothing rooted: neither is on static ground, so neither supports
    // the other (support needs a rooted supporter); both keep their solver velocity.
    {
        const auto result = post_solve({actor("b", {0.1, 6.8, 0.1}, -1.0, -1.0, world("b", false, 0)),
                                        actor("a", {0, 5.0, 0}, -2.0, -2.0, world("a", false, 0))});
        const auto &b = result.actors.at(0), &a = result.actors.at(1);
        expect(!b.player_grounded && !a.player_grounded && b.support.empty(), "airborne stack is not support");
        expect(b.vertical_velocity == -1.0 && a.vertical_velocity == -2.0, "airborne vertical keeps solver velocity");
    }
    // Ceiling: request +4 cut to 0.5. Head probe ends at y = 2.0 < 2 + 0.001 - 0.00001 = 2.00099 -> ceiling;
    // vertical 0 though the solver kept 0.5.
    // A head probe ending 2.000995 (above 2.00099) with a reduced rise (4 -> 1) is not a ceiling; vertical keeps 1.
    {
        calls.clear();
        const auto result = post_solve({actor("a", {0, 2, 0}, 4.0, 0.5, world("a", false, 2.0)),
                                        actor("c", {9, 2, 9}, 4.0, 1.0, world("c", false, 2.000995))});
        expect(result.ok, "ceiling ok");
        const auto &a = result.actors.at(0), &c = result.actors.at(1);
        expect(a.ascent_cancelled && a.ceiling && a.vertical_velocity == 0.0, "blocked head is a ceiling");
        expect(c.ascent_cancelled && !c.ceiling && c.vertical_velocity == 1.0, "clear head is no ceiling");
        expect((calls == std::vector<std::string>{"a:ground", "c:ground", "a:head", "c:head"}), "all ground probes, then head probes");
    }
    // Rising off a supporter: B above rooted A moves up (+1, requested +1): a support exists
    // but B is not player grounded, so it keeps vertical 1.
    {
        const auto result = post_solve({actor("b", {0.1, 1.8, 0.1}, 1.0, 1.0, world("b", false, 0)),
                                        actor("a", {0, 0, 0}, -1.0, 0.0, world("a", true, 0))});
        const auto &b = result.actors.at(0);
        expect(b.support == "a" && !b.player_grounded && b.vertical_velocity == 1.0, "rising actor is not grounded by its support");
    }
    // Ceiling from an actor standing on this one: D rests 1.8 above E; D's rise was blocked
    // by the solver, E is rooted by static ground... D is the one that stands, so E gets the ceiling.
    {
        const auto result = post_solve({actor("e", {0, 0, 0}, 2.0, 0.0, world("e", true, 0.001)),
                                        actor("d", {0, 1.8, 0}, -1.0, -1.0, world("d", false, 0))});
        const auto &e = result.actors.at(0);
        expect(e.ascent_cancelled && e.ceiling && e.vertical_velocity == 0.0, "actor standing on the rising one is a ceiling");
    }
    // A failed probe (not a static collision) fails the step and names the actor; a static
    // collision rejection on the ground probe means no ground and no failure.
    {
        const auto failed = post_solve({actor("a", {0, 1, 0}, -1, -1, world("a", false, 0)),
                                        actor("b", {5, 1, 5}, -1, -1, world("b", false, 0, "bad"))});
        expect(!failed.ok && failed.error == "bad" && failed.failed_actor == 1, "probe failure names the actor");
        const auto collided = post_solve({actor("a", {0, 1, 0}, -1, -1, world("a", false, 0, "static_object_collision"))});
        expect(collided.ok && !collided.actors.at(0).static_grounded, "static collision on the probe is not a failure");
    }
    if (failures) return 1;
    std::puts("post_solve_test ok");
    return 0;
}
