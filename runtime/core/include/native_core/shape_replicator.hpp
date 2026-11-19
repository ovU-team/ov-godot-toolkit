#pragma once

#include <cstdint>

namespace native_core {

/// The random generator an fxShapeReplicator places its shapes with: the Park-Miller "minimal standard" generator
/// MRandomLCG of the 2015 client, a multiplier of 16807 modulo 2^31 - 1 (Windows 0x5b0a50 draws; 0x5b0a40 sets the seed;
/// its vftable at 0x7c60b0 holds setSeed, randI 0x5b0a50, randF 0x466500 in that order, and the replicator's constructor 0x4d2660
/// builds it with 0x5b0b40).
///
/// The seed is taken as given, with no check: CreateShapes (0x4d1c60) calls slot 0 with the object's Seed field before
/// the first shape, so the same Seed always gives the same shapes.
///
/// Cost: O(1) time and memory per draw, one integer division pair per draw above the seed 127773.
class ReplicatorRandom {
public:
    /// 0x5b0a40: store the seed unchanged. A seed of 0 or below 0 is not corrected (the sequence of 0 stays 0).
    void set_seed(std::int32_t seed) { seed_ = seed; }

    /// 0x5b0a50: the next seed, which is also the value drawn. For a seed below 0x1f31e the product is reduced directly;
    /// otherwise by the original's split (seed % 127773) * 16807 - (seed / 127773) * 2836, plus 0x7fffffff when that is not
    /// positive (Schrage's method). Signed 32-bit arithmetic, truncating division as the compiled code does.
    std::int32_t rand_int();

    /// 0x466500: rand_int() times 2^-31 (the double at 0x75ce00), converted to a double: a value in (0, 1).
    double rand_float() { return static_cast<double>(rand_int()) * 4.656612873077393e-10; }

    /// 0x405fa0: rand_float() * (max - min) + min, evaluated in extended precision and rounded once to a float, as the
    /// compiled code leaves it on the x87 stack until the store.
    float rand_range(float minimum, float maximum);

private:
    std::int32_t seed_ = 0;
};

}  // namespace native_core
