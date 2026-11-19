#include "native_core/shape_replicator.hpp"

namespace native_core {

std::int32_t ReplicatorRandom::rand_int() {
    std::int32_t s = seed_;
    if (s < 0x1f31e) {
        s = static_cast<std::int32_t>(static_cast<std::int32_t>(static_cast<std::uint32_t>(s) * 0x41a7u) % 0x7fffffff);
        // The product stays below 2^31 for every seed below 0x1f31e, so the unsigned multiply above is the signed one.
    } else {
        s = (s % 0x1f31d) * 0x41a7 + (s / 0x1f31d) * -0xb14;
        if (s < 1) s += 0x7fffffff;
    }
    seed_ = s;
    return s;
}

float ReplicatorRandom::rand_range(float minimum, float maximum) {
    const long double r = rand_float();
    return static_cast<float>(r * (static_cast<long double>(maximum) - minimum) + minimum);
}

}  // namespace native_core
