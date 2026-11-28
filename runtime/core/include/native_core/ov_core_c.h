#pragma once
/**
 * @file ov_core_c.h
 * @brief Plain C interface to the movement core, with no C++ types, so any
 * host (Godot adapter, tests, other languages) can step actors.
 *
 * Units: metres and seconds, Godot axes (forward at yaw 0 is -Z). All doubles.
 * Ownership: the caller owns every array and the query's user pointer; the core
 * keeps nothing between calls except in the opaque objects it creates (ov_terrain,
 * ov_static_world), which copy what they keep.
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
#define OV_CORE_ABI_VERSION 3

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
    OV_ERR_NO_FLOOR = 6,        /**< Terrain query: point outside the grid, over an empty square, or terrain unbound. */
    OV_ERR_WORLD_PHASE = 7,     /**< Static world: an add or bind after ov_static_world_finish(), or a second finish. */
    OV_ERR_MEMORY = 8           /**< Static world: allocation failed; an add may have left its object partly added, so free the world. */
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
     * Jump impulse. Defaults from PlayerData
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

/* ---- Static world (ABI version 3) ------------------------------------------------------------ */

/**
 * @brief Refusal codes of a static world answer (ov_world_answer.error, ov_floor_answer.error).
 *
 * One code per error string of SA OVStaticWorldPolicy (runtime/godot/content/static_authority.cpp,
 * SA:575-650), as native_core::StaticWorldPolicy reports them; ov_world_error_string() gives the
 * string. OV_WORLD_NONE is the code of an ok answer. No other value is returned by this version.
 */
enum {
    OV_WORLD_NONE = 0,
    OV_WORLD_COLLISION_GEOMETRY_UNAVAILABLE = 1, /**< "collision_geometry_unavailable": queried before ov_static_world_finish(). */
    OV_WORLD_NON_FINITE_MOTION = 2,              /**< "non_finite_motion" */
    OV_WORLD_UNKNOWN_WORLD = 3,                  /**< "unknown_world": settle_spawn of a non-finite position. */
    OV_WORLD_WORLD_BOUNDS_EXCEEDED = 4,          /**< "world_bounds_exceeded" */
    OV_WORLD_TERRAIN_STEP_EXCEEDED = 5,          /**< "terrain_step_exceeded" */
    OV_WORLD_TERRAIN_FRAME_UNBOUND = 6,          /**< "terrain_frame_unbound": no terrain was bound. */
    OV_WORLD_TERRAIN_NO_FLOOR = 7,               /**< "terrain_no_floor": an empty terrain square. */
    OV_WORLD_TERRAIN_FOOTPRINT_EXCEEDED = 8,     /**< "terrain_footprint_exceeded": outside the terrain grid. */
    OV_WORLD_STATIC_OBJECT_COLLISION = 9         /**< "static_object_collision" */
};

/**
 * @brief Id index meaning "no id" in ov_world_answer and ov_floor_answer.
 *
 * Object ids cross this ABI as stable indices into the world's id table (see ov_static_world_id()).
 * Index OV_WORLD_ID_TERRAIN is always "terrain" (the floor_source of a terrain floor) and
 * OV_WORLD_ID_UNNAMED_HULL is always "interior_hull" (SA's id for a hull object without an id);
 * an object added with one of those ids gets that index, as SA reports the same string for both.
 */
#define OV_WORLD_NO_ID (-1)
#define OV_WORLD_ID_TERRAIN 0
#define OV_WORLD_ID_UNNAMED_HULL 1

/**
 * @brief Answer of ov_static_world_validate_motion() and ov_static_world_settle_spawn():
 * native_core::WorldAnswer, the Dictionary of SA validate_motion and settle_spawn (SA:589-650).
 *
 * ok: position is the accepted feet position (metres), grounded whether it rests on the floor,
 * floor_y the floor height under it and floor_source the id index of what it stands on
 * (OV_WORLD_ID_TERRAIN or an object); after a slide-off, has_normal, normal and collider name the
 * contact the fall slid along. Refused: error is an OV_WORLD_* code; object_id is the blocker of
 * OV_WORLD_STATIC_OBJECT_COLLISION; has_floor_y and floor_y carry a terrain_step_exceeded floor
 * height; has_normal and normal the contact of a vertical fall that could not slide.
 * Fields an answer does not carry are 0, and id fields OV_WORLD_NO_ID.
 * Check sizeof against ov_world_answer_size().
 */
typedef struct ov_world_answer {
    int ok;
    int error;              /**< OV_WORLD_* code; OV_WORLD_NONE when ok. */
    int object_id;          /**< Id index of the blocker, or OV_WORLD_NO_ID. */
    int grounded;
    int has_floor_y;
    int has_floor_source;
    int floor_source;       /**< Id index, or OV_WORLD_NO_ID when has_floor_source is 0. */
    int has_normal;
    int collider;           /**< Id index of the slide-off contact, or OV_WORLD_NO_ID. */
    double position[3];     /**< Feet, metres; zero when not ok. */
    double floor_y;
    double normal[3];       /**< Unit contact normal when has_normal. */
} ov_world_answer;

/**
 * @brief Answer of ov_static_world_floor_at(): native_core::FloorAnswer, the Dictionary of SA
 * floor_at (SA:575-587).
 *
 * ok: y is the floor height (metres), source the id index of the floor (OV_WORLD_ID_TERRAIN or an
 * object) and, when has_terrain_y, terrain_y the terrain height of the column. Refused: error is
 * OV_WORLD_TERRAIN_STEP_EXCEEDED (has_y with y the terrain height) or a terrain missing-floor
 * code (no height); has_source is 0. Check sizeof against ov_floor_answer_size().
 */
typedef struct ov_floor_answer {
    int ok;
    int error;              /**< OV_WORLD_* code; OV_WORLD_NONE when ok. */
    int has_y;
    int has_source;
    int source;             /**< Id index, or OV_WORLD_NO_ID when has_source is 0. */
    int has_terrain_y;
    double y;
    double terrain_y;
} ov_floor_answer;

/** @brief sizeof(ov_world_answer) as compiled in the library; a binding must refuse to run when its own struct size differs. */
size_t ov_world_answer_size(void);

/** @brief sizeof(ov_floor_answer) as compiled in the library; a binding must refuse to run when its own struct size differs. */
size_t ov_floor_answer_size(void);

/** @brief SA error string of an OV_WORLD_* code ("" for OV_WORLD_NONE); NULL for any other value.
 * The string is static. */
const char *ov_world_error_string(int code);

/**
 * @brief Opaque static world: terrain heights, the static geometry store and the static object
 * boxes under the static movement policy (native_core::TerrainSamples, StaticGeometry,
 * StaticObjectBoxes, StaticWorldPolicy), the core form of SA's static authority.
 *
 * Life cycle: ov_static_world_new(); any number of add_hull, add_mesh, add_box and at most one
 * bind_terrain; ov_static_world_finish() once; then queries; ov_static_world_free().
 * Adds and the bind after finish return OV_ERR_WORLD_PHASE. Queries before finish answer as SA
 * does with nothing bound (collision_geometry_unavailable; floor_at terrain_frame_unbound).
 *
 * Thread safety: building (new, adds, bind, finish) is single-threaded, and no query may run
 * during it. After ov_static_world_finish() returns, the world is read-only: queries,
 * ov_static_world_query(), ov_static_world_id() and ov_static_world_id_count() may run on
 * several threads at once. ov_static_world_free() must not overlap any other call on the world.
 *
 * Ids: every id string given to an add is copied into the world's id table; equal strings share
 * one index. Indices are stable from the add that creates them until ov_static_world_free(), and
 * ov_static_world_id() turns an index back into the string. The caller keeps ownership of the
 * strings it passes and may free them after the call.
 *
 * Transforms: a const double transform[12] is a 3x4 row-major affine matrix: row i is
 * (basis row i, origin component i), so a local point p is placed at
 * (t[0] p.x + t[1] p.y + t[2] p.z + t[3], t[4] p.x + t[5] p.y + t[6] p.z + t[7],
 *  t[8] p.x + t[9] p.y + t[10] p.z + t[11]), the order of Godot's Transform3D::xform.
 *
 * Units: metres, Godot axes (Y up). Positions are actor feet; the body is SA's body box.
 */
typedef struct ov_static_world ov_static_world;

/** Creates an empty world; NULL on allocation failure. Free with ov_static_world_free(). */
ov_static_world *ov_static_world_new(void);

/** Frees a world and its id strings; NULL is allowed. */
void ov_static_world_free(ov_static_world *world);

/**
 * @brief Adds one hull object: the convex hull of @p count local points (x, y, z triples in
 * @p points) placed by @p transform, with id @p object_id (UTF-8, NUL-terminated; "" is reported
 * as "interior_hull"). Each call is its own object of the store.
 * @param out_id when not NULL, receives the id index of object_id.
 * Returns OV_OK; OV_ERR_ARGUMENT, adding nothing, for a NULL pointer, count 0, or a non-finite
 * point, transform value or placed point; OV_ERR_WORLD_PHASE after finish; OV_ERR_MEMORY.
 * Cost: O(count) now; the hull's faces are built by finish().
 */
int ov_static_world_add_hull(ov_static_world *world, const char *object_id, const double *points,
                             size_t count, const double transform[12], int *out_id);

/**
 * @brief Adds one concave mesh object: @p count local triangles (nine doubles each: a, b, c)
 * placed by @p transform, with id @p object_id and the mesh's backface collision flag
 * (non-zero on). Each call is its own object. Placed triangles with squared
 * |(b - a) x (c - a)| below 1e-18 are dropped, as SA world_triangles drops them; the front
 * normal is that of Godot's Plane(a, b, c).
 * @param out_id when not NULL, receives the id index of object_id.
 * Returns OV_OK; OV_ERR_ARGUMENT, adding nothing, for a NULL pointer, count 0, or a non-finite
 * vertex, transform value or placed vertex; OV_ERR_WORLD_PHASE after finish; OV_ERR_MEMORY.
 * Cost: O(count).
 */
int ov_static_world_add_mesh(ov_static_world *world, const char *object_id, const double *triangles,
                             size_t count, const double transform[12], int backface_collision,
                             int *out_id);

/**
 * @brief Adds one static object box, as native_core::StaticObjectBoxes::add takes it (SA
 * OVStaticObjectBoxes::configure, SA:471-503): asset-local bounds with opposite corners
 * @p local_a and @p local_b, placed by rotation about @p axis by @p angle radians, then per-axis
 * @p scale, at @p position. A non-finite or near-zero axis or angle means no rotation; a
 * non-finite scale component means scale (1, 1, 1). An empty @p object_id is allowed (the box still
 * hides later boxes in its cell but is never reported).
 * @param out_id when not NULL, receives the id index of a non-empty object_id, else OV_WORLD_NO_ID.
 * Returns OV_OK; OV_ERR_ARGUMENT, adding nothing, for a NULL pointer, a non-finite position or
 * bound, or a scale component below 1e-6 in magnitude (SA skipped_degenerate_scale);
 * OV_ERR_WORLD_PHASE after finish; OV_ERR_MEMORY. Cost: O(C) for the C 16 m cells it covers.
 */
int ov_static_world_add_box(ov_static_world *world, const char *object_id, const double position[3],
                            const double axis[3], double angle, const double scale[3],
                            const double local_a[3], const double local_b[3], int *out_id);

/**
 * @brief Binds the world's terrain once, with the arguments and rules of ov_terrain_bind(); the
 * arrays are copied. Without a bound terrain the world reads terrain as absent everywhere
 * (terrain_frame_unbound). Returns OV_OK; OV_ERR_ARGUMENT as ov_terrain_bind() (including a second
 * bind); OV_ERR_WORLD_PHASE after finish; OV_ERR_MEMORY.
 */
int ov_static_world_bind_terrain(ov_static_world *world, const float *heights, int width, int height,
                                 double origin_x, double origin_y, double spacing,
                                 const unsigned char *flags, int tiled);

/**
 * @brief Freezes the world (StaticGeometry::build) and binds terrain, store and boxes to the
 * policy. Returns OV_OK; OV_ERR_ARGUMENT for NULL; OV_ERR_WORLD_PHASE when already finished;
 * OV_ERR_MEMORY. Cost: that of StaticGeometry::build().
 */
int ov_static_world_finish(ov_static_world *world);

/**
 * @brief SA validate_motion (native_core::StaticWorldPolicy::validate_motion) of the body moving
 * from @p origin by @p displacement; @p grounded non-zero lets it snap down onto a floor.
 * Returns OV_OK with *out filled (the answer may be a refusal; non-finite input is the refusal
 * non_finite_motion); OV_ERR_ARGUMENT for a NULL pointer; OV_ERR_MEMORY.
 * Cost: that of StaticWorldPolicy::validate_motion.
 */
int ov_static_world_validate_motion(const ov_static_world *world, const double origin[3],
                                    const double displacement[3], int grounded, ov_world_answer *out);

/**
 * @brief SA floor_at (native_core::StaticWorldPolicy::floor_at) of the column (@p x, @p z) with
 * the given probe and hull tops (metres); @p terrain_blocks non-zero lets terrain above
 * @p probe_top refuse. Returns OV_OK with *out filled; OV_ERR_ARGUMENT for a NULL pointer;
 * OV_ERR_MEMORY. Cost: that of StaticWorldPolicy::floor_at.
 */
int ov_static_world_floor_at(const ov_static_world *world, double x, double z, double probe_top,
                             double hull_top, int terrain_blocks, ov_floor_answer *out);

/**
 * @brief SA settle_spawn (native_core::StaticWorldPolicy::settle_spawn) of @p position.
 * Returns OV_OK with *out filled; OV_ERR_ARGUMENT for a NULL pointer; OV_ERR_MEMORY.
 * Cost: that of StaticWorldPolicy::settle_spawn.
 */
int ov_static_world_settle_spawn(const ov_static_world *world, const double position[3],
                                 ov_world_answer *out);

/**
 * @brief An ov_static_query_fn over a static world: pass it to ov_move_step() with the finished
 * world as @p user (const ov_static_world *, cast to void *).
 *
 * Runs ov_static_world_validate_motion() and writes ok, grounded, normal (has_normal) and floor_y
 * (has_floor from has_floor_y); position is the answer's when ok, else @p origin, as the Godot
 * adapter reads a query Dictionary without a position. error is OV_QUERY_STATIC_OBJECT_COLLISION
 * or OV_QUERY_TERRAIN_STEP_EXCEEDED for those refusals and OV_QUERY_INVALID for every other one
 * (ov_query_result has no field for the refusal's code or the collider; ov_move_step() treats every
 * other refusal alike). Returns 0 when out was filled, non-zero for a NULL pointer or a failed
 * allocation. Thread safety: that of the world's queries.
 */
int ov_static_world_query(void *user, const double origin[3], const double displacement[3],
                          int grounded, ov_query_result *out);

/** @brief Id string of id index @p id (UTF-8, NUL-terminated, owned by the world and valid until
 * ov_static_world_free()), or NULL for an unknown index or a NULL world. O(1). */
const char *ov_static_world_id(const ov_static_world *world, int id);

/** @brief Number of id indices in use (indices are 0 .. count - 1); 0 for NULL. */
int ov_static_world_id_count(const ov_static_world *world);

#ifdef __cplusplus
}
#endif
