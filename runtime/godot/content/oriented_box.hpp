#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/transform3d.hpp>
#include <godot_cpp/variant/vector3.hpp>

namespace godot {

/**
 * Parses the reusable frame and containment metadata used by oriented bounds.
 *
 * This class deliberately does not decide whether an area is authorized, owns
 * a point, or has a verified status; those remain product policy. Parsed
 * transforms map world points into the box's local frame. Canonical interval
 * bounds preserve their explicit open or closed faces, while legacy boxes use
 * the caller-provided tolerance in contains().
 */
class OVOrientedBoxQueries : public RefCounted {
    GDCLASS(OVOrientedBoxQueries, RefCounted)

protected:
    static void _bind_methods();

public:
    /**
     * Validates supported frame encodings and optional canonical intervals.
     *
     * @param box Dictionary containing center, half_extents, and at least one
     *             valid frame representation.
     * @return {ok, error, inverse, half_extents, intervals?}; invalid metadata
     *         returns {ok=false, error="invalid_oriented_box"}.
     */
    static Dictionary parse(const Dictionary &box);

    /**
     * Tests a world-space point against a successfully parsed box.
     *
     * Canonical intervals are exact and ignore epsilon; legacy half extents
     * include epsilon on each face. Non-finite points and invalid parse results
     * are always outside.
     */
    static bool contains(const Dictionary &parsed, const Vector3 &point, double epsilon = 0.0001);
};

} // namespace godot
