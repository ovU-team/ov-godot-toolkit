// The replicator creation order of the scene reader.
//
// Protects: replication_order defaults to first-to-last when OV_REPL_ORDER is unset, as the original walks fxReplicatorSet; reverse and server_first stay selectable as diagnostics.
// Truth:    StartClientReplication (0x4d2550) walks the set with iterator 0x689370 (pushes the first member) and 0x688870 (advances by 4) in the loop 0x4d25b0, so member k is created
//           before member k + 1; the expected lists below are written out by hand for four replicators.
#include "replicator_order.hpp"

#include <cstdio>

static int failures = 0;
#define CHECK(cond, ...) do { if (!(cond)) { ++failures; std::printf("FAIL %s:%d ", __FILE__, __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); } } while (0)

int main() {
    const std::vector<bool> flags = {false, true, false, true};
    CHECK((replication_order(4, nullptr, flags) == std::vector<int>{0, 1, 2, 3}), "unset must walk first to last");
    CHECK((replication_order(4, "forward", flags) == std::vector<int>{0, 1, 2, 3}), "forward");
    CHECK((replication_order(4, "reverse", flags) == std::vector<int>{3, 2, 1, 0}), "reverse");
    CHECK((replication_order(4, "server_first", flags) == std::vector<int>{1, 3, 2, 0}), "server_first");
    CHECK(replication_order(0, nullptr, {}).empty(), "empty scene");
    std::printf(failures ? "FAILED\n" : "all replicator order checks passed\n");
    return failures ? 1 : 0;
}
