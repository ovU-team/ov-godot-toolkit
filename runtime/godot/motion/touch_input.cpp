#include "touch_input.hpp"

#include <godot_cpp/classes/time.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/rect2.hpp>

#include <algorithm>
#include <cmath>

namespace godot {
namespace {
constexpr char LEFT_ZONE[] = "move";
constexpr char RIGHT_ZONE[] = "look";
constexpr char CONSOLE_ZONE[] = "console";
} // namespace

void OVTouchInput::_bind_methods() {
    ADD_SIGNAL(MethodInfo("movement_changed", PropertyInfo(Variant::VECTOR2, "direction")));
    ADD_SIGNAL(MethodInfo("look_delta", PropertyInfo(Variant::VECTOR2, "relative")));
    ADD_SIGNAL(MethodInfo("zoom_delta", PropertyInfo(Variant::FLOAT, "amount")));
    ADD_SIGNAL(MethodInfo("jump_requested"));
    ADD_SIGNAL(MethodInfo("console_requested"));
    ClassDB::bind_method(D_METHOD("handle_event", "event", "viewport_width", "console_rects"), &OVTouchInput::handle_event, DEFVAL(Array()));
    ClassDB::bind_method(D_METHOD("handle_event_at", "event", "viewport_width", "console_rects", "now_seconds"), &OVTouchInput::handle_event_at);
    ClassDB::bind_method(D_METHOD("reset"), &OVTouchInput::reset);
    ClassDB::bind_method(D_METHOD("active_touch_count"), &OVTouchInput::active_touch_count);
    ClassDB::bind_method(D_METHOD("is_pinching"), &OVTouchInput::is_pinching);
    ClassDB::bind_method(D_METHOD("was_left_finger_moved"), &OVTouchInput::was_left_finger_moved);
    ClassDB::bind_method(D_METHOD("get_pinch_velocity"), &OVTouchInput::get_pinch_velocity);
    ClassDB::bind_method(D_METHOD("get_movement"), &OVTouchInput::get_movement);
    ClassDB::bind_method(D_METHOD("is_console_touch", "index"), &OVTouchInput::is_console_touch);
}

bool OVTouchInput::handle_event(const Ref<InputEvent> &event, double viewport_width, const Array &console_rects) {
    const double now = static_cast<double>(Time::get_singleton()->get_ticks_usec()) / 1000000.0;
    return handle_event_at(event, viewport_width, console_rects, now);
}

bool OVTouchInput::handle_event_at(const Ref<InputEvent> &event, double viewport_width,
        const Array &console_rects, double now) {
    if (viewport_width <= 0.0f || event.is_null()) return false;

    if (event->is_class("InputEventScreenTouch")) {
        const int64_t index = event->get("index");
        const Vector2 position = event->get("position");
        if (bool(event->get("pressed")) && !bool(event->get("canceled"))) {
            const bool on_console = contains_point(console_rects, position);
            const String zone = on_console ? CONSOLE_ZONE : (position.x >= viewport_width * 0.5f ? RIGHT_ZONE : LEFT_ZONE);
            Dictionary state;
            state["zone"] = zone;
            state["start"] = position;
            state["current"] = position;
            state["last_pos"] = position;
            state["time"] = now;
            state["last_time"] = now;
            state["velocity"] = Vector2();
            touches[index] = state;
            if (on_console) {
                emit_signal("console_requested");
                return true;
            }

            if (touches.size() == 1) {
                pinching = false;
                left_finger_moved = false;
                pending_two_finger_tap = false;
                emit_signal("jump_requested");
                if (zone == LEFT_ZONE) update_movement();
                return true;
            }
            if (touches.size() == 2) {
                if (left_finger_moved) {
                    pinching = false;
                    pending_two_finger_tap = false;
                    emit_signal("jump_requested");
                } else {
                    pending_two_finger_tap = true;
                    two_finger_start_time = now;
                    const Array indices = touches.keys();
                    const Dictionary first = touches[indices[0]];
                    const Dictionary second = touches[indices[1]];
                    const Vector2 p1 = first["current"];
                    const Vector2 p2 = second["current"];
                    pinch_start_distance = (p1 - p2).length();
                    last_pinch_distance = pinch_start_distance;
                    pinch_velocity = 0.0f;
                    emit_signal("jump_requested");
                }
                return true;
            }
            return true;
        }

        if (touches.has(index)) {
            const Dictionary existing = touches[index];
            if (String(existing.get("zone", String())) == CONSOLE_ZONE) {
                touches.erase(index);
                return true;
            }
            release_touch(index);
            return true;
        }
        return false;
    }

    if (!event->is_class("InputEventScreenDrag")) return false;
    const int64_t index = event->get("index");
    if (!touches.has(index)) return false;
    Dictionary touch_state = touches[index];
    if (String(touch_state.get("zone", String())) == CONSOLE_ZONE) return true;

    const double last_time = static_cast<double>(touch_state.get("last_time", now));
    const double dt = std::max(0.001, now - last_time);
    const Vector2 position = event->get("position");
    const Vector2 last_pos = touch_state.get("last_pos", position);
    const Vector2 instant_velocity = (position - last_pos) / static_cast<real_t>(dt);
    const Vector2 old_velocity = touch_state.get("velocity", Vector2());
    touch_state["velocity"] = old_velocity * 0.6f + instant_velocity * 0.4f;
    touch_state["current"] = position;
    touch_state["last_pos"] = position;
    touch_state["last_time"] = now;
    touches[index] = touch_state;

    if (touches.size() >= 2 && !left_finger_moved) {
        const Array indices = touches.keys();
        const Dictionary first = touches[indices[0]];
        const Dictionary second = touches[indices[1]];
        const Vector2 p1 = first["current"];
        const Vector2 p2 = second["current"];
        const real_t current_distance = (p1 - p2).length();
        if (current_distance > 1.0f) {
            const Vector2 u = (p1 - p2).normalized();
            const Vector2 v_rel = Vector2(first["velocity"]) - Vector2(second["velocity"]);
            const real_t v_radial = v_rel.dot(u);
            pinch_velocity = pinch_velocity + (static_cast<double>(v_radial) - pinch_velocity) * 0.4;
        }
        if (!pinching) {
            const double distance_delta = std::abs(static_cast<double>(current_distance) - pinch_start_distance);
            const bool radial_active = std::abs(pinch_velocity) > PINCH_VELOCITY_THRESHOLD;
            if (distance_delta > PINCH_THRESHOLD && radial_active) {
                pinching = true;
                pending_two_finger_tap = false;
                movement = Vector2();
                emit_signal("movement_changed", movement);
                last_pinch_distance = current_distance;
            }
        }
        if (pinching) {
            const double distance_change = static_cast<double>(current_distance) - last_pinch_distance;
            const double zoom_amount = (distance_change * PINCH_SENSITIVITY) + (pinch_velocity * dt * PINCH_SENSITIVITY * 0.5);
            emit_signal("zoom_delta", zoom_amount);
            last_pinch_distance = current_distance;
            return true;
        }
        if (String(touch_state.get("zone", String())) == LEFT_ZONE) update_movement();
        else emit_signal("look_delta", Vector2(event->get("relative")));
        return true;
    }

    if (String(touch_state.get("zone", String())) == LEFT_ZONE) {
        update_movement();
        if (movement.length() > JOYSTICK_DEADZONE) left_finger_moved = true;
    } else {
        emit_signal("look_delta", Vector2(event->get("relative")));
    }
    return true;
}

void OVTouchInput::reset() {
    touches.clear();
    movement = Vector2();
    left_finger_moved = false;
    pinching = false;
    pinch_velocity = 0.0f;
    pending_two_finger_tap = false;
    emit_signal("movement_changed", movement);
}

int64_t OVTouchInput::active_touch_count() const { return touches.size(); }

bool OVTouchInput::is_console_touch(int64_t index) const {
    if (!touches.has(index)) return false;
    const Dictionary state = touches[index];
    return String(state.get("zone", String())) == CONSOLE_ZONE;
}

void OVTouchInput::update_movement() {
    const Array values = touches.values();
    for (int64_t i = 0; i < values.size(); ++i) {
        const Dictionary state = values[i];
        if (String(state.get("zone", String())) != LEFT_ZONE) continue;
        const Vector2 origin = state.get("start", Vector2());
        const Vector2 current = state.get("current", origin);
        const Vector2 offset = (current - origin) / JOYSTICK_RADIUS;
        movement = offset.limit_length(1.0f);
        if (movement.length() < JOYSTICK_DEADZONE) movement = Vector2();
        emit_signal("movement_changed", movement);
        return;
    }
    movement = Vector2();
    emit_signal("movement_changed", movement);
}

void OVTouchInput::release_touch(int64_t index) {
    const Dictionary state = touches.get(index, Dictionary());
    touches.erase(index);
    if (touches.size() < 2) {
        pinching = false;
        pinch_velocity = 0.0f;
        pending_two_finger_tap = false;
    }
    if (String(state.get("zone", String())) == LEFT_ZONE) update_movement();
}

bool OVTouchInput::contains_point(const Array &rects, Vector2 point) {
    for (int64_t i = 0; i < rects.size(); ++i) {
        if (static_cast<Rect2>(rects[i]).has_point(point)) return true;
    }
    return false;
}

} // namespace godot
