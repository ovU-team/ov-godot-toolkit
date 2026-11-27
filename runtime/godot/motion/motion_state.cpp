#include "motion_state.hpp"
#include "motion_support.hpp"

#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/quaternion.hpp>
#include <godot_cpp/variant/utility_functions.hpp>

#include <cmath>

namespace godot {
namespace {
bool number(const Variant &value) {
    return value.get_type() == Variant::FLOAT || value.get_type() == Variant::INT;
}
bool finite_number(const Variant &value) {
    return number(value) && std::isfinite(static_cast<double>(value));
}
bool finite_vec(const Vector3 &value) { return value.is_finite(); }
bool finite_quat(const Quaternion &value) {
    return std::isfinite(value.x) && std::isfinite(value.y) &&
           std::isfinite(value.z) && std::isfinite(value.w);
}
}

void OVMotionState::_bind_methods() {
    ClassDB::bind_method(D_METHOD("snapshot"), &OVMotionState::snapshot);
    ClassDB::bind_method(D_METHOD("restore", "values"), &OVMotionState::restore);
    ClassDB::bind_method(D_METHOD("get_position"), &OVMotionState::get_position);
    ClassDB::bind_method(D_METHOD("set_position", "value"), &OVMotionState::set_position);
    ClassDB::bind_method(D_METHOD("get_velocity"), &OVMotionState::get_velocity);
    ClassDB::bind_method(D_METHOD("set_velocity", "value"), &OVMotionState::set_velocity);
    ClassDB::bind_method(D_METHOD("get_vertical_velocity"), &OVMotionState::get_vertical_velocity);
    ClassDB::bind_method(D_METHOD("set_vertical_velocity", "value"), &OVMotionState::set_vertical_velocity);
    ClassDB::bind_method(D_METHOD("is_grounded"), &OVMotionState::is_grounded);
    ClassDB::bind_method(D_METHOD("set_grounded", "value"), &OVMotionState::set_grounded);
    ClassDB::bind_method(D_METHOD("is_static_grounded"), &OVMotionState::is_static_grounded);
    ClassDB::bind_method(D_METHOD("set_static_grounded", "value"), &OVMotionState::set_static_grounded);
    ClassDB::bind_method(D_METHOD("is_player_grounded"), &OVMotionState::is_player_grounded);
    ClassDB::bind_method(D_METHOD("set_player_grounded", "value"), &OVMotionState::set_player_grounded);
    ClassDB::bind_method(D_METHOD("is_ceiling"), &OVMotionState::is_ceiling);
    ClassDB::bind_method(D_METHOD("set_ceiling", "value"), &OVMotionState::set_ceiling);
    ClassDB::bind_method(D_METHOD("get_contact_time"), &OVMotionState::get_contact_time);
    ClassDB::bind_method(D_METHOD("set_contact_time", "value"), &OVMotionState::set_contact_time);
    ClassDB::bind_method(D_METHOD("get_support_session_id"), &OVMotionState::get_support_session_id);
    ClassDB::bind_method(D_METHOD("set_support_session_id", "value"), &OVMotionState::set_support_session_id);
    ADD_PROPERTY(PropertyInfo(Variant::VECTOR3, "position"), "set_position", "get_position");
    ADD_PROPERTY(PropertyInfo(Variant::VECTOR3, "velocity"), "set_velocity", "get_velocity");
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "vertical_velocity"), "set_vertical_velocity", "get_vertical_velocity");
    ADD_PROPERTY(PropertyInfo(Variant::BOOL, "grounded"), "set_grounded", "is_grounded");
    ADD_PROPERTY(PropertyInfo(Variant::BOOL, "static_grounded"), "set_static_grounded", "is_static_grounded");
    ADD_PROPERTY(PropertyInfo(Variant::BOOL, "player_grounded"), "set_player_grounded", "is_player_grounded");
    ADD_PROPERTY(PropertyInfo(Variant::BOOL, "ceiling"), "set_ceiling", "is_ceiling");
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "contact_time"), "set_contact_time", "get_contact_time");
    ADD_PROPERTY(PropertyInfo(Variant::STRING, "support_session_id"), "set_support_session_id", "get_support_session_id");
    ClassDB::bind_method(D_METHOD("get_jump_delay"), &OVMotionState::get_jump_delay);
    ClassDB::bind_method(D_METHOD("set_jump_delay", "value"), &OVMotionState::set_jump_delay);
    ClassDB::bind_method(D_METHOD("get_jump_since_contact"), &OVMotionState::get_jump_since_contact);
    ClassDB::bind_method(D_METHOD("set_jump_since_contact", "value"), &OVMotionState::set_jump_since_contact);
    ClassDB::bind_method(D_METHOD("get_jump_presses"), &OVMotionState::get_jump_presses);
    ClassDB::bind_method(D_METHOD("set_jump_presses", "value"), &OVMotionState::set_jump_presses);
    ClassDB::bind_method(D_METHOD("get_jump_contact_timer"), &OVMotionState::get_jump_contact_timer);
    ClassDB::bind_method(D_METHOD("set_jump_contact_timer", "value"), &OVMotionState::set_jump_contact_timer);
    ADD_PROPERTY(PropertyInfo(Variant::INT, "jump_delay"), "set_jump_delay", "get_jump_delay");
    ADD_PROPERTY(PropertyInfo(Variant::INT, "jump_since_contact"), "set_jump_since_contact", "get_jump_since_contact");
    ADD_PROPERTY(PropertyInfo(Variant::INT, "jump_presses"), "set_jump_presses", "get_jump_presses");
    ADD_PROPERTY(PropertyInfo(Variant::INT, "jump_contact_timer"), "set_jump_contact_timer", "get_jump_contact_timer");
}
Dictionary OVMotionState::snapshot() const {
    Dictionary values;
    values["position"] = position; values["velocity"] = velocity;
    values["vertical_velocity"] = vertical_velocity; values["grounded"] = grounded;
    values["static_grounded"] = static_grounded; values["player_grounded"] = player_grounded;
    values["ceiling"] = ceiling; values["contact_time"] = contact_time;
    values["support_session_id"] = support_session_id;
    values["jump_delay"] = jump_delay; values["jump_since_contact"] = jump_since_contact;
    values["jump_presses"] = jump_presses; values["jump_contact_timer"] = jump_contact_timer;
    return values;
}
namespace {
constexpr const char *kJumpCounterFields[4] = {"jump_delay", "jump_since_contact", "jump_presses", "jump_contact_timer"};
/// A jump counter is a non-negative whole number of 32 ms ticks that fits the core's int (0..INT32_MAX).
/// The original's wire widths (7, 4 and 4 bits) are not applied here.
bool valid_jump_counter(const Variant &value) {
    return OVAuthoritativeCheckpoint::is_integer(value) && double(value) <= 2147483647.0;
}
} // namespace

Dictionary OVMotionState::restore(const Dictionary &v) {
    for (const char *field : {"position", "velocity", "vertical_velocity", "grounded", "static_grounded",
                              "player_grounded", "ceiling", "contact_time", "support_session_id"}) {
        if (!v.has(field)) {
            Dictionary error = motion_error("motion_snapshot_field_missing");
            error["field"] = String(field);
            return error;
        }
    }
    for (const char *field : kJumpCounterFields) {
        if (v.has(field) && !valid_jump_counter(v[field])) {
            Dictionary error = motion_error("motion_snapshot_field_invalid");
            error["field"] = String(field);
            return error;
        }
    }
    position = v["position"]; velocity = v["velocity"];
    vertical_velocity = v["vertical_velocity"]; grounded = v["grounded"];
    static_grounded = v["static_grounded"]; player_grounded = v["player_grounded"];
    ceiling = v["ceiling"]; contact_time = v["contact_time"];
    support_session_id = v["support_session_id"];
    jump_delay = int64_t(double(v.get("jump_delay", 0))); jump_since_contact = int64_t(double(v.get("jump_since_contact", int64_t(native_core::kJumpInitialSinceContact))));
    jump_presses = int64_t(double(v.get("jump_presses", 0))); jump_contact_timer = int64_t(double(v.get("jump_contact_timer", 0)));
    Dictionary ok; ok["ok"] = true; return ok;
}

void OVAuthoritativeCheckpoint::_bind_methods() {
    ClassDB::bind_static_method("OVAuthoritativeCheckpoint", D_METHOD("parse", "snapshot", "player", "template_checkpoint"), &OVAuthoritativeCheckpoint::parse);
    ClassDB::bind_static_method("OVAuthoritativeCheckpoint", D_METHOD("snapshot_identity_error", "snapshot"), &OVAuthoritativeCheckpoint::snapshot_identity_error);
    ClassDB::bind_static_method("OVAuthoritativeCheckpoint", D_METHOD("parse_vector3", "raw"), &OVAuthoritativeCheckpoint::parse_vector3);
    ClassDB::bind_static_method("OVAuthoritativeCheckpoint", D_METHOD("is_integer", "value"), &OVAuthoritativeCheckpoint::is_integer);
}
String OVAuthoritativeCheckpoint::snapshot_identity_error(const Dictionary &snapshot) {
    const Variant revision = snapshot.get("motion_revision", Variant());
    if (!finite_number(revision) || double(revision) != 1.0) return "motion_upgrade_required";
    if (snapshot.get("collision_revision", Variant()).get_type() != Variant::STRING || String(snapshot.get("collision_revision", "")).is_empty()) return "authoritative_collision_revision_missing";
    for (const char *field : {"state_tick", "world_epoch"}) if (!is_integer(snapshot.get(field, Variant()))) return "authoritative_snapshot_identity_invalid";
    for (const char *field : {"session_epoch", "world_id"}) if (snapshot.get(field, Variant()).get_type() != Variant::STRING || String(snapshot.get(field, "")).is_empty()) return "authoritative_snapshot_identity_invalid";
    return "";
}
Dictionary OVAuthoritativeCheckpoint::parse_vector3(const Variant &raw) {
    Dictionary result;
    if (raw.get_type() != Variant::ARRAY) { result["ok"] = false; return result; }
    Array values = raw;
    if (values.size() != 3 || !finite_number(values[0]) || !finite_number(values[1]) || !finite_number(values[2])) { result["ok"] = false; return result; }
    Vector3 vector(static_cast<double>(values[0]), static_cast<double>(values[1]), static_cast<double>(values[2]));
    result["ok"] = finite_vec(vector); result["value"] = vector; return result;
}
bool OVAuthoritativeCheckpoint::is_integer(const Variant &value) {
    if (!finite_number(value)) return false;
    double n = static_cast<double>(value);
    return n >= 0.0 && n < 9007199254740991.0 && std::floor(n) == n;
}
Dictionary OVAuthoritativeCheckpoint::parse(const Dictionary &snapshot, const Dictionary &player, const Dictionary &template_checkpoint) {
    String identity_error = snapshot_identity_error(snapshot);
    if (!identity_error.is_empty()) return motion_error(identity_error);
    Dictionary checkpoint = template_checkpoint.duplicate(true);
    for (const char *field : {"position", "velocity"}) {
        Dictionary parsed = parse_vector3(player.get(field, Variant()));
        if (!bool(parsed.get("ok", false))) return motion_error(String("authoritative_") + field + "_invalid");
        checkpoint[field] = parsed["value"];
    }
    Variant raw_rotation = player.get("rotation", Variant());
    if (raw_rotation.get_type() != Variant::ARRAY) return motion_error("authoritative_rotation_invalid");
    Array rotation = raw_rotation;
    if (rotation.size() != 4) return motion_error("authoritative_rotation_invalid");
    double norm = 0.0;
    for (int i = 0; i < 4; ++i) {
        if (!finite_number(rotation[i])) return motion_error("authoritative_rotation_invalid");
        double component = static_cast<double>(rotation[i]); norm += component * component;
    }
    if (!std::isfinite(norm) || norm < 1.0e-12 || std::abs(norm - 1.0) > 0.001) return motion_error("authoritative_rotation_invalid");
    Quaternion quaternion(static_cast<double>(rotation[0]), static_cast<double>(rotation[1]), static_cast<double>(rotation[2]), static_cast<double>(rotation[3]));
    if (!finite_quat(quaternion)) return motion_error("authoritative_rotation_invalid");
    quaternion.normalize();
    if (!finite_quat(quaternion)) return motion_error("authoritative_rotation_invalid");
    checkpoint["rotation"] = quaternion;
    Variant vertical = player.get("vertical_velocity", Variant());
    if (!finite_number(vertical) || player.get("grounded", Variant()).get_type() != Variant::BOOL) return motion_error("authoritative_vertical_state_invalid");
    checkpoint["vertical_velocity"] = static_cast<double>(vertical); checkpoint["grounded"] = player["grounded"];
    Variant flags_value = player.get("contact_state", Variant());
    if (flags_value.get_type() != Variant::DICTIONARY) return motion_error("authoritative_contact_state_invalid");
    Dictionary flags = flags_value;
    for (const char *field : {"static_grounded", "player_grounded", "ceiling"}) {
        if (flags.get(field, Variant()).get_type() != Variant::BOOL) return motion_error("authoritative_contact_state_invalid");
        checkpoint[field] = flags[field];
    }
    if (flags.get("support_session_id", Variant()).get_type() != Variant::STRING) return motion_error("authoritative_support_identity_invalid");
    checkpoint["support_session_id"] = flags["support_session_id"];
    checkpoint["collision_revision"] = snapshot["collision_revision"];
    checkpoint["contact_time"] = 0.0;
    for (const char *field : kJumpCounterFields) {
        if (!player.has(field)) continue;
        if (!valid_jump_counter(player[field])) return motion_error("authoritative_jump_counter_invalid");
        checkpoint[field] = static_cast<int64_t>(double(player[field]));
    }
    Variant cursor_value = player.get("input_cursor", Variant());
    if (cursor_value.get_type() != Variant::DICTIONARY || !is_integer(player.get("sequence", Variant()))) return motion_error("authoritative_input_cursor_invalid");
    Dictionary cursor = cursor_value;
    if (!is_integer(cursor.get("sequence", Variant())) || !is_integer(cursor.get("step_index", Variant())) || int64_t(cursor["step_index"]) >= 16 || cursor.get("complete", Variant()).get_type() != Variant::BOOL) return motion_error("authoritative_input_cursor_invalid");
    Variant consumed = cursor.get("seconds", Variant());
    if (!finite_number(consumed) || static_cast<double>(consumed) < 0.0 || static_cast<double>(consumed) > 0.05) return motion_error("authoritative_input_cursor_invalid");
    int64_t cursor_sequence = static_cast<int64_t>(cursor["sequence"]), resolved = static_cast<int64_t>(player["sequence"]);
    if (cursor_sequence < resolved || (bool(cursor["complete"]) && cursor_sequence != resolved)) return motion_error("authoritative_input_cursor_invalid");
    Dictionary result; result["ok"] = true; result["checkpoint"] = checkpoint;
    result["state_tick"] = static_cast<int64_t>(snapshot["state_tick"]); result["resolved_sequence"] = resolved;
    result["cursor"] = cursor.duplicate(true); return result;
}

} // namespace godot
