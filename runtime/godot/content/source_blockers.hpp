#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/rid.hpp>
#include <godot_cpp/variant/string.hpp>

#include <cstdint>
#include <vector>

namespace godot {

/** Loads a world's converted source blockers (ClientEditPlayerBlocker and
 * ClientEditVehicleBlocker) into a physics space, the same way for the client
 * and the authority.
 *
 * Original rule: VehicleBlocker::onAdd (0x5104d0) gives the object box
 * (-dx,-dy,0)..(dx,dy,dz) and buildConvex (0x5105f0) a box convex from it.
 * The VehicleBlocker constructor (0x510360) sets type bit 0x00010000 and the
 * PlayerBlocker constructor (0x497cf0; vtables 0x76293c / 0x758e04) adds
 * 0x04000000. A blocker stops players only when its type mask holds the
 * player-blocker bit, so a vehicle blocker never stops a walking player. The
 * converter (converters/packages/source_blockers.py) bakes the box into
 * blockers/blockers.json; the world catalog's "blockers" entry names that file
 * and its sha256.
 *
 * Both sides call collect() and then attach() on their query space: the client
 * on its scene world's space, the authority on its OVInteriorPhysicsWorld
 * space. Player blockers become static box bodies on the given query layer,
 * so OVStaticHullQueries (validate_motion, sweep, contact, top_below) treats
 * them exactly as interior hulls and static meshes and reports the blocker's
 * object id. Vehicle blockers get no body; they are returned for vehicle work.
 *
 * This object owns the bodies and shapes it creates. Release them with reset()
 * (main thread) before the space they were attached to is freed.
 */
class OVSourceBlockers : public RefCounted {
    GDCLASS(OVSourceBlockers, RefCounted)

    std::vector<RID> owned_rids;
    bool attached = false;

    void _notification(int what);
    static void free_rids(std::vector<RID> &rids);

protected:
    static void _bind_methods();

public:
    /** Type bit added by the PlayerBlocker constructor (0x497cf0). */
    static constexpr int64_t PLAYER_BLOCKER_TYPE = 0x04000000;
    /** Type bit set by the VehicleBlocker constructor (0x510360). */
    static constexpr int64_t VEHICLE_BLOCKER_TYPE = 0x00010000;

    /** Reads and verifies the blockers named by world_doc["blockers"].
     *
     * The records file (relative to world_root, the generated sli008/<World>
     * directory) must have schema ovu.source-blockers.v1 and, with
     * verify_hashes, the catalog's records_sha256. Every catalog object whose
     * collision_profile is "blocker" must have exactly one record and every
     * record such an object, with matching class and source_type_mask; class,
     * kind and mask must agree (player 0x04010000, vehicle 0x00010000); the
     * body position and unit quaternion and the box size (> 0) and centre
     * must be finite; the player and vehicle counts must equal the catalog's.
     * A world without blocker objects and without a "blockers" entry yields
     * none.
     *
     * @return {ok, player, vehicle, stats {player, vehicle}} where each entry
     *         is {object_id, class, source_type_mask, transform (Transform3D of
     *         the box centre), size (Vector3, full extents)}, in object_id
     *         order; or {ok=false, error, object_id} on the first failure.
     */
    static Dictionary collect(const Dictionary &world_doc, const String &world_root, bool verify_hashes = true);

    /** Creates one static box body per player blocker in `space`, on
     * `player_layer` with an empty mask; vehicle blockers get none. Call once,
     * on the main thread.
     *
     * @param collected A successful collect() result.
     * @return {ok, body_objects (body RID -> object_id), player_bodies,
     *         vehicle_blockers (the collected vehicle entries)}, or
     *         {ok=false, error}.
     */
    Dictionary attach(const RID &space, const Dictionary &collected, int64_t player_layer);

    /** Frees the owned bodies and shapes on the main thread; false when called
     * from another thread (nothing is freed). */
    bool reset();
    bool is_attached() const { return attached; }
};

} // namespace godot
