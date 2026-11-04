#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/dictionary.hpp>

namespace godot {

/** Verified package, typed chunk cache and local append-only overlay runtime.
 * The class mounts only a caller-supplied PCK after its complete SHA-256 matches
 * the manifest; overlay grants are process-local and default-deny on replay. */
class OVStreamRuntime : public RefCounted {
    GDCLASS(OVStreamRuntime, RefCounted)

    String world_id;
    String base_hash;
    String package_root;
    Dictionary manifest;
    Dictionary assets;
    Dictionary areas;
    Array base_objects;
    Dictionary local_grants;
    Dictionary chunk_cache;
    String overlay_root;

    static String sha256(const PackedByteArray &bytes);
    static PackedByteArray hash_bytes(const PackedByteArray &bytes);
    static uint16_t u16be(const PackedByteArray &bytes, int64_t offset);
    static uint32_t u32be(const PackedByteArray &bytes, int64_t offset);
    static uint64_t u64be(const PackedByteArray &bytes, int64_t offset);
    static bool finite_vector(const Variant &value, int64_t count);
    static bool is_integer_number(const Variant &value);
    static bool normalized_axis_angle(const Array &rotation);
    static Vector3 rotate(const Vector3 &value, const Array &rotation);
    static Vector3 rotate_radians(const Vector3 &value, const Array &rotation);
    static bool mutation_order(const Variant &a, const Variant &b);
    static bool safe_relative(const String &path);
    static bool has_symlink_component(const String &path);

    Dictionary chunk_manifest(const String &key) const;
    bool valid_chunk_entry(const Dictionary &entry, const String &key) const;
    Dictionary decode_transport(const PackedByteArray &transport) const;
    Dictionary decode_chunk_transport(const PackedByteArray &transport, const Dictionary &entry, const String &expected_key) const;
    Dictionary read_overlay_journal(const String &journal_root) const;
    bool validate_sequence(const Array &mutations) const;
    bool validate_and_apply(const Dictionary &mutation, Dictionary &state, Dictionary &seen_objects, bool require_grant) const;
    bool within_permission_area(const Dictionary &mutation) const;
    Array effective_chunk(const String &key, const Array &records) const;
    String journal_path(const String &root, const String &key) const;
    PackedByteArray read_no_symlinks(const String &path) const;
    bool publish_verified_cache(const String &path, const PackedByteArray &transport, const Dictionary &entry) const;
    PackedByteArray encode_transport(const PackedByteArray &payload) const;
    String grant_key(const String &player, const String &area) const;
    String godot_chunk_key(const Array &position) const;

protected:
    static void _bind_methods();

public:
    static constexpr int64_t GRID_SIZE = 256;
    static constexpr int64_t MAX_TRANSPORT_BYTES = 64 * 1024 * 1024;
    static constexpr int64_t MAX_RECORDS = 100000;
    static constexpr int64_t MAX_RECORD_BYTES = 8 * 1024 * 1024;

    bool configure(const String &world, const String &pck_path, const String &expected_base_hash,
                   const Dictionary &package_manifest, const Dictionary &asset_catalog,
                   const Dictionary &permission_areas, const Array &immutable_objects);
    bool grant_area(const String &player_id, const String &area_id);
    bool set_overlay_root(const String &root);
    Dictionary load_chunk(const String &chunk_key, const String &cache_root = "");
    void unload_chunk(const String &chunk_key);
    bool append_overlay(const Dictionary &mutation, const String &journal_root);
    Dictionary replay_overlay(const String &journal_root) const;
    bool export_overlay(const String &journal_root, const String &destination) const;
    bool import_overlay(const PackedByteArray &block, const String &journal_root);

    String get_world_id() const { return world_id; }
    void set_world_id(const String &value) { world_id = value; }
    String get_base_hash() const { return base_hash; }
    void set_base_hash(const String &value) { base_hash = value; }
    String get_package_root() const { return package_root; }
    void set_package_root(const String &value) { package_root = value; }
    Dictionary get_manifest() const { return manifest; }
    void set_manifest(const Dictionary &value) { manifest = value; }
    Dictionary get_assets() const { return assets; }
    void set_assets(const Dictionary &value) { assets = value; }
    Dictionary get_areas() const { return areas; }
    void set_areas(const Dictionary &value) { areas = value; }
    Array get_base_objects() const { return base_objects; }
    void set_base_objects(const Array &value) { base_objects = value; }
    Dictionary get_local_grants() const { return local_grants; }
    void set_local_grants(const Dictionary &value) { local_grants = value; }
    Dictionary get_chunk_cache() const { return chunk_cache; }
    void set_chunk_cache(const Dictionary &value) { chunk_cache = value; }
    String get_overlay_root() const { return overlay_root; }
    void set_overlay_root_property(const String &value) { overlay_root = value; }
};

} // namespace godot
