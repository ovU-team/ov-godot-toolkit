// The seed field of a REPL line of the scene file (tools/lighting/export_shadow_scene.py replicator_line).
#pragma once

#include <cstdint>
#include <string>

/**
 * @brief Reads the Seed token of a REPL line as an exact 32-bit integer.
 * @param token the decimal token as the exporter wrote it
 * @return the seed; it must not pass through float32, whose 24-bit mantissa rounds 686121918 to 686121920
 */
inline std::int32_t parse_replicator_seed(const std::string &token) { return static_cast<std::int32_t>(std::stoll(token)); }
