#pragma once
/**
 * @file ov_core_c.h
 * @brief Plain C interface to the movement core, with no C++ types, so any
 * host (Godot adapter, tests, other languages) can step actors.
 *
 * Units: metres and seconds, Godot axes (forward at yaw 0 is -Z). All doubles.
 * Ownership: the caller owns every array and the query's user pointer; the core
 * keeps nothing between calls.
 */
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief C ABI version: the layout of every struct in this header and the meaning
 * of their fields. Changes whenever a struct gains, loses, reorders or retypes a
 * field. Not the core version (ov_core_version()).
 *
 * The version also covers the signature of ov_static_query_fn and the values of the OV_OK,
 * OV_ERR_* and OV_QUERY_* codes: changing the signature, renumbering a code or giving a code
 * another meaning bumps it, so a binding that hard-codes them can detect the mismatch. Adding a new
 * code at the end of an enum leaves the existing ones as they are, but a binding that must handle every
 * code needs the bump as well.
 *
 * A binding that copies these structs by hand (Rust, C#, Python ctypes) must, at
 * startup and before the first ov_move_step(), compare OV_CORE_ABI_VERSION as it
 * was written against with ov_core_abi_version(), and its own struct sizes with
 * the ov_*_size() functions, and must refuse to run when any of them differ:
 * a layout mismatch is silent memory corruption, not an error code.
 */
#define OV_CORE_ABI_VERSION 2

/**
 * @brief The value a new actor's jump_since_contact starts with: the original Player
 * constructor starts its contact timer at 15 (0x48c988..0x48cb21, store at 0x48c994), above
 * the canJump limit (jump_skip_contacts_max, default 8), so a new actor has no edge grace and
 * cannot jump in mid-air; its first contact tick sets it to 0. The other three counters of a
 * new actor start at 0.
 */
#define OV_JUMP_INITIAL_SINCE_CONTACT 15

/** Result codes of ov_move_step(). */
enum {
    OV_OK = 0,
    OV_ERR_ARGUMENT = 1,        /**< Null pointer or n == 0. */
    OV_ERR_SECONDS = 2,         /**< seconds not finite or not > 0. */
    OV_ERR_STATE = 3,           /**< Non-finite actor state or input. */
    OV_ERR_QUERY = 4,           /**< The static query failed with an unexpected error. */
    OV_ERR_UNSUPPORTED = 5,     /**< n > 1: player contacts are not in the core yet. */
    OV_ERR_NO_FLOOR = 6         /**< Terrain query: point outside the grid, over an empty square, or terrain unbound. */
};

/** Error codes a static query may report in ov_query_result.error. */
enum {
    OV_QUERY_NONE = 0,
    OV_QUERY_STATIC_OBJECT_COLLISION = 1,
    OV_QUERY_TERRAIN_STEP_EXCEEDED = 2,
    OV_QUERY_INVALID = 3
};

/**
 * @brief Movement parameters; defaults are the 2015 client PlayerData defaults (0x48c2e0).
 *
 * Passed by const pointer to ov_move_step(). Check sizeof against
 * ov_movement_parameters_size() before use.
 */
typedef struct ov_movement_parameters {
    double run_force, mass, max_forward_speed, max_backward_speed, max_side_speed;
    double air_control, air_acceleration_scale, gravity, max_fall_speed;
    /**
     * Jump impulse, replacing the earlier jump_velocity (ABI 1). Defaults from PlayerData
     * (0x48c40f..0x48c447; ovNow datablocks.cs:766-772):
     * - jump_force 85 (impulse = jump_force * jump_force_mod / mass, 0x4954dc..0x4954f7);
     * - min_jump_speed 500 and max_jump_speed 1000, m/s of vertical velocity: a jump is refused
     *   above max, and its speed scale falls from 1 at min to 0 at max (0x494bef..0x494c27);
     * - jump_force_mod 1: jumpForceMod of the active power-ups (0x493f3e..0x493f4b);
     * - scale_z 1: object scale z, vertical factor 0.25 * scale_z + 0.75 (0x4954b6..0x4954d8).
     */
    double jump_force, min_jump_speed, max_jump_speed, jump_force_mod, scale_z;
    double resist_speed, max_resist_speed, resist_factor;
    /**
     * Jump timing, all in ticks of 32 ms (one ov_move_step() call).
     * - jump_delay_ticks: ticks before a ground jump is allowed again after a jump.
     *   Default 10: PlayerData jumpDelay +0x2cc (constructor 0x48c329), ovNow datablocks.cs:772.
     * - jump_skip_contacts_max: airborne ticks after leaving a jump surface in which a
     *   ground jump is still allowed. Default 8: canJump 0x48a139. Also the value
     *   jump_since_contact takes on a jump (0x4959cb).
     * - jump_count: jumps allowed per airborne run. Default 1; values below 1 act as 1.
     */
    int jump_delay_ticks, jump_skip_contacts_max, jump_count;
} ov_movement_parameters;

/**
 * @brief One actor's state; updated in place by ov_move_step().
 *
 * Check sizeof against ov_actor_state_size() before use. The four jump_* counters
 * are owned by the caller: ov_move_step() reads them and writes the next values,
 * so the caller must keep them with the actor from tick to tick (and in any
 * snapshot that must resume the same jump behaviour). Resetting them to zero
 * between ticks changes behaviour.
 */
typedef struct ov_actor_state {
    double position[3];
    double velocity[3];          /**< Measured displacement velocity, m/s. */
    double vertical_velocity;
    int grounded, static_grounded, player_grounded, ceiling;
    /**
     * Jump counters (native_core::JumpState), in ticks of 32 ms except jump_presses
     * (a count of presses and releases). input.jump is the jump key held this tick,
     * not a press edge.
     * - jump_delay: ticks until a ground jump is allowed; set to jump_delay_ticks on a
     *   jump, counts down by one per tick on a jump surface.
     * - jump_since_contact: airborne ticks since the last jump-surface contact; 0 on contact.
     * - jump_presses: multi-jump press/release count of the airborne run; 0 on contact.
     * - jump_contact_timer: 0 on a run surface, grows by 1 per airborne tick.
     * A new actor starts with jump_delay 0, jump_since_contact OV_JUMP_INITIAL_SINCE_CONTACT
     * (15), jump_presses 0 and jump_contact_timer 0 (Player constructor 0x48c988..0x48cb21), so
     * it cannot jump in mid-air. An all-zero actor is not a new actor: with jump_since_contact 0
     * and the key held it may jump in mid-air during its first jump_skip_contacts_max ticks.
     * The original keeps plain ints; on the wire (writePacketData 0x48f1c0, readPacketData
     * 0x48f4ac) delay is 7 bits, count 4 bits and the contact timer is clamped to 15 in 4
     * bits. The core does not clamp.
     */
    int jump_delay, jump_since_contact, jump_presses, jump_contact_timer;
} ov_actor_state;

/** One actor's input for a tick (check sizeof against ov_actor_input_size()): raw move (x strafe right, y forward), yaw about +Y, jump. */
typedef struct ov_actor_input {
    double move_x, move_y, yaw;
    int jump;
} ov_actor_input;

/** What a static query reports (written by the host callback; check sizeof against
 *  ov_query_result_size()); error is an OV_QUERY_* code when ok is 0. */
typedef struct ov_query_result {
    int ok;
    int error;
    double position[3];
    int grounded;
    int has_normal;
    double normal[3];
    int has_floor;               /**< Non-zero when floor_y is set: floor height under the swept footprint. */
    double floor_y;
} ov_query_result;

/**
 * Non-mutating static-world query: sweep from origin by displacement.
 * Returns 0 when out was filled, non-zero when the query itself could not run.
 */
typedef int (*ov_static_query_fn)(void *user, const double origin[3], const double displacement[3],
                                  int grounded, ov_query_result *out);

/** Core version, "major.minor.patch". Not the ABI version. */
const char *ov_core_version(void);

/** @brief The C ABI version this library was built with (OV_CORE_ABI_VERSION). A binding must refuse to run when it differs from the one it was written against. */
int ov_core_abi_version(void);

/** @brief sizeof(ov_movement_parameters) as compiled in the library; a binding must refuse to run when its own struct size differs. */
size_t ov_movement_parameters_size(void);

/** @brief sizeof(ov_actor_state) as compiled in the library; a binding must refuse to run when its own struct size differs. */
size_t ov_actor_state_size(void);

/** @brief sizeof(ov_actor_input) as compiled in the library; a binding must refuse to run when its own struct size differs. */
size_t ov_actor_input_size(void);

/** @brief sizeof(ov_query_result) as compiled in the library; a binding must refuse to run when its own struct size differs. */
size_t ov_query_result_size(void);

/** Fills out with the original client defaults. */
void ov_movement_parameters_default(ov_movement_parameters *out);

/**
 * Advances one actor by exactly one 32 ms tick (seconds is the tick length, 0.032;
 * jump counters are in these ticks) in the Godot adapter's order: ground probe,
 * prepare_motion, static certification (floor clamp, landing event, slide
 * retries, reachability; certify_static_motion) with the tick split at each
 * event, post_solve. Player-to-player contacts
 * are solved only in the Godot adapter today, so n must be 1 (OV_ERR_UNSUPPORTED
 * otherwise) and no other actor can block or support the actor.
 * Jump counters in the actor are read and written back (see ov_actor_state); the caller
 * carries them to the next call. The jump key is input.jump, held state, not an edge.
 * Cost: O(1) core work plus a constant number of query calls (at most 6) per actor.
 * On any error the actors are left unchanged.
 */
int ov_move_step(const ov_movement_parameters *parameters, ov_actor_state *actors, size_t n,
                 const ov_actor_input *inputs, double seconds, ov_static_query_fn query, void *user);

/** Opaque terrain height grid (native_core::TerrainSamples). */
typedef struct ov_terrain ov_terrain;

/** Creates an unbound terrain; NULL on allocation failure. Free with ov_terrain_free(). */
ov_terrain *ov_terrain_new(void);

/** Frees a terrain; NULL is allowed. */
void ov_terrain_free(ov_terrain *terrain);

/**
 * Binds a source height grid once; the arrays are copied, so the caller may free them.
 * Units: metres. A world point (x, z) maps to grid column (x - origin_x) / spacing and
 * row (-z - origin_y) / spacing (z is negated: source y runs toward -Z). `heights` is
 * row-major, width * height float32 samples; `flags` is (width - 1) * (height - 1) bytes
 * (bit 0 split on the 45 degree diagonal, bit 1 empty square). `tiled` non-zero repeats
 * the grid with period (dimension - 1) * spacing.
 * Returns OV_OK, or OV_ERR_ARGUMENT for a NULL pointer, an invalid size/spacing, or a
 * terrain that is already bound (left unchanged).
 * Cost: O(S) in the S = width * height + (width - 1) * (height - 1) bytes copied.
 */
int ov_terrain_bind(ov_terrain *terrain, const float *heights, int width, int height,
                    double origin_x, double origin_y, double spacing,
                    const unsigned char *flags, int tiled);

/**
 * Ground height at world (x, z) in metres, bilinear on the source triangles
 * (TerrainBlock::getHeight, Mac 0.7.3 0x227ebc-0x227f28), via native_core::TerrainSamples.
 * Returns OV_OK and sets *out_height; OV_ERR_NO_FLOOR when the point is outside the
 * grid, over an empty square or the terrain is unbound (*out_height untouched);
 * OV_ERR_ARGUMENT for a NULL pointer. Cost: O(1).
 */
int ov_terrain_height_at(const ov_terrain *terrain, double x, double z, double *out_height);

#ifdef __cplusplus
}
#endif
