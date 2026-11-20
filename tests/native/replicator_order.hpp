// The order in which the scene reader creates its replicators (terrain_object_shadow_compare).
#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdlib>
#include <string>
#include <vector>

/**
 * @brief The order in which replicators are created: the order of the client's replicator set.
 * @param count the number of REPL lines of the scene, in scene (mission file) order
 * @param mode OV_REPL_ORDER, or null when unset. Null and "ghost" (the default) give the client set order from the server's ghost-always send order: the server queues
 *        the always-in-scope objects last to first (activateGhosting 0x5e7c30 / 0x5e6010), the client registers them in arrival order (0x5e7e70 -> 0x4d2460), so the set holds the
 *        shape replicators in reverse file order, and StartClientReplication (0x4d2550: iterator 0x689370 pushes the first member, 0x688870 advances by 4, loop 0x4d25b0) walks it first to last.
 *        Diagnostics with no basis in the original: "file" or "forward" (file order, the earlier default), "reverse" (same list as "ghost", spelled as a plain reversal),
 *        "server_first" (Interactions 1 in order, then the rest reversed) and "list:i,j,k" (exactly these scene indices, a permutation of 0..count-1; anything else yields an empty order).
 * @param server_side per replicator, true when its Interactions field is 1; read only by "server_first"
 * @return indices into the scene's replicators in creation order; O(count)
 */
inline std::vector<int> replication_order(std::size_t count, const char *mode, const std::vector<bool> &server_side) {
    std::vector<int> order;
    for (std::size_t i = 0; i < count; ++i) order.push_back(static_cast<int>(i));
    const std::string m = mode ? mode : "ghost";
    if (m == "file" || m == "forward") {
        return order;
    }
    if (m.rfind("list:", 0) == 0) {
        std::vector<int> listed;
        std::vector<bool> seen(count, false);
        const char *p = m.c_str() + 5;
        while (*p) {
            char *end = nullptr;
            const long v = std::strtol(p, &end, 10);
            if (end == p || v < 0 || static_cast<std::size_t>(v) >= count || seen[static_cast<std::size_t>(v)]) return {};
            seen[static_cast<std::size_t>(v)] = true;
            listed.push_back(static_cast<int>(v));
            p = (*end == ',') ? end + 1 : end;
        }
        return listed.size() == count ? listed : std::vector<int>{};
    }
    if (m == "ghost" || m == "reverse") {
        std::reverse(order.begin(), order.end());
    } else if (m == "server_first") {
        std::stable_partition(order.begin(), order.end(), [&](int i) { return server_side[static_cast<std::size_t>(i)]; });
        const auto first_client = std::find_if(order.begin(), order.end(), [&](int i) { return !server_side[static_cast<std::size_t>(i)]; });
        std::reverse(first_client, order.end());
    }
    return order;
}
