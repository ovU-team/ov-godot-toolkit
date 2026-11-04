#pragma once

#include <godot_cpp/classes/node3d.hpp>
#include <cmath>
#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/callable.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/string.hpp>
#include <godot_cpp/variant/quaternion.hpp>
#include <godot_cpp/variant/vector3.hpp>

namespace godot {

/** Feet-anchored physical state shared by local prediction and replay. */
class OVMotionState : public RefCounted {
    GDCLASS(OVMotionState, RefCounted)
    Vector3 position;
    Vector3 velocity;
    double vertical_velocity = 0.0;
    bool grounded = false;
    bool static_grounded = false;
    bool player_grounded = false;
    bool ceiling = false;
    double contact_time = 0.0;
    String support_session_id;
protected:
    static void _bind_methods();
public:
    Vector3 get_position() const { return position; }
    void set_position(Vector3 value) { position = value; }
    Vector3 get_velocity() const { return velocity; }
    void set_velocity(Vector3 value) { velocity = value; }
    double get_vertical_velocity() const { return vertical_velocity; }
    void set_vertical_velocity(double value) { vertical_velocity = value; }
    bool is_grounded() const { return grounded; }
    void set_grounded(bool value) { grounded = value; }
    bool is_static_grounded() const { return static_grounded; }
    void set_static_grounded(bool value) { static_grounded = value; }
    bool is_player_grounded() const { return player_grounded; }
    void set_player_grounded(bool value) { player_grounded = value; }
    bool is_ceiling() const { return ceiling; }
    void set_ceiling(bool value) { ceiling = value; }
    double get_contact_time() const { return contact_time; }
    void set_contact_time(double value) { contact_time = value; }
    String get_support_session_id() const { return support_session_id; }
    void set_support_session_id(const String &value) { support_session_id = value; }
    Dictionary snapshot() const;
    void restore(const Dictionary &values);
};

/** Validates wire identity and values before producing a native checkpoint. */
class OVAuthoritativeCheckpoint : public RefCounted {
    GDCLASS(OVAuthoritativeCheckpoint, RefCounted)
protected:
    static void _bind_methods();
public:
    static Dictionary parse(const Dictionary &snapshot, const Dictionary &player,
                            const Dictionary &template_checkpoint);
    static String snapshot_identity_error(const Dictionary &snapshot);
    static Dictionary parse_vector3(const Variant &raw);
    static bool is_integer(const Variant &value);
};

/** Retains authoritative peer trajectories independently of render poses. */
class OVPeerMotionContext : public RefCounted {
    GDCLASS(OVPeerMotionContext, RefCounted)
    Array positions;
    Array ids;
    Array states;
    double seconds = 0.0;
    int64_t state_tick = -1;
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
    void restore(const Dictionary &checkpoint);
    void set_positions(const Array &value) { positions = value; }
    void set_ids(const Array &value) { ids = value; }
    void set_states(const Array &value) { states = value; }
    Array get_positions() const { return positions; }
    Array get_ids() const { return ids; }
    Array get_states() const { return states; }
    double get_seconds() const { return seconds; }
    int64_t get_state_tick() const { return state_tick; }
};

/** Bounded command history with transactional authoritative reconciliation. */
class OVPredictionReplay : public RefCounted {
    GDCLASS(OVPredictionReplay, RefCounted)
    Array records;
    Dictionary pending_snapshot;
    Array identity;
    int64_t last_state_tick = -1;
    int64_t last_resolved_sequence = -1;
    String diagnostic;
    bool history_evicted = false;
    Dictionary last_cursor;
    String cursor_error(const Dictionary &cursor) const;
protected:
    static void _bind_methods();
public:
    static constexpr int64_t MAX_RECORDS = 256;
    OVPredictionReplay();
    void clear();
    void record(const Dictionary &command, const Dictionary &checkpoint);
    bool accepts_identity(const Dictionary &snapshot) const;
    void require_baseline();
    Dictionary validate_snapshot(const Dictionary &snapshot, const Dictionary &player,
                                 Node3D *body) const;
    Dictionary apply_snapshot(const Dictionary &snapshot, const Dictionary &player,
                              Node3D *body);
    Dictionary retry_pending(Node3D *body);
    void mark_sent(int64_t sequence);
    Dictionary reconcile(Node3D *body, const Dictionary &checkpoint,
                         int64_t state_tick, int64_t resolved_sequence,
                         const Dictionary &cursor);
    Array get_records() const { return records; }
    Dictionary get_pending_snapshot() const { return pending_snapshot; }
    int64_t get_last_state_tick() const { return last_state_tick; }
    int64_t get_last_resolved_sequence() const { return last_resolved_sequence; }
    String get_diagnostic() const { return diagnostic; }
};

/** Samples remote render tracks and connects only currently supported groups. */
class OVSupportPresentation : public RefCounted {
    GDCLASS(OVSupportPresentation, RefCounted)
protected:
    static void _bind_methods();
public:
    static Dictionary sample(Dictionary motion, double time, double delta,
                             Vector3 previous);
    static Dictionary connect_poses(Node3D *body, const String &local_id,
                                    const Dictionary &motions,
                                    const Dictionary &rendered);
};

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
};

/** Bridges the pure contact timeline to non-mutating per-actor world queries. */
class OVMotionCertifier : public RefCounted {
    GDCLASS(OVMotionCertifier, RefCounted)
    Dictionary queries;
    Dictionary static_ground;
protected:
    static void _bind_methods();
public:
    void configure(const Dictionary &value);
    Dictionary certify(const Dictionary &positions, const Dictionary &velocities,
                       double duration);
};

/** Sequential source-derived movement primitives over caller-owned queries. */
class OVWorldMovementStep : public RefCounted {
    GDCLASS(OVWorldMovementStep, RefCounted)
protected:
    static void _bind_methods();
public:
    static Dictionary advance(const Dictionary &states, const Dictionary &commands,
                              const Dictionary &queries, double seconds,
                              const Dictionary &prepared, int64_t event_limit = -1);
};

/** Single-actor view of the world solver, with capped peer trajectories.
 * Inputs remain caller-owned. A rejected query returns before any state commit.
 * Physics values use metres and seconds; peer_seconds cuts a trajectory rather
 * than reducing peer speed across the whole local command.
 */
class OVMovementStep : public RefCounted {
    GDCLASS(OVMovementStep, RefCounted)
    double gravity = 20.0;
    double jump_velocity = 85.0 / 9.0;
    double max_fall_speed = INFINITY;
    void freeze_peers(int64_t count, Dictionary &commands, Dictionary &queries,
                      Dictionary &prepared);
protected:
    static void _bind_methods();
public:
    double get_gravity() const { return gravity; }
    void set_gravity(double value) { gravity = value; }
    double get_jump_velocity() const { return jump_velocity; }
    void set_jump_velocity(double value) { jump_velocity = value; }
    double get_max_fall_speed() const { return max_fall_speed; }
    void set_max_fall_speed(double value) { max_fall_speed = value; }
    Dictionary frozen_query(Vector3 origin, Vector3 motion, bool grounded) const;
    Dictionary advance(const Ref<OVMotionState> &state, Vector3 intent, bool jump,
                       double seconds, const Array &others, const Callable &query,
                       const Array &context = {}, double peer_seconds = INFINITY);
};

} // namespace godot

void register_motion();
