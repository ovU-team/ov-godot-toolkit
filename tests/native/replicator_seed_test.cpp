// The scene reader's replicator seed.
//
// Protects: parse_replicator_seed keeps a 9-digit seed exact; read through float32 it would change, and fxShapeReplicator::CreateShapes (0x4d1c60) would place different shapes.
// Truth:    the decimal digits of two seeds of the shipped missions, 686121918 and 33034551; float32 has 24 mantissa bits, so 686121918 (above 2^24 = 16777216, spacing 64 at that size)
//           is nearest to 686121920, which is 686121918 rounded to a multiple of 64 (686121920 = 64 * 10720655); 33034551 lies between 2^24 and 2^25 where float32 spacing is 2, so an odd seed is not representable and becomes 33034552 (a tie, even mantissa wins; also seen from a float32 cast).
#include "replicator_seed.hpp"

#include <cstdio>

static int failures = 0;
#define CHECK(cond, ...) do { if (!(cond)) { ++failures; std::printf("FAIL %s:%d ", __FILE__, __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); } } while (0)

int main() {
    CHECK(parse_replicator_seed("686121918") == 686121918, "seed 686121918 read as %d", parse_replicator_seed("686121918"));
    CHECK(parse_replicator_seed("33034551") == 33034551, "seed 33034551 read as %d", parse_replicator_seed("33034551"));
    CHECK(parse_replicator_seed("-5") == -5, "negative seed");
    std::printf(failures ? "FAILED\n" : "all replicator seed checks passed\n");
    return failures ? 1 : 0;
}
