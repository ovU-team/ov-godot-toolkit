#include "prepared_hulls.hpp"

#include <godot_cpp/classes/reg_ex.hpp>
#include <godot_cpp/classes/reg_ex_match.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/packed_string_array.hpp>
#include <godot_cpp/variant/packed_vector3_array.hpp>
#include <godot_cpp/variant/typed_array.hpp>
#include <godot_cpp/variant/vector3.hpp>

namespace godot {
namespace {
Dictionary parse_error(const String &code) {
    Dictionary result;
    result["ok"] = false;
    result["error"] = code;
    return result;
}
} // namespace

void OVPreparedHulls::_bind_methods() {
    ClassDB::bind_static_method("OVPreparedHulls", D_METHOD("parse", "verified_text"), &OVPreparedHulls::parse);
}

Dictionary OVPreparedHulls::parse(const String &verified_text) {
    const int64_t collision_at = verified_text.find("[node name=\"Collision\" type=\"StaticBody3D\" parent=\".\"]");
    if (collision_at >= 0) {
        const String tail = verified_text.substr(collision_at);
        const char *transform_keywords[] = {"\ntransform =", "\nposition =", "\nrotation =", "\nquaternion =", "\nscale ="};
        for (const char *keyword : transform_keywords) {
            if (tail.contains(String(keyword))) return parse_error("transform_unsupported");
        }
    }

    Ref<RegEx> regex = RegEx::create_from_string(R"re(\[sub_resource type="ConvexPolygonShape3D" id="([^"]+)"\]\s*points = PackedVector3Array\(([^)]*)\))re", false);
    if (regex.is_null()) return parse_error("invalid_pattern");

    TypedArray<RegExMatch> matches = regex->search_all(verified_text);
    Array hulls;
    int64_t shape_count = 0;
    int64_t degenerate = 0;
    for (int64_t match_index = 0; match_index < matches.size(); ++match_index) {
        Ref<RegExMatch> match = matches[match_index];
        if (match.is_null()) continue;
        ++shape_count;
        const PackedStringArray values = match->get_string(2).split(",", false);
        if (values.size() % 3 != 0 || values.size() < 12) {
            ++degenerate;
            continue;
        }
        PackedVector3Array points;
        for (int64_t i = 0; i < values.size(); i += 3) {
            points.push_back(Vector3(values[i].to_float(), values[i + 1].to_float(), values[i + 2].to_float()));
        }
        Dictionary hull;
        hull["points"] = points;
        hulls.push_back(hull);
    }

    if (verified_text.count("shape = SubResource(\"") != shape_count) return parse_error("count_mismatch");
    Dictionary result;
    result["ok"] = true;
    result["hulls"] = hulls;
    result["shape_count"] = shape_count;
    result["degenerate"] = degenerate;
    return result;
}

} // namespace godot
