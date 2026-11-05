#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <native_core/motion_diagnostics.hpp>

namespace godot {

/** Retains authoritative peer trajectories independently of render poses. */
class OVPeerMotionContext : public RefCounted {
    GDCLASS(OVPeerMotionContext, RefCounted)
    Array positions;
    Array ids;
    Array states;
    double seconds = 0.0;
    int64_t state_tick = -1;
    native_core::PeerContextDiagnostics diagnostics;
    void record_peers(bool received);
protected:
    static void _bind_methods();
public:
    static constexpr double MAX_EXTRAPOLATION = 0.2;
    double remaining() const;
    void replace(const Array &new_positions, const Array &new_ids,
                 const Array &new_states, int64_t tick);
    void commit(const Array &new_positions, const Array &new_states, double duration);
    void clear();
    Dictionary snapshot() const;
    /** Returns {"ok": true} or the first rejected state's error; a rejected checkpoint leaves the context unchanged. */
    Dictionary restore(const Dictionary &checkpoint);
    void set_positions(const Array &value) { positions = value; }
    void set_ids(const Array &value) { ids = value; }
    void set_states(const Array &value) { states = value; }
    Array get_positions() const { return positions; }
    Array get_ids() const { return ids; }
    Array get_states() const { return states; }
    double get_seconds() const { return seconds; }
    int64_t get_state_tick() const { return state_tick; }
    /** Last received state, extrapolated position and prediction time of each
     * peer (peer_diagnostics_dictionary). Written by replace() and commit(). */
    Dictionary get_diagnostics() const;
};

} // namespace godot
