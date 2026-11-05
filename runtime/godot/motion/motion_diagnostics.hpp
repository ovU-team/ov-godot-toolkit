#pragma once

#include <native_core/motion_diagnostics.hpp>

#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/string.hpp>
#include <godot_cpp/variant/vector3.hpp>

namespace godot {

native_core::Vec3 diagnostic_vector(Vector3 value);
std::string diagnostic_string(const String &value);

/** Converts one tick of movement diagnostics for GDScript.
 *
 * Shape: {"actors": {id: {item: {"present": bool, "value": Variant}}}}. Every
 * item of native_core::ActorMotionDiagnostics is emitted, including items no
 * movement system has recorded, so a view can draw them as absent.
 */
Dictionary motion_diagnostics_dictionary(const native_core::MotionDiagnostics &diagnostics);

/** Converts the most recent reconciliation to {item: {"present", "value"}}. */
Dictionary reconciliation_diagnostics_dictionary(const native_core::ReconciliationDiagnostics &diagnostics);

/** Converts peer diagnostics to {"peers": {id: {item: {"present", "value"}}}}. */
Dictionary peer_diagnostics_dictionary(const native_core::PeerContextDiagnostics &diagnostics);

} // namespace godot
