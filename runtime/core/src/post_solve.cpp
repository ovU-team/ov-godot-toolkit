#include "native_core/post_solve.hpp"

#include <algorithm>
#include <cmath>

namespace native_core {
namespace {
constexpr double probe_step = 0.001;
constexpr double ground_tolerance = 0.002;

bool probe_failed(const QueryResult &probe) { return !probe.ok && probe.error != "static_object_collision"; }

std::vector<bool> rooted_states(const std::vector<PostSolveActor> &actors, const std::vector<bool> &static_ground) {
    const std::size_t count = actors.size();
    std::vector<bool> rooted = static_ground;
    for (std::size_t pass = 0; pass < count; ++pass) {
        const std::vector<bool> prior = rooted;
        for (std::size_t i = 0; i < count; ++i) {
            if (prior[i]) continue;
            std::vector<SupportCandidate> candidates;
            for (std::size_t j = 0; j < count; ++j)
                if (j != i && prior[j]) candidates.push_back({actors[j].id, actors[j].position});
            rooted[i] = !select_support(actors[i].position, candidates).empty();
        }
        if (rooted == prior) break;
    }
    return rooted;
}
}

PostSolveResult post_solve(const std::vector<PostSolveActor> &actors) {
    const std::size_t count = actors.size();
    PostSolveResult result;
    result.actors.resize(count);
    std::vector<bool> static_ground(count, false);
    for (std::size_t i = 0; i < count; ++i) {
        const PostSolveActor &actor = actors[i];
        const Vec3 displacement{0.0, -std::min(probe_step, std::max(0.0, actor.position.y)), 0.0};
        const QueryResult probe = actor.query(actor.position, displacement, false);
        if (probe_failed(probe)) { result.error = probe.error; result.failed_actor = i; return result; }
        static_ground[i] = probe.grounded && std::abs(probe.position.y - actor.position.y) <= ground_tolerance &&
                           (actor.requested.y <= 0.0 || actor.actual.y <= 0.0);
        PostSolveActorResult &out = result.actors[i];
        out.probe_end = actor.position + displacement;
        out.probe_hit = probe.position;
        out.has_normal = probe.has_normal;
        out.normal = probe.normal;
    }
    const std::vector<bool> rooted = rooted_states(actors, static_ground);
    for (std::size_t i = 0; i < count; ++i) {
        const PostSolveActor &actor = actors[i];
        PostSolveActorResult &out = result.actors[i];
        out.static_grounded = static_ground[i];
        std::vector<SupportCandidate> candidates;
        for (std::size_t j = 0; j < count; ++j)
            if (j != i && rooted[j]) candidates.push_back({actors[j].id, actors[j].position});
        out.support = select_support(actor.position, candidates, actor.prior_support);
        out.player_grounded = !out.support.empty() && actor.actual.y <= 0.0;
        out.grounded = out.static_grounded || out.player_grounded;
        out.ascent_cancelled = actor.ascent_blocked || (actor.requested.y > 0.0 && actor.actual.y < actor.requested.y);
        if (out.ascent_cancelled) {
            for (std::size_t j = 0; j < count; ++j) {
                if (j == i) continue;
                if (!select_support(actors[j].position, {{actor.id, actor.position}}).empty()) out.ceiling = true;
            }
            const QueryResult head = actor.query(actor.position, {0.0, probe_step, 0.0}, false);
            if (!head.ok) {
                if (head.error != "static_object_collision") { result.error = head.error; result.failed_actor = i; return result; }
                out.ceiling = true;
            } else {
                out.ceiling = out.ceiling || head.position.y < actor.position.y + probe_step - protocol::player_contact_epsilon;
            }
        }
        out.vertical_velocity = out.grounded || out.ceiling ? 0.0 : actor.actual.y;
    }
    result.ok = true;
    return result;
}

} // namespace native_core
