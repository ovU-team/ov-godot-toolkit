// The replicator's random generator against the published Park-Miller sequence and hand-derived values.
//
// Protects: MRandomLCG (Windows 0x5b0a50 draw, 0x5b0a40 set seed, 0x466500 randF with the 2^-31 of the double at 0x75ce00, 0x405fa0 range):
//           the multiplier 16807, the modulus 2^31 - 1, the split taken from the seed 0x1f31e up, and the scaling.
// Truth:    the published check of the minimal standard generator (Park and Miller, 1988): from the seed 1 the 10000th value is 1043618065,
//           and the first values are 16807, 282475249, 1622650073, 984943658, 1144108930; the split branch is compared with the plain product
//           reduced in 64 bits at its boundary seeds; randF and the range are worked by hand (16807 / 2^31).
#include "native_core/shape_replicator.hpp"

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <initializer_list>

using namespace native_core;

static int failures = 0;
#define CHECK(cond, ...) do { if (!(cond)) { ++failures; std::printf("FAIL %s:%d ", __FILE__, __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); } } while (0)

int main() {
    ReplicatorRandom r;
    r.set_seed(1);
    const std::int32_t first[5] = {16807, 282475249, 1622650073, 984943658, 1144108930};
    for (int i = 0; i < 5; ++i) {
        const std::int32_t v = r.rand_int();
        CHECK(v == first[i], "draw %d is %d, expected %d", i + 1, v, first[i]);
    }
    r.set_seed(1);
    std::int32_t v = 0;
    for (int i = 0; i < 10000; ++i) v = r.rand_int();
    CHECK(v == 1043618065, "10000th draw is %d, expected 1043618065", v);

    // The split branch (seeds from 0x1f31e) equals the plain product reduced modulo 2^31 - 1 in 64 bits, at its boundaries.
    for (std::int32_t seed : {0x1f31d, 0x1f31e, 0x1f31f, 0x3e63b, 0x3e63c, 0x7ffffffe, 0x40000000, 686121918}) {
        r.set_seed(seed);
        const std::int64_t want = static_cast<std::int64_t>(seed) * 16807 % 0x7fffffff;
        CHECK(r.rand_int() == want, "seed %d gives a different draw than %lld", seed, static_cast<long long>(want));
    }

    // randF: 16807 * 2^-31 = 7.826369259425611e-6; the second value 282475249 * 2^-31 = 0.13153778814...
    r.set_seed(1);
    CHECK(std::fabs(r.rand_float() - 16807.0 / 2147483648.0) < 1e-18, "randF of the first draw");
    CHECK(std::fabs(r.rand_float() - 282475249.0 / 2147483648.0) < 1e-15, "randF of the second draw");
    // rand_range(2, 3) with the first draw: 2 + 16807 / 2^31 as a float.
    r.set_seed(1);
    const float ranged = r.rand_range(2.0f, 3.0f);
    CHECK(ranged == static_cast<float>(2.0 + 16807.0 / 2147483648.0), "rand_range gave %.9g", ranged);
    // The generator keeps the seed unchanged: a seed of 0 stays 0 (0x5b0a50 does not correct it).
    r.set_seed(0);
    CHECK(r.rand_int() == 0 && r.rand_int() == 0, "a zero seed must stay zero");

    if (failures) { std::printf("%d failure(s)\n", failures); return 1; }
    std::printf("shape_replicator_test: ok\n");
    return 0;
}
