#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/string.hpp>

namespace godot {

/** Parses verified interior scene text into reusable local convex hull points.
 *
 * The caller authenticates input text. This class does not open files, inspect
 * hashes/catalogs, instantiate scenes, transform hulls, or map parser errors
 * into product-specific policy errors. Returned points remain local-space
 * coordinates in the order emitted by Godot's RegEx parser.
 */
class OVPreparedHulls : public RefCounted {
    GDCLASS(OVPreparedHulls, RefCounted)

protected:
    static void _bind_methods();

public:
    /** Extracts matching ConvexPolygonShape3D point arrays from prepared text.
     *
     * Matches with fewer than four vertices or a non-triplet count are counted
     * and skipped, matching the source parser. Numeric strings use Godot's
     * permissive String::to_float conversion. A Collision node with unsupported
     * transform properties, or a subresource/reference count mismatch, returns
     * {ok=false,error=...}.
     *
     * @param verified_text Already verified text for one prepared interior.
     * @return {ok,hulls,shape_count,degenerate}, or {ok=false,error}.
     */
    static Dictionary parse(const String &verified_text);
};

} // namespace godot
