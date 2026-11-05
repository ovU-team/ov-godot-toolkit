#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/callable.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/string.hpp>
#include <godot_cpp/variant/vector3.hpp>
#include <native_core/motion_diagnostics.hpp>

namespace godot {

/** Float32 Godot-vector contact helpers and double-precision sweep fractions. */
class OVPlayerContacts : public RefCounted {
    GDCLASS(OVPlayerContacts, RefCounted)
protected:
    static void _bind_methods();
public:
    static Vector3 get_size();
    static double contact_tolerance(Vector3 first, Vector3 second);
    static Dictionary move_box(Vector3 origin, Vector3 displacement, const Array &others);
    static Dictionary sweep_relative(Vector3 first, Vector3 first_motion,
                                    Vector3 second, Vector3 second_motion,
                                    double distance_tolerance = 0.0);
    static Dictionary sweep_relative_components(const Array &offset, const Array &motion,
                                                double tolerance);
    static Dictionary clip_contact_motion(const Dictionary &requests, const Array &contacts);
    static String select_support(Vector3 position, const Dictionary &candidates,
                                 const String &prior);
    static Dictionary advance(const Dictionary &origins, const Dictionary &requests,
                              double seconds, int64_t event_limit = -1,
                              const Callable &certify = Callable());
    /** advance() that appends each actor's contact planes and timeline
     * segments to `diagnostics` when it is non-null, without changing the result. */
    static Dictionary advance_recorded(const Dictionary &origins, const Dictionary &requests,
                                       double seconds, int64_t event_limit,
                                       const Callable &certify,
                                       native_core::MotionDiagnostics *diagnostics);
};

} // namespace godot
