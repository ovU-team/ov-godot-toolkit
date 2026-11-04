#include "password_kdf.hpp"

#include <godot_cpp/classes/crypto.hpp>
#include <godot_cpp/classes/hashing_context.hpp>
#include <godot_cpp/core/class_db.hpp>

#include <algorithm>

namespace godot {

void OVPasswordKDF::_bind_methods() {
    ClassDB::bind_static_method("OVPasswordKDF",
        D_METHOD("pbkdf2_sha256", "password", "salt", "iterations", "output_bytes"),
        &OVPasswordKDF::pbkdf2_sha256);
}

PackedByteArray OVPasswordKDF::pbkdf2_sha256(const PackedByteArray &password,
        const PackedByteArray &salt, int64_t iterations, int64_t output_bytes) {
    if (password.is_empty() || iterations < 1 || iterations > 300000 || output_bytes < 1 || output_bytes > 8160) return {};
    Ref<Crypto> crypto;
    crypto.instantiate();
    PackedByteArray result;
    result.resize(output_bytes);
    int64_t offset = 0;
    for (int64_t block = 1; offset < output_bytes; ++block) {
        PackedByteArray message = salt.duplicate();
        message.append(0);
        message.append(0);
        message.append(0);
        message.append(static_cast<uint8_t>(block));
        PackedByteArray u = crypto->hmac_digest(HashingContext::HASH_SHA256, password, message);
        if (u.size() != 32) return {};
        PackedByteArray accumulator = u.duplicate();
        for (int64_t round = 1; round < iterations; ++round) {
            u = crypto->hmac_digest(HashingContext::HASH_SHA256, password, u);
            if (u.size() != 32) return {};
            uint8_t *target = accumulator.ptrw();
            const uint8_t *bytes = u.ptr();
            for (int64_t i = 0; i < 32; ++i) target[i] ^= bytes[i];
        }
        const int64_t count = std::min<int64_t>(32, output_bytes - offset);
        std::copy_n(accumulator.ptr(), count, result.ptrw() + offset);
        offset += count;
    }
    return result;
}

} // namespace godot
