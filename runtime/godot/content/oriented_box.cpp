#include "oriented_box.hpp"

#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/basis.hpp>
#include <godot_cpp/variant/packed_string_array.hpp>
#include <godot_cpp/variant/quaternion.hpp>

#include <cmath>
#include <initializer_list>
#include <utility>

namespace godot {
namespace {
constexpr double FRAME_TOLERANCE = 0.0001;

Dictionary invalid_result() {
    Dictionary result;
    result["ok"] = false;
    result["error"] = "invalid_oriented_box";
    return result;
}

Dictionary make_result(std::initializer_list<std::pair<String, Variant>> entries) {
    Dictionary result;
    for (const auto &entry : entries) result[entry.first] = entry.second;
    return result;
}

bool finite_number(const Variant &value) {
    return (value.get_type() == Variant::INT || value.get_type() == Variant::FLOAT) && std::isfinite(static_cast<double>(value));
}

bool finite_array3(const Variant &value) {
    if (value.get_type() != Variant::ARRAY) return false;
    const Array array = value;
    if (array.size() != 3) return false;
    for (int64_t i = 0; i < 3; ++i) if (!finite_number(array[i])) return false;
    return true;
}

bool finite_array4(const Variant &value) {
    if (value.get_type() != Variant::ARRAY) return false;
    const Array array = value;
    if (array.size() != 4) return false;
    for (int64_t i = 0; i < 4; ++i) if (!finite_number(array[i])) return false;
    return true;
}

Vector3 array_to_vec3(const Array &value) {
    return Vector3(static_cast<double>(value[0]), static_cast<double>(value[1]), static_cast<double>(value[2]));
}

bool finite_vector(const Vector3 &value) {
    return std::isfinite(value.x) && std::isfinite(value.y) && std::isfinite(value.z);
}

bool rotation_valid(const Basis &value) {
    return std::isfinite(value.determinant()) && std::abs(value.determinant() - 1.0) <= FRAME_TOLERANCE &&
        std::abs(value.get_column(0).length_squared() - 1.0) <= FRAME_TOLERANCE &&
        std::abs(value.get_column(1).length_squared() - 1.0) <= FRAME_TOLERANCE &&
        std::abs(value.get_column(2).length_squared() - 1.0) <= FRAME_TOLERANCE &&
        std::abs(value.get_column(0).dot(value.get_column(1))) <= FRAME_TOLERANCE &&
        std::abs(value.get_column(0).dot(value.get_column(2))) <= FRAME_TOLERANCE &&
        std::abs(value.get_column(1).dot(value.get_column(2))) <= FRAME_TOLERANCE;
}

bool interval_edge(const Variant &value) {
    return value.get_type() == Variant::STRING && (String(value) == "open" || String(value) == "closed");
}
} // namespace

void OVOrientedBoxQueries::_bind_methods() {
    ClassDB::bind_static_method("OVOrientedBoxQueries", D_METHOD("parse", "box"), &OVOrientedBoxQueries::parse);
    ClassDB::bind_static_method("OVOrientedBoxQueries", D_METHOD("contains", "parsed", "point", "epsilon"), &OVOrientedBoxQueries::contains, DEFVAL(0.0001));
}

Dictionary OVOrientedBoxQueries::parse(const Dictionary &box) {
    if (String(box.get("space", String("godot_world"))) != "godot_world" ||
            !finite_array3(box.get("center", Variant())) || !finite_array3(box.get("half_extents", Variant()))) return invalid_result();
    const Vector3 center = array_to_vec3(box["center"]);
    const Vector3 half = array_to_vec3(box["half_extents"]);
    if (!finite_vector(center) || !finite_vector(half) || half.x <= 0.0 || half.y <= 0.0 || half.z <= 0.0) return invalid_result();

    Array frames;
    for (const String field : {String("basis_columns"), String("basis_rows"), String("basis")}) {
        if (!box.has(field)) continue;
        const Variant raw = box[field];
        if (raw.get_type() != Variant::ARRAY) return invalid_result();
        const Array vectors = raw;
        if (vectors.size() != 3 || !finite_array3(vectors[0]) || !finite_array3(vectors[1]) || !finite_array3(vectors[2])) return invalid_result();
        Basis candidate(array_to_vec3(vectors[0]), array_to_vec3(vectors[1]), array_to_vec3(vectors[2]));
        if (field == "basis_rows") candidate = candidate.transposed();
        if (!rotation_valid(candidate)) return invalid_result();
        frames.push_back(candidate);
    }
    for (const String field : {String("quaternion_xyzw"), String("quaternion")}) {
        if (!box.has(field)) continue;
        const Variant raw = box[field];
        if (!finite_array4(raw)) return invalid_result();
        const Array values = raw;
        const Quaternion quaternion(static_cast<double>(values[0]), static_cast<double>(values[1]), static_cast<double>(values[2]), static_cast<double>(values[3]));
        if (!std::isfinite(quaternion.length_squared()) || std::abs(quaternion.length_squared() - 1.0) > FRAME_TOLERANCE) return invalid_result();
        frames.push_back(Basis(quaternion.normalized()));
    }
    if (box.has("rotation")) {
        const Variant raw = box["rotation"];
        if (!finite_array4(raw)) return invalid_result();
        const Array values = raw;
        const Vector3 axis(static_cast<double>(values[0]), static_cast<double>(values[1]), static_cast<double>(values[2]));
        const double angle = static_cast<double>(values[3]);
        if (axis.length() > 1e-6) frames.push_back(Basis(axis.normalized(), angle));
        else if (std::abs(angle) <= 1e-6) frames.push_back(Basis());
        else return invalid_result();
    }
    if (frames.is_empty()) return invalid_result();

    const Basis basis = frames[0];
    for (int64_t i = 0; i < frames.size(); ++i) {
        const Basis frame = frames[i];
        if (!rotation_valid(frame) || frame.get_column(0).distance_to(basis.get_column(0)) > FRAME_TOLERANCE ||
                frame.get_column(1).distance_to(basis.get_column(1)) > FRAME_TOLERANCE ||
                frame.get_column(2).distance_to(basis.get_column(2)) > FRAME_TOLERANCE) return invalid_result();
    }

    Dictionary result = make_result({{"ok", true}, {"error", String()},
        {"inverse", Transform3D(basis, center).affine_inverse()}, {"half_extents", half}});
    const bool canonical = box.has("quaternion_xyzw") || box.has("basis_columns") || box.has("basis_rows");
    if (canonical || box.has("containment")) {
        const Variant raw_containment = box.get("containment", Variant());
        if (raw_containment.get_type() != Variant::DICTIONARY) return invalid_result();
        const Dictionary containment = raw_containment;
        const Variant raw_intervals = containment.get("godot_local_intervals", Variant());
        if (raw_intervals.get_type() != Variant::ARRAY) return invalid_result();
        const Array intervals = raw_intervals;
        if (intervals.size() != 3) return invalid_result();
        for (int64_t axis = 0; axis < 3; ++axis) {
            if (intervals[axis].get_type() != Variant::ARRAY) return invalid_result();
            const Array row = intervals[axis];
            const Array half_array = box["half_extents"];
            if (row.size() != 4 || !interval_edge(row[0]) || !interval_edge(row[3]) || !finite_number(row[1]) || !finite_number(row[2])) return invalid_result();
            const double lower = static_cast<double>(row[1]);
            const double upper = static_cast<double>(row[2]);
            if (lower >= upper || lower != -static_cast<double>(half_array[axis]) || upper != static_cast<double>(half_array[axis])) return invalid_result();
        }
        result["intervals"] = intervals;
    }
    return result;
}

bool OVOrientedBoxQueries::contains(const Dictionary &parsed, const Vector3 &point, double epsilon) {
    if (!bool(parsed.get("ok", false)) || !finite_vector(point)) return false;
    const Variant raw_inverse = parsed.get("inverse", Variant());
    const Variant raw_half = parsed.get("half_extents", Variant());
    if (raw_inverse.get_type() != Variant::TRANSFORM3D || raw_half.get_type() != Variant::VECTOR3) return false;
    const Vector3 local = static_cast<Transform3D>(raw_inverse).xform(point);
    if (parsed.has("intervals")) {
        const Variant raw_intervals = parsed["intervals"];
        if (raw_intervals.get_type() != Variant::ARRAY) return false;
        const Array intervals = raw_intervals;
        if (intervals.size() != 3) return false;
        for (int64_t axis = 0; axis < 3; ++axis) {
            if (intervals[axis].get_type() != Variant::ARRAY) return false;
            const Array row = intervals[axis];
            if (row.size() != 4) return false;
            const double coordinate = local[axis];
            const double lower = static_cast<double>(row[1]);
            const double upper = static_cast<double>(row[2]);
            if (coordinate < lower || coordinate > upper || (coordinate == lower && String(row[0]) == "open") || (coordinate == upper && String(row[3]) == "open")) return false;
        }
        return true;
    }
    const Vector3 half = parsed["half_extents"];
    return !(std::abs(local.x) > half.x + epsilon || std::abs(local.y) > half.y + epsilon || std::abs(local.z) > half.z + epsilon);
}

} // namespace godot
