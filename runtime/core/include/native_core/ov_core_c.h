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

/** Movement parameters; defaults are the 2015 client PlayerData defaults (0x48c2e0). */
typedef struct ov_movement_parameters {
    double run_force, mass, max_forward_speed, max_backward_speed, max_side_speed;
    double air_control, air_acceleration_scale, gravity, jump_velocity, max_fall_speed;
    double resist_speed, max_resist_speed, resist_factor;
    /** Jump timing (native_core::MovementParameters): jump_delay_ticks (default 10, PlayerData
     *  jumpDelay +0x2cc) and jump_skip_contacts_max (default 8, canJump 0x48a139) in ticks of
     *  32 ms; jump_count is the jumps per airborne run (default 1, values below 1 act as 1). */
    int jump_delay_ticks, jump_skip_contacts_max, jump_count;
} ov_movement_parameters;

/** One actor's state; updated in place by ov_move_step(). */
typedef struct ov_actor_state {
    double position[3];
    double velocity[3];          /**< Measured displacement velocity, m/s. */
    double vertical_velocity;
    int grounded, static_grounded, player_grounded, ceiling;
    /** Jump counters (native_core::JumpState), carried between ticks; zero for a new actor.
     *  input.jump is read as the jump key held this tick. */
    int jump_delay, jump_since_contact, jump_presses, jump_contact_timer;
} ov_actor_state;

/** One actor's input for a tick: raw move (x strafe right, y forward), yaw about +Y, jump. */
typedef struct ov_actor_input {
    double move_x, move_y, yaw;
    int jump;
} ov_actor_input;

/** What a static query reports; error is an OV_QUERY_* code when ok is 0. */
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

/** Core version, "major.minor.patch". */
const char *ov_core_version(void);

/** Fills out with the original client defaults. */
void ov_movement_parameters_default(ov_movement_parameters *out);

/**
 * Advances one actor by one tick in the Godot adapter's order: ground probe,
 * prepare_motion, static certification (floor clamp, landing event, slide
 * retries, reachability; certify_static_motion) with the tick split at each
 * event, post_solve. Player-to-player contacts
 * are solved only in the Godot adapter today, so n must be 1 (OV_ERR_UNSUPPORTED
 * otherwise) and no other actor can block or support the actor.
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
