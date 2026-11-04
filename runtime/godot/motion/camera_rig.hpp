#pragma once

#include <godot_cpp/classes/camera3d.hpp>
#include <godot_cpp/classes/node3d.hpp>
#include <godot_cpp/variant/basis.hpp>
#include <godot_cpp/variant/vector2.hpp>
#include <godot_cpp/variant/vector3.hpp>

namespace godot {

class OVCameraRig : public Node3D {
    GDCLASS(OVCameraRig, Node3D)

    Camera3D *camera = nullptr;
    Node3D *body_visual = nullptr;
    double target_zoom = 1.0;
    double yaw_radians = 0.0;
    double pitch_radians = -0.21;
    bool look_capture_enabled = false;
    Vector3 pivot_offset = Vector3(0.0, 1.687883, -0.087685);
    Vector3 obstructed_position = Vector3(0.0, 0.0, 0.0);
    bool has_obstruction = false;

    void ensure_camera();

protected:
    static void _bind_methods();
    void _notification(int p_what);

public:
    static constexpr double CAMERA_MAX_DISTANCE = 15.0;
    static constexpr double CAMERA_DEFAULT_FOV = 90.0;
    static constexpr double FIRST_PERSON_THRESHOLD = 0.03124;
    static constexpr double FIRST_PERSON_RESTORE_ZOOM = 0.25;
    static constexpr double THIRD_PERSON_RESTORE_ZOOM = 0.03125;
    static constexpr double MIN_PITCH = -1.4;
    static constexpr double MAX_PITCH = 1.4;
    static constexpr double LOOK_RADIANS_PER_PIXEL = 0.0075;

    OVCameraRig();
    ~OVCameraRig() override = default;

    void configure(Node3D *visual, Vector3 recovered_pivot = Vector3(0.018431, 1.687883, -0.087685));
    void orbit(Vector2 relative);
    void zoom_step(int64_t direction);
    void zoom_delta(double amount);
    void toggle_first_person();
    void full_zoom_out();
    bool toggle_look_capture();
    Vector2 camera_relative_input(Vector2 direction, Node3D *actor);
    Vector3 desired_world_position();
    Vector3 pivot_world_position();
    void apply_obstruction(Vector3 world_position);
    void clear_obstruction();
    void update_camera_transform();

    Camera3D *get_camera();
    void set_camera(Camera3D *p_camera);

    Node3D *get_body_visual() const { return body_visual; }
    void set_body_visual(Node3D *p_visual) { body_visual = p_visual; }

    double get_target_zoom() const { return target_zoom; }
    void set_target_zoom(double p_zoom) { target_zoom = p_zoom; }

    double get_yaw_radians() const { return yaw_radians; }
    void set_yaw_radians(double p_yaw) { yaw_radians = p_yaw; }

    double get_pitch_radians() const { return pitch_radians; }
    void set_pitch_radians(double p_pitch) { pitch_radians = p_pitch; }

    bool get_look_capture_enabled() const { return look_capture_enabled; }
    void set_look_capture_enabled(bool p_enabled) { look_capture_enabled = p_enabled; }

    Vector3 get_pivot_offset() const { return pivot_offset; }
    void set_pivot_offset(Vector3 p_offset) { pivot_offset = p_offset; }

    double get_camera_max_distance() const { return CAMERA_MAX_DISTANCE; }
    double get_camera_default_fov() const { return CAMERA_DEFAULT_FOV; }
    double get_first_person_threshold() const { return FIRST_PERSON_THRESHOLD; }
    double get_first_person_restore_zoom() const { return FIRST_PERSON_RESTORE_ZOOM; }
    double get_third_person_restore_zoom() const { return THIRD_PERSON_RESTORE_ZOOM; }
    double get_min_pitch() const { return MIN_PITCH; }
    double get_max_pitch() const { return MAX_PITCH; }
    double get_look_radians_per_pixel() const { return LOOK_RADIANS_PER_PIXEL; }
};

} // namespace godot
