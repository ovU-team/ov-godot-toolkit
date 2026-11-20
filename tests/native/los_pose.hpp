// Animated line-of-sight meshes for the replicator placement rays of tests/native/terrain_object_shadow_compare.cpp.
#pragma once

#include "native_core/terrain_los_hull.hpp"

#include <array>
#include <cmath>
#include <cstdint>
#include <istream>
#include <sstream>
#include <string>
#include <vector>

/**
 * @brief The "root" sequence of a static shape, as the translation of one line-of-sight mesh (a LANIM block of the scene file written by
 *        tools/lighting/export_shadow_scene.py root_translation_deltas).
 *
 * Original: a ghost TSStatic whose shape has a sequence named "root" starts it at a random position in [0, 1) (TSStatic::onAdd 0x4c18d0, thread
 * 0x6335e0 / 0x633720, position = the global random 0x86c8a8 times 2^-31) and advances it every frame (0x4c1330 -> 0x4c0760). TSStatic::castRay (0x4c0d90)
 * poses the nodes (0x616a80) and moves the ray into each piece's node space (0x617260) before the hull test (0x6202b0), so a placement ray sees the
 * mesh in the pose of that moment.
 *
 * Recorded deviation (ovU-meta deviations/ "seeded animated-shape phase"): the original's start position comes from a random generator shared by the whole
 * session and the thread also advances in real time before placement, so it varies from run to run. Here the position of each placed shape is one
 * fixed value from los_phase (a seeded generator over the world name and the shape's identity) and the thread does not advance.
 *
 * Only translation is posed: `keys[k]` is the displacement in shape space (before the object's scale) of the mesh from its rest pose at keyframe k.
 */
struct LosAnimation {
    bool cyclic = true;
    double duration = 0.0;  ///< seconds of one cycle; unused by the pose, kept as the file records it
    std::vector<std::array<float, 3>> keys;
};

/**
 * @brief Reads the rest of a "LANIM shapeId meshIndex cyclic duration keys" scene line and its key lines.
 * @param header the line's stream, positioned after the word LANIM
 * @param f the scene stream, positioned after the header line; one "dx dy dz" line is read per key
 * @param shape,mesh receive the shape id and the mesh's index in that shape's LSHAPE list
 */
inline LosAnimation read_los_animation(std::istringstream &header, std::istream &f, int &shape, int &mesh) {
    int cyclic = 1, keys = 0;
    LosAnimation a;
    header >> shape >> mesh >> cyclic >> a.duration >> keys;
    a.cyclic = cyclic != 0;
    std::string line;
    for (int k = 0; k < keys && std::getline(f, line); ++k) {
        std::istringstream ks(line);
        std::array<float, 3> d{};
        ks >> d[0] >> d[1] >> d[2];
        a.keys.push_back(d);
    }
    return a;
}

/**
 * @brief The mesh displacement at a position of the sequence.
 * @param phase position in [0, 1] of the sequence (values outside are clamped)
 * @return the interpolated displacement; zero for an empty animation
 *
 * The position runs over the keyframes as keyframe = phase * (keys - 1) with linear interpolation between the two neighbours, which is how the
 * original selects keyframes for a cyclic sequence whose last key repeats its first. O(1).
 */
inline std::array<float, 3> los_pose_offset(const LosAnimation &animation, double phase) {
    std::array<float, 3> out = {0.0f, 0.0f, 0.0f};
    const std::size_t count = animation.keys.size();
    if (count == 0) return out;
    if (phase < 0.0) phase = 0.0;
    if (phase > 1.0) phase = 1.0;
    const double frame = phase * static_cast<double>(count - 1);
    const std::size_t k0 = static_cast<std::size_t>(frame);
    const std::size_t k1 = k0 + 1 < count ? k0 + 1 : count - 1;
    const double f = frame - static_cast<double>(k0);
    for (int i = 0; i < 3; ++i) out[i] = static_cast<float>(animation.keys[k0][i] * (1.0 - f) + animation.keys[k1][i] * f);
    return out;
}

/**
 * @brief Tests a placement segment against a line-of-sight hull posed by an animation.
 * @param ls,le segment ends in the shape's space (the object's inverse transform and scale already applied), as for los_hull_cast
 * @param animation the mesh's "root" sequence, or null for a mesh that stays at its rest pose
 * @param phase position of the sequence, in [0, 1)
 *
 * The hull is built from the rest-pose triangles; a mesh displaced by d is hit by the segment exactly where the rest hull is hit by the segment moved
 * by -d (the original moves the ray into the piece's node space, 0x617260). The hit time and normal are those of the moved segment. O(1) beyond the hull test.
 */
inline bool los_hull_cast_posed(const native_core::LosHull &hull, const LosAnimation *animation, double phase, const native_core::ShadowPoint &ls, const native_core::ShadowPoint &le,
                                native_core::LosHullHit &hit) {
    if (animation == nullptr || animation->keys.empty()) return native_core::los_hull_cast(hull, ls, le, hit);
    const std::array<float, 3> d = los_pose_offset(*animation, phase);
    native_core::ShadowPoint a = ls, b = le;
    a.x -= d[0]; a.y -= d[1]; a.z -= d[2];
    b.x -= d[0]; b.y -= d[1]; b.z -= d[2];
    return native_core::los_hull_cast(hull, a, b, hit);
}

/**
 * @brief The fixed start position of one placed or mission shape's "root" sequence.
 * @param world the mission's name (the scene's WORLD line)
 * @param kind 0 for a mission static, 1 for a replicated shape
 * @param first the static's index in the mission's caster order (kind 0), or the replicator's index in the scene file (kind 1)
 * @param second 0 for a static, or the shape's index within its replicator's placement order (kind 1)
 * @return a value in [0, 1) with 31 random bits, as the original scales its random integer by 2^-31
 *
 * Deterministic: FNV-1a over the world name, mixed with the identity by splitmix64; the same inputs give the same value on every run and platform.
 * Replaces the original's session-wide random generator (see LosAnimation for the recorded deviation).
 */
inline double los_phase(const std::string &world, int kind, int first, int second) {
    std::uint64_t h = 1469598103934665603ull;
    for (const unsigned char c : world) { h ^= c; h *= 1099511628211ull; }
    const auto mix = [](std::uint64_t x) {
        x += 0x9e3779b97f4a7c15ull;
        x = (x ^ (x >> 30)) * 0xbf58476d1ce4e5b9ull;
        x = (x ^ (x >> 27)) * 0x94d049bb133111ebull;
        return x ^ (x >> 31);
    };
    std::uint64_t s = mix(h ^ static_cast<std::uint64_t>(kind));
    s = mix(s ^ static_cast<std::uint64_t>(static_cast<std::uint32_t>(first)));
    s = mix(s ^ static_cast<std::uint64_t>(static_cast<std::uint32_t>(second)));
    return static_cast<double>(s >> 33) * (1.0 / 2147483648.0);
}
