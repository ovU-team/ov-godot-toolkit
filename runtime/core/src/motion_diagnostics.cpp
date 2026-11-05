#include "native_core/motion_diagnostics.hpp"

namespace native_core {

ActorMotionDiagnostics &MotionDiagnostics::actor(const std::string &id) {
    for (auto &entry : actors)
        if (entry.first == id) return entry.second;
    return actors.emplace_back(id, ActorMotionDiagnostics{}).second;
}

PeerDiagnostics &PeerContextDiagnostics::peer(const std::string &id) {
    for (auto &entry : peers)
        if (entry.first == id) return entry.second;
    return peers.emplace_back(id, PeerDiagnostics{}).second;
}

} // namespace native_core
