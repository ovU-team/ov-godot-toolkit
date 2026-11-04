#pragma once

#include <godot_cpp/classes/input_event.hpp>
#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/vector2.hpp>

namespace godot {

/** Converts screen-touch and screen-drag events into the original touch adapter's signals.
 *
 * Positions, viewport width, and console rectangles use screen pixels. Movement
 * signals carry a normalized joystick vector, look signals carry the event's
 * relative pixel delta, and zoom signals carry the source adapter's scalar zoom
 * amount. The adapter consumes only touch/drag events that its GDScript source
 * handles; other events return false without changing state. Touch ids retain
 * Dictionary insertion order because pinch pairing follows the source's key order.
 */
class OVTouchInput : public RefCounted {
    GDCLASS(OVTouchInput, RefCounted)

    Dictionary touches;
    Vector2 movement;
    bool left_finger_moved = false;
    bool pinching = false;
    double pinch_start_distance = 0.0;
    double last_pinch_distance = 0.0;
    double pinch_velocity = 0.0;
    double two_finger_start_time = 0.0;
    bool pending_two_finger_tap = false;

    void update_movement();
    void release_touch(int64_t index);
    static bool contains_point(const Array &rects, Vector2 point);

protected:
    static void _bind_methods();

public:
    static constexpr double JOYSTICK_RADIUS = 78.0;
    static constexpr double JOYSTICK_DEADZONE = 0.08;
    static constexpr double PINCH_THRESHOLD = 12.0;
    static constexpr double PINCH_VELOCITY_THRESHOLD = 35.0;
    static constexpr double DEBOUNCE_TIME = 0.09;
    static constexpr double PINCH_SENSITIVITY = 0.006;

    /** Handles an event using Godot's monotonic clock; returns whether consumed.
     * @param event Screen touch/drag event; other event types are ignored.
     * @param viewport_width Screen width in pixels; non-positive values are ignored.
     * @param console_rects Screen-space rectangles checked with Rect2::has_point().
     */
    bool handle_event(const Ref<InputEvent> &event, double viewport_width,
                      const Array &console_rects = Array());

    /** Deterministic event entry point with a caller-supplied monotonic timestamp.
     * Use the same clock and units across one event sequence to preserve velocity
     * estimation. This is also the comparison boundary for the retained GDScript
     * reference.
     */
    bool handle_event_at(const Ref<InputEvent> &event, double viewport_width,
                         const Array &console_rects, double now_seconds);

    /** Clears active touches and emits a zero movement_changed signal. */
    void reset();
    int64_t active_touch_count() const;
    bool is_pinching() const { return pinching; }
    bool was_left_finger_moved() const { return left_finger_moved; }
    double get_pinch_velocity() const { return pinch_velocity; }
    Vector2 get_movement() const { return movement; }
    bool is_console_touch(int64_t index) const;
};

} // namespace godot
