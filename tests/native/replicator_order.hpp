// The order in which the scene reader creates its replicators (terrain_object_shadow_compare).
#pragma once

#include <algorithm>
#include <cstddef>
#include <string>
#include <vector>

/**
 * @brief The order in which replicators are created.
 * @param count the number of REPL lines of the scene, in scene (set) order
 * @param mode OV_REPL_ORDER, or null when unset. Null and "forward" give first to last, as the original walks fxReplicatorSet
 *        (StartClientReplication 0x4d2550: iterator 0x689370 pushes the first member, 0x688870 advances by 4, loop 0x4d25b0).
 *        "reverse" (last to first) and "server_first" (Interactions 1 in order, then the rest reversed) are diagnostics with no basis in the original.
 * @param server_side per replicator, true when its Interactions field is 1; read only by "server_first"
 * @return indices into the scene's replicators in creation order; O(count)
 */
inline std::vector<int> replication_order(std::size_t count, const char *mode, const std::vector<bool> &server_side) {
    std::vector<int> order;
    for (std::size_t i = 0; i < count; ++i) order.push_back(static_cast<int>(i));
    const std::string m = mode ? mode : "forward";
    if (m == "reverse") {
        std::reverse(order.begin(), order.end());
    } else if (m == "server_first") {
        std::stable_partition(order.begin(), order.end(), [&](int i) { return server_side[static_cast<std::size_t>(i)]; });
        const auto first_client = std::find_if(order.begin(), order.end(), [&](int i) { return !server_side[static_cast<std::size_t>(i)]; });
        std::reverse(first_client, order.end());
    }
    return order;
}
