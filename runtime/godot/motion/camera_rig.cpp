#include "camera_rig.hpp"

#include <godot_cpp/classes/project_settings.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/core/math.hpp>
#include <godot_cpp/variant/utility_functions.hpp>

#include <cmath>

namespace godot {

void OVCameraRig::_bind_methods() {
    ClassDB::bind_method(D_METHOD("configure", "visual", "recovered_pivot"), &OVCameraRig::configure, DEFVAL(Vector3(0.018431, 1.687883, -0.087685)));
    ClassDB::bind_method(D_METHOD("orbit", "relative"), &OVCameraRig::orbit);
    ClassDB::bind_method(D_METHOD("zoom_step", "direction"), &OVCameraRig::zoom_step);
    ClassDB::bind_method(D_METHOD("zoom_delta", "amount"), &OVCameraRig::zoom_delta);
    ClassDB::bind_method(D_METHOD("toggle_first_person"), &OVCameraRig::toggle_first_person);
    ClassDB::bind_method(D_METHOD("full_zoom_out"), &OVCameraRig::full_zoom_out);
    ClassDB::bind_method(D_METHOD("toggle_look_capture"), &OVCameraRig::toggle_look_capture);
    ClassDB::bind_method(D_METHOD("camera_relative_input", "direction", "actor"), &OVCameraRig::camera_relative_input);
    ClassDB::bind_method(D_METHOD("desired_world_position"), &OVCameraRig::desired_world_position);
    ClassDB::bind_method(D_METHOD("pivot_world_position"), &OVCameraRig::pivot_world_position);
    ClassDB::bind_method(D_METHOD("apply_obstruction", "world_position"), &OVCameraRig::apply_obstruction);
    ClassDB::bind_method(D_METHOD("clear_obstruction"), &OVCameraRig::clear_obstruction);
    ClassDB::bind_method(D_METHOD("_update_camera_transform"), &OVCameraRig::update_camera_transform);

    ClassDB::bind_method(D_METHOD("get_camera"), &OVCameraRig::get_camera);
    ClassDB::bind_method(D_METHOD("set_camera", "camera"), &OVCameraRig::set_camera);
    ADD_PROPERTY(PropertyInfo(Variant::OBJECT, "camera", PROPERTY_HINT_NODE_TYPE, "Camera3D"), "set_camera", "get_camera");

    ClassDB::bind_method(D_METHOD("get_body_visual"), &OVCameraRig::get_body_visual);
    ClassDB::bind_method(D_METHOD("set_body_visual", "visual"), &OVCameraRig::set_body_visual);
    ADD_PROPERTY(PropertyInfo(Variant::OBJECT, "body_visual", PROPERTY_HINT_NODE_TYPE, "Node3D"), "set_body_visual", "get_body_visual");

    ClassDB::bind_method(D_METHOD("get_target_zoom"), &OVCameraRig::get_target_zoom);
    ClassDB::bind_method(D_METHOD("set_target_zoom", "value"), &OVCameraRig::set_target_zoom);
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "target_zoom"), "set_target_zoom", "get_target_zoom");

    ClassDB::bind_method(D_METHOD("get_yaw_radians"), &OVCameraRig::get_yaw_radians);
    ClassDB::bind_method(D_METHOD("set_yaw_radians", "value"), &OVCameraRig::set_yaw_radians);
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "yaw_radians"), "set_yaw_radians", "get_yaw_radians");

    ClassDB::bind_method(D_METHOD("get_pitch_radians"), &OVCameraRig::get_pitch_radians);
    ClassDB::bind_method(D_METHOD("set_pitch_radians", "value"), &OVCameraRig::set_pitch_radians);
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "pitch_radians"), "set_pitch_radians", "get_pitch_radians");

    ClassDB::bind_method(D_METHOD("get_look_capture_enabled"), &OVCameraRig::get_look_capture_enabled);
    ClassDB::bind_method(D_METHOD("set_look_capture_enabled", "value"), &OVCameraRig::set_look_capture_enabled);
    ADD_PROPERTY(PropertyInfo(Variant::BOOL, "look_capture_enabled"), "set_look_capture_enabled", "get_look_capture_enabled");

    ClassDB::bind_method(D_METHOD("get_pivot_offset"), &OVCameraRig::get_pivot_offset);
    ClassDB::bind_method(D_METHOD("set_pivot_offset", "value"), &OVCameraRig::set_pivot_offset);
    ADD_PROPERTY(PropertyInfo(Variant::VECTOR3, "pivot_offset"), "set_pivot_offset", "get_pivot_offset");

    ClassDB::bind_method(D_METHOD("get_camera_max_distance"), &OVCameraRig::get_camera_max_distance);
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "CAMERA_MAX_DISTANCE"), "", "get_camera_max_distance");

    ClassDB::bind_method(D_METHOD("get_camera_default_fov"), &OVCameraRig::get_camera_default_fov);
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "CAMERA_DEFAULT_FOV"), "", "get_camera_default_fov");

    ClassDB::bind_method(D_METHOD("get_first_person_threshold"), &OVCameraRig::get_first_person_threshold);
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "FIRST_PERSON_THRESHOLD"), "", "get_first_person_threshold");

    ClassDB::bind_method(D_METHOD("get_first_person_restore_zoom"), &OVCameraRig::get_first_person_restore_zoom);
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "FIRST_PERSON_RESTORE_ZOOM"), "", "get_first_person_restore_zoom");

    ClassDB::bind_method(D_METHOD("get_third_person_restore_zoom"), &OVCameraRig::get_third_person_restore_zoom);
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "THIRD_PERSON_RESTORE_ZOOM"), "", "get_third_person_restore_zoom");

    ClassDB::bind_method(D_METHOD("get_min_pitch"), &OVCameraRig::get_min_pitch);
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "MIN_PITCH"), "", "get_min_pitch");

    ClassDB::bind_method(D_METHOD("get_max_pitch"), &OVCameraRig::get_max_pitch);
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "MAX_PITCH"), "", "get_max_pitch");

    ClassDB::bind_method(D_METHOD("get_look_radians_per_pixel"), &OVCameraRig::get_look_radians_per_pixel);
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "LOOK_RADIANS_PER_PIXEL"), "", "get_look_radians_per_pixel");
}

OVCameraRig::OVCameraRig() {
    set_name("PilotCameraRig");
    set_position(Vector3(0.0, 0.0, 0.0));
    ensure_camera();
}

void OVCameraRig::_notification(int p_what) {
    if (p_what == NOTIFICATION_POSTINITIALIZE || p_what == NOTIFICATION_READY) {
        ensure_camera();
    }
}

void OVCameraRig::ensure_camera() {
    if (camera != nullptr) {
        return;
    }
    camera = memnew(Camera3D);
    camera->set_name("ThirdPersonCamera");
    camera->set_current(true);
    camera->set_fov(CAMERA_DEFAULT_FOV);
    add_child(camera);
}

Camera3D *OVCameraRig::get_camera() {
    ensure_camera();
    return camera;
}

void OVCameraRig::set_camera(Camera3D *p_camera) {
    camera = p_camera;
}

void OVCameraRig::configure(Node3D *visual, Vector3 recovered_pivot) {
    ensure_camera();
    body_visual = visual;
    pivot_offset = recovered_pivot;
    update_camera_transform();
}

void OVCameraRig::orbit(Vector2 relative) {
    ensure_camera();
    ProjectSettings *settings = ProjectSettings::get_singleton();
    double sensitivity = 0.75;
    if (settings != nullptr) {
        sensitivity = static_cast<double>(settings->get_setting("application/config/mouse_sensitivity", 0.75));
    }
    const double look_scale = 0.01 * UtilityFunctions::clampf(sensitivity, 0.0, 10.0) * camera->get_fov() / CAMERA_DEFAULT_FOV;
    const double yaw_delta = relative.x * look_scale;
    yaw_radians = UtilityFunctions::wrapf(yaw_radians - yaw_delta, -Math::PI, Math::PI);

    Node *p = get_parent();
    Node3D *parent_node3d = Object::cast_to<Node3D>(p);
    if (parent_node3d != nullptr) {
        parent_node3d->rotate_y(-yaw_delta);
    }

    pitch_radians = UtilityFunctions::clampf(pitch_radians - relative.y * look_scale, MIN_PITCH, MAX_PITCH);
    update_camera_transform();
}

void OVCameraRig::zoom_step(int64_t direction) {
    if (direction == 0) {
        return;
    }
    if (direction > 0) {
        if (target_zoom > 0.0) {
            target_zoom *= 0.5;
            if (target_zoom < FIRST_PERSON_THRESHOLD) {
                target_zoom = 0.0;
            }
        }
    } else {
        if (target_zoom == 0.0) {
            target_zoom = THIRD_PERSON_RESTORE_ZOOM;
        } else {
            target_zoom = UtilityFunctions::minf(target_zoom * 2.0, 1.0);
        }
    }
    update_camera_transform();
}

void OVCameraRig::zoom_delta(double amount) {
    if (UtilityFunctions::is_zero_approx(amount)) {
        return;
    }
    if (target_zoom == 0.0 && amount < 0.0) {
        target_zoom = THIRD_PERSON_RESTORE_ZOOM;
    } else {
        target_zoom = UtilityFunctions::clampf(target_zoom - amount, 0.0, 1.0);
    }
    if (target_zoom < FIRST_PERSON_THRESHOLD && amount > 0.0) {
        target_zoom = 0.0;
    }
    if (body_visual != nullptr) {
        body_visual->set_visible(target_zoom != 0.0);
    }
    update_camera_transform();
}

void OVCameraRig::toggle_first_person() {
    if (target_zoom == 0.0) {
        target_zoom = FIRST_PERSON_RESTORE_ZOOM;
    } else {
        target_zoom = 0.0;
    }
    update_camera_transform();
}

void OVCameraRig::full_zoom_out() {
    if (target_zoom != 0.0) {
        zoom_step(-1);
    }
    target_zoom = 1.0;
    update_camera_transform();
}

bool OVCameraRig::toggle_look_capture() {
    look_capture_enabled = !look_capture_enabled;
    return look_capture_enabled;
}

Vector2 OVCameraRig::camera_relative_input(Vector2 direction, Node3D *) {
    return direction;
}

Vector3 OVCameraRig::desired_world_position() {
    const double distance = CAMERA_MAX_DISTANCE * target_zoom;
    const Basis pitch_basis = Basis(Vector3(1.0, 0.0, 0.0), pitch_radians);
    return to_global(pivot_offset + pitch_basis.xform(Vector3(0.0, 0.0, distance)));
}

Vector3 OVCameraRig::pivot_world_position() {
    return to_global(pivot_offset);
}

void OVCameraRig::apply_obstruction(Vector3 world_position) {
    obstructed_position = world_position;
    has_obstruction = true;
    update_camera_transform();
}

void OVCameraRig::clear_obstruction() {
    has_obstruction = false;
    update_camera_transform();
}

void OVCameraRig::update_camera_transform() {
    ensure_camera();
    if (camera == nullptr) {
        return;
    }
    if (has_obstruction && target_zoom > 0.0) {
        camera->set_global_position(obstructed_position);
    } else {
        camera->set_position(to_local(desired_world_position()));
    }
    const Vector3 target = pivot_world_position();
    if (target_zoom == 0.0) {
        camera->set_position(to_local(target));
        camera->set_rotation(Vector3(pitch_radians, 0.0, 0.0));
    } else {
        camera->look_at(target, Vector3(0.0, 1.0, 0.0));
    }
    if (body_visual != nullptr) {
        body_visual->set_visible(target_zoom != 0.0);
    }
}

} // namespace godot
