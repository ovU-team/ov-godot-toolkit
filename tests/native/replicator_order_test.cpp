// The replicator creation order of the scene reader.
//
// Protects: replication_order defaults to the client's set order from the server's ghost-always send order (reverse mission-file order, walked first to last), not file order;
//           file order, reverse, server_first and explicit lists stay selectable as diagnostics.
// Truth:    the server queues always-in-scope objects last to first (activateGhosting 0x5e7c30 / 0x5e6010) and the client registers them in arrival order (0x5e7e70 -> 0x4d2460), so the
//           set holds them in reverse file order; StartClientReplication (0x4d2550) walks it first to last (iterator 0x689370 pushes the first member, 0x688870 advances by 4, loop 0x4d25b0).
//           For four replicators in file order 0..3 the creation order is therefore 3, 2, 1, 0; the lists below are written out by hand.
#include "replicator_order.hpp"

#include <cstdio>

static int failures = 0;
#define CHECK(cond, ...) do { if (!(cond)) { ++failures; std::printf("FAIL %s:%d ", __FILE__, __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); } } while (0)

int main() {
    const std::vector<bool> flags = {false, true, false, true};
    CHECK((replication_order(4, nullptr, flags) == std::vector<int>{3, 2, 1, 0}), "unset must give the ghost order (reverse file order)");
    CHECK((replication_order(4, "ghost", flags) == std::vector<int>{3, 2, 1, 0}), "ghost");
    CHECK((replication_order(4, "file", flags) == std::vector<int>{0, 1, 2, 3}), "file");
    CHECK((replication_order(4, "forward", flags) == std::vector<int>{0, 1, 2, 3}), "forward");
    CHECK((replication_order(4, "reverse", flags) == std::vector<int>{3, 2, 1, 0}), "reverse");
    CHECK((replication_order(4, "server_first", flags) == std::vector<int>{1, 3, 2, 0}), "server_first");
    CHECK((replication_order(3, "list:1,2,0", {}) == std::vector<int>{1, 2, 0}), "list");
    CHECK(replication_order(3, "list:1,1,0", {}).empty(), "list with a repeat is refused");
    CHECK(replication_order(3, "list:0,1", {}).empty(), "list with a missing index is refused");
    CHECK(replication_order(0, nullptr, {}).empty(), "empty scene");
    std::printf(failures ? "FAILED\n" : "all replicator order checks passed\n");
    return failures ? 1 : 0;
}
