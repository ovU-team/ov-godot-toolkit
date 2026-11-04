#include "stream_runtime.hpp"

#include <godot_cpp/classes/dir_access.hpp>
#include <godot_cpp/classes/file_access.hpp>
#include <godot_cpp/classes/hashing_context.hpp>
#include <godot_cpp/classes/json.hpp>
#include <godot_cpp/classes/engine.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/basis.hpp>
#include <godot_cpp/variant/packed_byte_array.hpp>
#include <godot_cpp/variant/utility_functions.hpp>
#include <algorithm>
#include <array>
#include <cmath>

namespace godot {
namespace {
constexpr char TRANSPORT_MAGIC[] = "OVZ1";
constexpr char CHUNK_MAGIC[] = "OVCH";
constexpr char RECORD_MAGIC[] = "OVR1";
constexpr int64_t CHUNK_VERSION = 1;

String string_value(const Variant &value) { return value.get_type() == Variant::STRING ? String(value) : String(); }

Variant parse_json(const PackedByteArray &bytes) {
    return JSON::parse_string(bytes.get_string_from_utf8());
}

PackedByteArray utf8(const String &value) {
    return value.to_utf8_buffer();
}

String json_line(const Variant &value) {
    return JSON::stringify(value, "", false, true);
}

template <typename... Args>
Dictionary make_dictionary(const Args &...args) {
    static_assert(sizeof...(args) % 2 == 0);
    const std::array<Variant, sizeof...(args)> values{Variant(args)...};
    Dictionary result;
    for (size_t i = 0; i + 1 < values.size(); i += 2) result[values[i]] = values[i + 1];
    return result;
}

void sort_mutations(Array &mutations) {
    for (int64_t i = 1; i < mutations.size(); ++i) {
        Variant item = mutations[i];
        const Dictionary current = item;
        int64_t j = i;
        while (j > 0) {
            const Dictionary prior = mutations[j - 1];
            const int64_t current_sequence = static_cast<int64_t>(current.get("sequence", -1));
            const int64_t prior_sequence = static_cast<int64_t>(prior.get("sequence", -1));
            const bool before = current_sequence == prior_sequence
                ? String(current.get("mutation_id", "")) < String(prior.get("mutation_id", ""))
                : current_sequence < prior_sequence;
            if (!before) break;
            mutations[j] = mutations[j - 1];
            --j;
        }
        mutations[j] = item;
    }
}

void sort_records(Array &records) {
    for (int64_t i = 1; i < records.size(); ++i) {
        Variant item = records[i];
        const String id = String(Dictionary(item).get("object_id", ""));
        int64_t j = i;
        while (j > 0 && id < String(Dictionary(records[j - 1]).get("object_id", ""))) {
            records[j] = records[j - 1];
            --j;
        }
        records[j] = item;
    }
}

} // namespace

void OVStreamRuntime::_bind_methods() {
    ClassDB::bind_method(D_METHOD("configure", "world", "pck_path", "expected_base_hash", "package_manifest", "asset_catalog", "permission_areas", "immutable_objects"), &OVStreamRuntime::configure);
    ClassDB::bind_method(D_METHOD("grant_area", "player_id", "area_id"), &OVStreamRuntime::grant_area);
    ClassDB::bind_method(D_METHOD("set_overlay_root", "root"), &OVStreamRuntime::set_overlay_root);
    ClassDB::bind_method(D_METHOD("load_chunk", "chunk_key", "cache_root"), &OVStreamRuntime::load_chunk, DEFVAL(String()));
    ClassDB::bind_method(D_METHOD("unload_chunk", "chunk_key"), &OVStreamRuntime::unload_chunk);
    ClassDB::bind_method(D_METHOD("append_overlay", "mutation", "journal_root"), &OVStreamRuntime::append_overlay);
    ClassDB::bind_method(D_METHOD("replay_overlay", "journal_root"), &OVStreamRuntime::replay_overlay);
    ClassDB::bind_method(D_METHOD("export_overlay", "journal_root", "destination"), &OVStreamRuntime::export_overlay);
    ClassDB::bind_method(D_METHOD("import_overlay", "block", "journal_root"), &OVStreamRuntime::import_overlay);
    ClassDB::bind_method(D_METHOD("get_world_id"), &OVStreamRuntime::get_world_id);
    ClassDB::bind_method(D_METHOD("set_world_id", "value"), &OVStreamRuntime::set_world_id);
    ClassDB::bind_method(D_METHOD("get_base_hash"), &OVStreamRuntime::get_base_hash);
    ClassDB::bind_method(D_METHOD("set_base_hash", "value"), &OVStreamRuntime::set_base_hash);
    ClassDB::bind_method(D_METHOD("get_package_root"), &OVStreamRuntime::get_package_root);
    ClassDB::bind_method(D_METHOD("set_package_root", "value"), &OVStreamRuntime::set_package_root);
    ClassDB::bind_method(D_METHOD("get_manifest"), &OVStreamRuntime::get_manifest);
    ClassDB::bind_method(D_METHOD("set_manifest", "value"), &OVStreamRuntime::set_manifest);
    ClassDB::bind_method(D_METHOD("get_assets"), &OVStreamRuntime::get_assets);
    ClassDB::bind_method(D_METHOD("set_assets", "value"), &OVStreamRuntime::set_assets);
    ClassDB::bind_method(D_METHOD("get_areas"), &OVStreamRuntime::get_areas);
    ClassDB::bind_method(D_METHOD("set_areas", "value"), &OVStreamRuntime::set_areas);
    ClassDB::bind_method(D_METHOD("get_base_objects"), &OVStreamRuntime::get_base_objects);
    ClassDB::bind_method(D_METHOD("set_base_objects", "value"), &OVStreamRuntime::set_base_objects);
    ClassDB::bind_method(D_METHOD("get_local_grants"), &OVStreamRuntime::get_local_grants);
    ClassDB::bind_method(D_METHOD("set_local_grants", "value"), &OVStreamRuntime::set_local_grants);
    ClassDB::bind_method(D_METHOD("get_chunk_cache"), &OVStreamRuntime::get_chunk_cache);
    ClassDB::bind_method(D_METHOD("set_chunk_cache", "value"), &OVStreamRuntime::set_chunk_cache);
    ClassDB::bind_method(D_METHOD("get_overlay_root"), &OVStreamRuntime::get_overlay_root);
    ClassDB::bind_method(D_METHOD("set_overlay_root_property", "value"), &OVStreamRuntime::set_overlay_root_property);

    ADD_PROPERTY(PropertyInfo(Variant::STRING, "world_id"), "set_world_id", "get_world_id");
    ADD_PROPERTY(PropertyInfo(Variant::STRING, "base_hash"), "set_base_hash", "get_base_hash");
    ADD_PROPERTY(PropertyInfo(Variant::STRING, "package_root"), "set_package_root", "get_package_root");
    ADD_PROPERTY(PropertyInfo(Variant::DICTIONARY, "manifest"), "set_manifest", "get_manifest");
    ADD_PROPERTY(PropertyInfo(Variant::DICTIONARY, "assets"), "set_assets", "get_assets");
    ADD_PROPERTY(PropertyInfo(Variant::DICTIONARY, "areas"), "set_areas", "get_areas");
    ADD_PROPERTY(PropertyInfo(Variant::ARRAY, "base_objects"), "set_base_objects", "get_base_objects");
    ADD_PROPERTY(PropertyInfo(Variant::DICTIONARY, "local_grants"), "set_local_grants", "get_local_grants");
    ADD_PROPERTY(PropertyInfo(Variant::DICTIONARY, "chunk_cache"), "set_chunk_cache", "get_chunk_cache");
    ADD_PROPERTY(PropertyInfo(Variant::STRING, "overlay_root"), "set_overlay_root_property", "get_overlay_root");
    BIND_CONSTANT(GRID_SIZE);
    BIND_CONSTANT(MAX_TRANSPORT_BYTES);
    BIND_CONSTANT(MAX_RECORDS);
    BIND_CONSTANT(MAX_RECORD_BYTES);
}

String OVStreamRuntime::sha256(const PackedByteArray &bytes) { return hash_bytes(bytes).hex_encode(); }

PackedByteArray OVStreamRuntime::hash_bytes(const PackedByteArray &bytes) {
    Ref<HashingContext> context;
    context.instantiate();
    context->start(HashingContext::HASH_SHA256);
    context->update(bytes);
    return context->finish();
}

uint16_t OVStreamRuntime::u16be(const PackedByteArray &data, int64_t offset) {
    return (static_cast<uint16_t>(data[offset]) << 8) | data[offset + 1];
}

uint32_t OVStreamRuntime::u32be(const PackedByteArray &data, int64_t offset) {
    return (static_cast<uint32_t>(data[offset]) << 24) | (static_cast<uint32_t>(data[offset + 1]) << 16) |
           (static_cast<uint32_t>(data[offset + 2]) << 8) | data[offset + 3];
}

uint64_t OVStreamRuntime::u64be(const PackedByteArray &data, int64_t offset) {
    uint64_t result = 0;
    for (int64_t i = 0; i < 8; ++i) result = (result << 8) | data[offset + i];
    return result;
}

bool OVStreamRuntime::finite_vector(const Variant &value, int64_t count) {
    if (value.get_type() != Variant::ARRAY) return false;
    const Array array = value;
    if (array.size() != count) return false;
    for (int64_t i = 0; i < array.size(); ++i) {
        const Variant item = array[i];
        if ((item.get_type() != Variant::INT && item.get_type() != Variant::FLOAT) || !std::isfinite(static_cast<double>(item))) return false;
    }
    return true;
}

bool OVStreamRuntime::is_integer_number(const Variant &value) {
    if (value.get_type() != Variant::INT && value.get_type() != Variant::FLOAT) return false;
    const double number = value;
    return std::isfinite(number) && std::floor(number) == number;
}

bool OVStreamRuntime::normalized_axis_angle(const Array &rotation) {
    if (rotation.size() != 4) return false;
    const Vector3 axis(static_cast<double>(rotation[0]), static_cast<double>(rotation[1]), static_cast<double>(rotation[2]));
    if (axis.length_squared() < 1e-12) return std::abs(static_cast<double>(rotation[3])) < 1e-9;
    return std::abs(axis.length() - 1.0) <= 1e-4;
}

Vector3 OVStreamRuntime::rotate(const Vector3 &value, const Array &rotation) {
    const Vector3 axis(static_cast<double>(rotation[0]), static_cast<double>(rotation[1]), static_cast<double>(rotation[2]));
    const double angle = static_cast<double>(rotation[3]);
    if (axis.length_squared() < 1e-12 || std::abs(angle) < 1e-9) return value;
    return Basis(axis.normalized(), Math::deg_to_rad(angle)).xform(value);
}

Vector3 OVStreamRuntime::rotate_radians(const Vector3 &value, const Array &rotation) {
    const Vector3 axis(static_cast<double>(rotation[0]), static_cast<double>(rotation[1]), static_cast<double>(rotation[2]));
    const double angle = static_cast<double>(rotation[3]);
    if (axis.length_squared() < 1e-12 || std::abs(angle) < 1e-12) return value;
    return Basis(axis.normalized(), angle).xform(value);
}

bool OVStreamRuntime::mutation_order(const Variant &left, const Variant &right) {
    const Dictionary a = left;
    const Dictionary b = right;
    const int64_t as = static_cast<int64_t>(a.get("sequence", -1));
    const int64_t bs = static_cast<int64_t>(b.get("sequence", -1));
    if (as == bs) return String(a.get("mutation_id", "")) < String(b.get("mutation_id", ""));
    return as < bs;
}

bool OVStreamRuntime::safe_relative(const String &path) {
    return !path.is_empty() && !path.is_absolute_path() && !path.contains("..") && !path.contains("\\") && !path.begins_with("/");
}

bool OVStreamRuntime::has_symlink_component(const String &path) {
    const String absolute = path.simplify_path();
    const PackedStringArray components = absolute.trim_prefix("/").split("/", false);
    Ref<DirAccess> root = DirAccess::open("/");
    if (root.is_null()) return true;
    String walking = "/";
    for (int64_t i = 0; i < components.size(); ++i) {
        walking = walking.path_join(components[i]);
        if (root->is_link(walking)) return true;
    }
    return false;
}

bool OVStreamRuntime::configure(const String &world, const String &pck_path, const String &expected_base_hash,
                               const Dictionary &package_manifest, const Dictionary &asset_catalog,
                               const Dictionary &permission_areas, const Array &immutable_objects) {
    world_id = world;
    base_hash = expected_base_hash;
    manifest = package_manifest;
    assets = asset_catalog;
    areas = permission_areas;
    base_objects = immutable_objects.duplicate(true);
    package_root = pck_path.get_base_dir();
    if (manifest.get("world_id", Variant()) != world_id || manifest.get("base_hash", Variant()) != base_hash || manifest.get("base_package_sha256", Variant()) != base_hash) return false;
    const PackedByteArray bytes = FileAccess::get_file_as_bytes(pck_path);
    if (bytes.is_empty() || sha256(bytes) != base_hash) return false;
    Object *project_settings = Engine::get_singleton()->get_singleton("ProjectSettings");
    return project_settings != nullptr && bool(project_settings->call("load_resource_pack", pck_path, true));
}

bool OVStreamRuntime::grant_area(const String &player_id, const String &area_id) {
    if (player_id.is_empty() || !areas.has(area_id)) return false;
    local_grants[grant_key(player_id, area_id)] = true;
    return true;
}

bool OVStreamRuntime::set_overlay_root(const String &root) {
    if (root.is_empty() || root.contains("..")) return false;
    overlay_root = root.simplify_path();
    return true;
}

String OVStreamRuntime::grant_key(const String &player, const String &area) const { return player + String(":") + area; }

String OVStreamRuntime::godot_chunk_key(const Array &position) const {
    return String::num_int64(static_cast<int64_t>(std::floor(static_cast<double>(position[0]) / GRID_SIZE))) + ":" +
           String::num_int64(static_cast<int64_t>(std::floor(-static_cast<double>(position[2]) / GRID_SIZE)));
}

Dictionary OVStreamRuntime::chunk_manifest(const String &key) const {
    const Array chunks = manifest.get("chunks", Array());
    for (int64_t i = 0; i < chunks.size(); ++i) {
        if (chunks[i].get_type() != Variant::DICTIONARY) continue;
        const Dictionary entry = chunks[i];
        if (entry.get("chunk_key", Variant()) == key) return entry;
    }
    return Dictionary();
}

bool OVStreamRuntime::valid_chunk_entry(const Dictionary &entry, const String &key) const {
    static const char *fields[] = {"world_id", "base_hash", "chunk_key", "resource_hashes", "uncompressed_bytes", "payload_sha256", "transport_sha256", "dependencies"};
    if (entry.size() != 8) return false;
    for (const char *field : fields) if (!entry.has(field)) return false;
    if (entry.get("world_id", Variant()) != world_id || entry.get("base_hash", Variant()) != base_hash || entry.get("chunk_key", Variant()) != key) return false;
    const Variant size = entry["uncompressed_bytes"];
    if (!is_integer_number(size) || static_cast<int64_t>(size) < 0 || static_cast<int64_t>(size) > MAX_TRANSPORT_BYTES) return false;
    for (const char *field : {"payload_sha256", "transport_sha256"}) {
        const String digest = entry[field];
        if (digest.length() != 64 || digest.to_lower() != digest || !digest.is_valid_hex_number(false)) return false;
    }
    const Variant hashes_value = entry["resource_hashes"];
    const Variant dependencies_value = entry["dependencies"];
    if (hashes_value.get_type() != Variant::DICTIONARY || dependencies_value.get_type() != Variant::ARRAY) return false;
    const Dictionary hashes = hashes_value;
    const Array dependencies = dependencies_value;
    if (dependencies.size() != hashes.size()) return false;
    Array sorted = dependencies.duplicate();
    sorted.sort();
    if (sorted != dependencies) return false;
    for (int64_t i = 0; i < dependencies.size(); ++i) {
        const String dep = dependencies[i];
        if (!hashes.has(dep)) return false;
        const String resource_hash = hashes[dep];
        if (resource_hash.length() != 64 || resource_hash.to_lower() != resource_hash || !resource_hash.is_valid_hex_number(false)) return false;
    }
    return true;
}

Dictionary OVStreamRuntime::decode_transport(const PackedByteArray &transport) const {
    if (transport.size() < 44 || transport.size() > MAX_TRANSPORT_BYTES || transport.slice(0, 4).get_string_from_ascii() != TRANSPORT_MAGIC) return make_dictionary("ok", false, "error", "bad_transport_magic_or_size");
    const uint64_t expected_size = u64be(transport, 4);
    if (expected_size > MAX_TRANSPORT_BYTES) return make_dictionary("ok", false, "error", "decompressed_size_limit_exceeded");
    const String expected_hash = transport.slice(12, 44).hex_encode();
    const PackedByteArray payload = transport.slice(44).decompress(static_cast<int64_t>(expected_size), FileAccess::COMPRESSION_ZSTD);
    if (payload.size() != static_cast<int64_t>(expected_size) || sha256(payload) != expected_hash) return make_dictionary("ok", false, "error", "transport_integrity_failed");
    return make_dictionary("ok", true, "payload", payload);
}

Dictionary OVStreamRuntime::decode_chunk_transport(const PackedByteArray &transport, const Dictionary &entry, const String &expected_key) const {
    if (transport.size() > MAX_TRANSPORT_BYTES || sha256(transport) != string_value(entry.get("transport_sha256", Variant()))) return make_dictionary("ok", false, "error", "transport_hash_or_size_mismatch");
    const Dictionary decoded = decode_transport(transport);
    if (!bool(decoded.get("ok", false))) return decoded;
    const PackedByteArray binary = decoded["payload"];
    if (binary.size() < 14 || binary.slice(0, 4).get_string_from_ascii() != CHUNK_MAGIC) return make_dictionary("ok", false, "error", "bad_chunk_magic");
    const uint16_t version = u16be(binary, 4);
    const uint32_t header_size = u32be(binary, 6);
    if (version != CHUNK_VERSION || header_size > 65536 || 10LL + header_size + 4 > binary.size()) return make_dictionary("ok", false, "error", "bad_chunk_header");
    const Variant header_value = parse_json(binary.slice(10, 10 + header_size));
    if (header_value.get_type() != Variant::DICTIONARY) return make_dictionary("ok", false, "error", "invalid_chunk_header_json");
    const Dictionary header = header_value;
    if (header.get("magic", Variant()) != CHUNK_MAGIC || static_cast<int64_t>(header.get("version", -1)) != CHUNK_VERSION) return make_dictionary("ok", false, "error", "chunk_header_identity_mismatch");
    const uint32_t payload_length = u32be(binary, 10 + header_size);
    const PackedByteArray payload = binary.slice(14 + header_size);
    if (payload_length > MAX_TRANSPORT_BYTES || payload_length != payload.size() || payload.size() != static_cast<int64_t>(header.get("uncompressed_bytes", -1)) || sha256(payload) != string_value(header.get("payload_sha256", Variant()))) return make_dictionary("ok", false, "error", "chunk_payload_integrity_failed");
    if (header.get("world_id", Variant()) != world_id || header.get("base_hash", Variant()) != base_hash || header.get("chunk_key", Variant()) != expected_key || header.get("resource_hashes", Variant()) != entry.get("resource_hashes", Dictionary()) || header.get("dependencies", Variant()) != entry.get("dependencies", Array()) || header.get("uncompressed_bytes", Variant()) != entry.get("uncompressed_bytes", Variant()) || header.get("payload_sha256", Variant()) != entry.get("payload_sha256", Variant())) return make_dictionary("ok", false, "error", "chunk_manifest_header_mismatch");
    if (payload.size() < 8 || payload.slice(0, 4).get_string_from_ascii() != RECORD_MAGIC) return make_dictionary("ok", false, "error", "invalid_typed_record_payload");
    const uint32_t count = u32be(payload, 4);
    if (count > MAX_RECORDS) return make_dictionary("ok", false, "error", "record_count_limit_exceeded");
    int64_t cursor = 8;
    Array records;
    Dictionary seen;
    String previous;
    for (uint32_t i = 0; i < count; ++i) {
        if (cursor + 6 > payload.size()) return make_dictionary("ok", false, "error", "truncated_typed_record");
        const uint16_t record_type = u16be(payload, cursor);
        const uint32_t record_size = u32be(payload, cursor + 2);
        cursor += 6;
        if (record_type != 1 || record_size > MAX_RECORD_BYTES || cursor + record_size > payload.size()) return make_dictionary("ok", false, "error", "unknown_or_truncated_typed_record");
        const Variant record_value = parse_json(payload.slice(cursor, cursor + record_size));
        if (record_value.get_type() != Variant::DICTIONARY) return make_dictionary("ok", false, "error", "invalid_typed_record_json");
        const Dictionary record = record_value;
        const String object_id = String(record.get("object_id", ""));
        if (object_id.is_empty() || seen.has(object_id) || (!previous.is_empty() && object_id <= previous) || record.get("world_id", Variant()) != world_id || record.get("chunk_key", Variant()) != expected_key) return make_dictionary("ok", false, "error", "invalid_or_unstable_chunk_membership");
        seen[object_id] = true;
        previous = object_id;
        records.push_back(record);
        cursor += record_size;
    }
    if (cursor != payload.size()) return make_dictionary("ok", false, "error", "typed_record_trailing_bytes");
    return make_dictionary("ok", true, "header", header, "records", records);
}

Dictionary OVStreamRuntime::load_chunk(const String &chunk_key, const String &cache_root) {
    if (chunk_cache.has(chunk_key)) return make_dictionary("ok", true, "chunk_key", chunk_key, "records", Array(chunk_cache[chunk_key]).duplicate(true), "cached", true);
    const Dictionary entry = chunk_manifest(chunk_key);
    const Dictionary chunk_files = manifest.get("chunk_files", Dictionary());
    const Dictionary file_info = chunk_files.get(chunk_key, Dictionary());
    if (entry.is_empty() || file_info.is_empty() || !valid_chunk_entry(entry, chunk_key)) return make_dictionary("ok", false, "error", "unknown_chunk");
    const String relative = String(file_info.get("transport", ""));
    if (!safe_relative(relative)) return make_dictionary("ok", false, "error", "unsafe_chunk_path");
    const String source_path = package_root.path_join(relative);
    String cache_path;
    PackedByteArray transport;
    bool from_disk_cache = false;
    if (!cache_root.is_empty()) {
        cache_path = cache_root.path_join(world_id).path_join(chunk_key.replace(":", "_") + ".ovz");
        transport = read_no_symlinks(cache_path);
        if (!transport.is_empty()) {
            const Dictionary cached = decode_chunk_transport(transport, entry, chunk_key);
            if (bool(cached.get("ok", false))) from_disk_cache = true;
            else transport.clear();
        }
    }
    if (transport.is_empty()) transport = read_no_symlinks(source_path);
    if (transport.is_empty()) return make_dictionary("ok", false, "error", "transport_missing_or_symlinked");
    const Dictionary result = decode_chunk_transport(transport, entry, chunk_key);
    if (!bool(result.get("ok", false))) return result;
    const Array records = result["records"];
    if (static_cast<int64_t>(file_info.get("record_count", -1)) != records.size()) return make_dictionary("ok", false, "error", "manifest_record_count_mismatch");
    if (!cache_root.is_empty() && !from_disk_cache && !publish_verified_cache(cache_path, transport, entry)) return make_dictionary("ok", false, "error", "verified_cache_publish_failed");
    const Array effective = effective_chunk(chunk_key, records);
    chunk_cache[chunk_key] = effective;
    return make_dictionary("ok", true, "chunk_key", chunk_key, "records", effective.duplicate(true), "cached", from_disk_cache, "header", result["header"]);
}

void OVStreamRuntime::unload_chunk(const String &chunk_key) { chunk_cache.erase(chunk_key); }

PackedByteArray OVStreamRuntime::read_no_symlinks(const String &path) const {
    const String absolute = path.simplify_path();
    if (has_symlink_component(absolute) || !FileAccess::file_exists(absolute)) return PackedByteArray();
    Ref<FileAccess> file = FileAccess::open(absolute, FileAccess::READ);
    if (file.is_null() || file->get_length() > MAX_TRANSPORT_BYTES) return PackedByteArray();
    return file->get_buffer(file->get_length());
}

bool OVStreamRuntime::publish_verified_cache(const String &path, const PackedByteArray &transport, const Dictionary &entry) const {
    const String temporary = path + String(".tmp");
    if (has_symlink_component(path) || has_symlink_component(temporary) || sha256(transport) != string_value(entry.get("transport_sha256", Variant())) || !bool(decode_chunk_transport(transport, entry, entry.get("chunk_key", "")).get("ok", false))) return false;
    const String directory = path.get_base_dir();
    if (DirAccess::make_dir_recursive_absolute(directory) != OK && !DirAccess::dir_exists_absolute(directory)) return false;
    Ref<FileAccess> file = FileAccess::open(temporary, FileAccess::WRITE);
    if (file.is_null()) return false;
    file->store_buffer(transport);
    file->flush();
    file.unref();
    const PackedByteArray written = FileAccess::get_file_as_bytes(temporary);
    if (sha256(written) != string_value(entry.get("transport_sha256", Variant()))) {
        DirAccess::remove_absolute(temporary);
        return false;
    }
    return DirAccess::rename_absolute(temporary, path) == OK;
}

String OVStreamRuntime::journal_path(const String &root, const String &key) const {
    const PackedStringArray parts = key.split(":");
    if (parts.size() != 2 || key.contains("..") || key.contains("/") || key.contains("\\")) return String();
    return root.path_join(world_id).path_join(key.replace(":", "_") + ".jsonl").simplify_path();
}

Dictionary OVStreamRuntime::read_overlay_journal(const String &journal_root) const {
    const String directory_path = journal_root.path_join(world_id);
    if (!DirAccess::dir_exists_absolute(directory_path)) return make_dictionary("ok", true, "mutations", Array());
    Ref<DirAccess> directory = DirAccess::open(directory_path);
    if (directory.is_null()) return make_dictionary("ok", false, "error", "overlay_directory_open_failed");
    Array mutations;
    Dictionary seen;
    if (directory->list_dir_begin() != OK) return make_dictionary("ok", false, "error", "overlay_directory_open_failed");
    String filename = directory->get_next();
    while (!filename.is_empty()) {
        if (!directory->current_is_dir() && filename.ends_with(".jsonl")) {
            const String chunk_name = filename.trim_suffix(".jsonl");
            if (chunk_name.contains("..") || chunk_name.contains("/") || chunk_name.contains("\\")) {
                directory->list_dir_end();
                return make_dictionary("ok", false, "error", "unsafe_overlay_journal_name");
            }
            const PackedByteArray bytes = read_no_symlinks(directory_path.path_join(filename));
            if (bytes.is_empty()) {
                directory->list_dir_end();
                return make_dictionary("ok", false, "error", "overlay_journal_read_failed");
            }
            const PackedStringArray lines = bytes.get_string_from_utf8().split("\n", false);
            for (int64_t i = 0; i < lines.size(); ++i) {
                const Variant value = JSON::parse_string(lines[i]);
                if (value.get_type() != Variant::DICTIONARY) {
                    directory->list_dir_end();
                    return make_dictionary("ok", false, "error", "corrupt_overlay_record");
                }
                const Dictionary mutation = value;
                const String mutation_id = String(mutation.get("mutation_id", ""));
                if (String(mutation.get("chunk_key", "")).replace(":", "_") != chunk_name || mutation_id.is_empty() || seen.has(mutation_id)) {
                    directory->list_dir_end();
                    return make_dictionary("ok", false, "error", "duplicate_or_misfiled_overlay_record");
                }
                if (mutation.get("world_id", Variant()) != world_id || mutation.get("base_hash", Variant()) != base_hash) {
                    directory->list_dir_end();
                    return make_dictionary("ok", false, "error", "wrong_overlay_base");
                }
                seen[mutation_id] = true;
                mutations.push_back(mutation);
            }
        }
        filename = directory->get_next();
    }
    directory->list_dir_end();
    sort_mutations(mutations);
    return make_dictionary("ok", true, "mutations", mutations);
}

bool OVStreamRuntime::validate_sequence(const Array &mutations) const {
    Dictionary state;
    Dictionary seen_objects;
    for (int64_t i = 0; i < base_objects.size(); ++i) {
        if (base_objects[i].get_type() != Variant::DICTIONARY) return false;
        const Dictionary raw = base_objects[i];
        const String object_id = String(raw.get("object_id", ""));
        if (object_id.is_empty() || seen_objects.has(object_id)) return false;
        state[object_id] = raw.duplicate(true);
        seen_objects[object_id] = true;
    }
    for (int64_t i = 0; i < mutations.size(); ++i) {
        if (mutations[i].get_type() != Variant::DICTIONARY || !validate_and_apply(mutations[i], state, seen_objects, true)) return false;
    }
    return true;
}

bool OVStreamRuntime::validate_and_apply(const Dictionary &mutation, Dictionary &state, Dictionary &seen_objects, bool require_grant) const {
    static const char *required[] = {"world_id", "base_hash", "chunk_key", "mutation_id", "player_id", "permission_area_id", "asset_id", "transform", "action", "sequence"};
    for (const char *key : required) if (!mutation.has(key)) return false;
    for (const char *key : {"world_id", "base_hash", "chunk_key", "mutation_id", "player_id", "permission_area_id", "asset_id"}) {
        if (mutation[key].get_type() != Variant::STRING || String(mutation[key]).is_empty()) return false;
    }
    const String action = mutation["action"];
    if (mutation["action"].get_type() != Variant::STRING || mutation.get("world_id", Variant()) != world_id || mutation.get("base_hash", Variant()) != base_hash || !is_integer_number(mutation["sequence"]) || static_cast<double>(mutation["sequence"]) < 0.0 || (action != "place" && action != "remove")) return false;
    const String asset_id = mutation["asset_id"];
    if (!assets.has(asset_id)) return false;
    const Variant transform_value = mutation["transform"];
    if (transform_value.get_type() != Variant::DICTIONARY) return false;
    const Dictionary transform = transform_value;
    if (transform.size() != 3 || !transform.has("position") || !transform.has("rotation") || !transform.has("scale")) return false;
    const Variant position_value = transform["position"];
    const Variant rotation_value = transform["rotation"];
    const Variant scale_value = transform["scale"];
    if (!finite_vector(position_value, 3) || !finite_vector(rotation_value, 4) || !finite_vector(scale_value, 3)) return false;
    const Array position = position_value;
    const Array rotation = rotation_value;
    const Array scale = scale_value;
    bool producer_rotation = false;
    const Dictionary permission_area = areas.get(mutation.get("permission_area_id", Variant()), Dictionary());
    const Dictionary placement_asset = assets.get(asset_id, Dictionary());
    const Dictionary placement_bounds = placement_asset.get("bounds", Dictionary());
    producer_rotation = permission_area.get("coordinate_space", Variant()) == "godot_world" &&
                        permission_area.get("status", Variant()) == "verified_source_transform" &&
                        placement_bounds.get("space", Variant()) == "asset_local" &&
                        placement_bounds.has("godot_min") && placement_bounds.has("godot_max") &&
                        placement_asset.has("source_sha256");
    const Vector3 rotation_axis(static_cast<double>(rotation[0]), static_cast<double>(rotation[1]), static_cast<double>(rotation[2]));
    const bool valid_rotation = producer_rotation
        ? (rotation_axis.length_squared() < 1e-12
            ? std::abs(static_cast<double>(rotation[3])) < 1e-9
            : std::abs(rotation_axis.length() - 1.0) <= 1e-4)
        : normalized_axis_angle(rotation);
    if (scale.has(0.0) || !valid_rotation) return false;
    const String key = mutation["chunk_key"];
    if (key != godot_chunk_key(position)) return false;
    const String player = mutation["player_id"];
    const String area_id = mutation["permission_area_id"];
    if (require_grant && !bool(local_grants.get(grant_key(player, area_id), false))) return false;
    if (action == "place") {
        const String object_id = mutation.get("object_id", mutation["mutation_id"]);
        if (seen_objects.has(object_id) || !within_permission_area(mutation)) return false;
        Dictionary placed = mutation.duplicate(true);
        placed["object_id"] = object_id;
        placed["owner_player_id"] = player;
        state[object_id] = placed;
        seen_objects[object_id] = true;
        return true;
    }
    const String target_id = mutation.get("object_id", mutation.get("target_mutation_id", ""));
    if (!state.has(target_id)) return false;
    const Dictionary target = state[target_id];
    if (target.get("world_id", world_id) != world_id || target.get("chunk_key", Variant()) != key || target.get("asset_id", Variant()) != asset_id || target.get("permission_area_id", Variant()) != area_id || target.get("transform", Variant()) != transform_value) return false;
    const String owner = String(target.get("owner_player_id", ""));
    if (!owner.is_empty() && owner != player) return false;
    if (!within_permission_area(mutation)) return false;
    state.erase(target_id);
    return true;
}

bool OVStreamRuntime::within_permission_area(const Dictionary &mutation) const {
    const auto finite_vector3 = [](const Vector3 &value) {
        return std::isfinite(static_cast<double>(value.x)) &&
               std::isfinite(static_cast<double>(value.y)) &&
               std::isfinite(static_cast<double>(value.z));
    };
    const String area_id = mutation["permission_area_id"];
    if (!areas.has(area_id)) return false;
    const Dictionary area = areas[area_id];
    const Dictionary asset = assets[mutation["asset_id"]];
    const Dictionary bounds = asset.get("bounds", Dictionary());

    // Legacy callers provide degree-based oriented boxes. The producer schema
    // is selected only as a complete area+asset pair; SLI-007 source transforms
    // use radians and its catalog preserves the exact HomeArea oriented box.
    const bool producer_area = area.get("coordinate_space", Variant()) == "godot_world" &&
                               area.get("status", Variant()) == "verified_source_transform";
    const bool legacy_area = area.get("coordinate_frame", Variant()) == "godot" &&
                             area.get("status", Variant()) == "verified";
    const bool producer_bounds = bounds.get("space", Variant()) == "asset_local" &&
                                 bounds.has("godot_min") && bounds.has("godot_max") &&
                                 asset.has("source_sha256");
    const bool legacy_bounds = bounds.get("coordinate_frame", Variant()) == "godot" &&
                               bounds.has("min") && bounds.has("max");
    if (producer_area != producer_bounds || (producer_area && legacy_bounds) ||
        (legacy_area && producer_bounds) || (!producer_area && !legacy_area) ||
        (!producer_bounds && !legacy_bounds)) return false;
    if (producer_area) {
        const String source_digest = asset.get("source_sha256", "");
        if (source_digest.length() != 64 || source_digest.to_lower() != source_digest ||
            !source_digest.is_valid_hex_number(false) || !area.has("source_object_id") ||
            (area.get("source_transform", Variant()).get_type() != Variant::DICTIONARY &&
             area.get("transform", Variant()).get_type() != Variant::DICTIONARY)) return false;
    }

    Array minimum;
    Array maximum;
    Vector3 area_center;
    Vector3 area_half_extents;
    Array area_rotation;
    Array basis_rows;
    bool producer_geometry = false;

    if (producer_area) {
        const Dictionary oriented = area.get("oriented_box", Dictionary());
        const Dictionary area_bounds = area.get("bounds", Dictionary());
        const Variant area_min_value = area_bounds.get("godot_min", Variant());
        const Variant area_max_value = area_bounds.get("godot_max", Variant());
        if (oriented.get("space", Variant()) != "godot_world" ||
            !finite_vector(oriented.get("center", Variant()), 3) ||
            !finite_vector(area_min_value, 3) ||
            !finite_vector(area_max_value, 3) ||
            !finite_vector(oriented.get("half_extents", Variant()), 3) ||
            !finite_vector(bounds.get("godot_min", Variant()), 3) ||
            !finite_vector(bounds.get("godot_max", Variant()), 3) ||
            !finite_vector(oriented.get("quaternion_xyzw", Variant()), 4)) return false;

        const Variant rows_value = oriented.get("basis_rows", Variant());
        const Variant columns_value = oriented.get("basis_columns", Variant());
        if (rows_value.get_type() != Variant::ARRAY || columns_value.get_type() != Variant::ARRAY) return false;
        basis_rows = rows_value;
        const Array basis_columns = columns_value;
        if (basis_rows.size() != 3 || basis_columns.size() != 3) return false;
        for (int64_t row = 0; row < 3; ++row) {
            if (!finite_vector(basis_rows[row], 3) || !finite_vector(basis_columns[row], 3)) return false;
        }
        const Array q = oriented["quaternion_xyzw"];
        const double qx = static_cast<double>(q[0]);
        const double qy = static_cast<double>(q[1]);
        const double qz = static_cast<double>(q[2]);
        const double qw = static_cast<double>(q[3]);
        const double qnorm = qx*qx + qy*qy + qz*qz + qw*qw;
        if (!std::isfinite(qnorm) || std::abs(qnorm - 1.0) > 1e-5) return false;
        const double qmatrix[3][3] = {
            {1.0 - 2.0*(qy*qy + qz*qz), 2.0*(qx*qy - qz*qw), 2.0*(qx*qz + qy*qw)},
            {2.0*(qx*qy + qz*qw), 1.0 - 2.0*(qx*qx + qz*qz), 2.0*(qy*qz - qx*qw)},
            {2.0*(qx*qz - qy*qw), 2.0*(qy*qz + qx*qw), 1.0 - 2.0*(qx*qx + qy*qy)}
        };
        for (int64_t row = 0; row < 3; ++row) {
            const Array row_values = basis_rows[row];
            for (int64_t column = 0; column < 3; ++column) {
                const double rv = row_values[column];
                const double qv = qmatrix[row][column];
                const double from_column = static_cast<double>(Array(basis_columns[column])[row]);
                if (std::abs(rv - qv) > 1e-5 || std::abs(from_column - rv) > 1e-6) return false;
            }
        }
        for (int64_t a = 0; a < 3; ++a) {
            const Array row_a = basis_rows[a];
            for (int64_t b = 0; b < 3; ++b) {
                const Array row_b = basis_rows[b];
                double dot = 0.0;
                for (int64_t i = 0; i < 3; ++i) dot += static_cast<double>(row_a[i]) * static_cast<double>(row_b[i]);
                if (std::abs(dot - (a == b ? 1.0 : 0.0)) > 1e-5) return false;
            }
        }
        const double det =
            static_cast<double>(Array(basis_rows[0])[0]) * (static_cast<double>(Array(basis_rows[1])[1]) * static_cast<double>(Array(basis_rows[2])[2]) - static_cast<double>(Array(basis_rows[1])[2]) * static_cast<double>(Array(basis_rows[2])[1])) -
            static_cast<double>(Array(basis_rows[0])[1]) * (static_cast<double>(Array(basis_rows[1])[0]) * static_cast<double>(Array(basis_rows[2])[2]) - static_cast<double>(Array(basis_rows[1])[2]) * static_cast<double>(Array(basis_rows[2])[0])) +
            static_cast<double>(Array(basis_rows[0])[2]) * (static_cast<double>(Array(basis_rows[1])[0]) * static_cast<double>(Array(basis_rows[2])[1]) - static_cast<double>(Array(basis_rows[1])[1]) * static_cast<double>(Array(basis_rows[2])[0]));
        if (std::abs(det - 1.0) > 1e-5) return false;

        area_center = Vector3(Array(oriented["center"])[0], Array(oriented["center"])[1], Array(oriented["center"])[2]);
        const Array half = oriented["half_extents"];
        area_half_extents = Vector3(half[0], half[1], half[2]);
        if (!finite_vector3(area_center) || !finite_vector3(area_half_extents)) return false;
        const Array aabb_min = area_bounds["godot_min"];
        const Array aabb_max = area_bounds["godot_max"];
        // Validate producer geometry in its original precision before Godot's
        // Vector3 conversion rounds fractional world coordinates.
        const Array producer_center = oriented["center"];
        const double center_values[3] = {static_cast<double>(producer_center[0]),
                                         static_cast<double>(producer_center[1]),
                                         static_cast<double>(producer_center[2])};
        for (int64_t i = 0; i < 3; ++i) {
            const double half_extent = static_cast<double>(half[i]);
            const double aabb_half_extent =
                std::abs(static_cast<double>(Array(basis_rows[i])[0])) * static_cast<double>(half[0]) +
                std::abs(static_cast<double>(Array(basis_rows[i])[1])) * static_cast<double>(half[1]) +
                std::abs(static_cast<double>(Array(basis_rows[i])[2])) * static_cast<double>(half[2]);
            if (!std::isfinite(half_extent) || !std::isfinite(aabb_half_extent) || half_extent <= 0.0 ||
                std::abs(static_cast<double>(aabb_min[i]) - (center_values[i] - aabb_half_extent)) > 1e-5 ||
                std::abs(static_cast<double>(aabb_max[i]) - (center_values[i] + aabb_half_extent)) > 1e-5) return false;
        }
        const Dictionary containment = oriented.get("containment", Dictionary());
        if (containment.get("source_rule", Variant()) != "objInArea 0x82684c0: -scale_i <= torque_local_i < scale_i, object origin only" ||
            containment.get("godot_local", Variant()) != "local = basis^T * (point - center)") return false;
        const Array expected_intervals = Array::make(
            Array::make(String("closed"), -static_cast<double>(half[0]), static_cast<double>(half[0]), String("open")),
            Array::make(String("closed"), -static_cast<double>(half[1]), static_cast<double>(half[1]), String("open")),
            Array::make(String("open"), -static_cast<double>(half[2]), static_cast<double>(half[2]), String("closed")));
        if (containment.get("godot_local_intervals", Variant()) != expected_intervals) return false;
        // TGO-019 requires full object bounds. We retain the source origin-only
        // rule above as provenance, but do not reinterpret it as the runtime rule.
        minimum = bounds["godot_min"];
        maximum = bounds["godot_max"];
        producer_geometry = true;
    } else {
        const Variant center_value = area.get("center", Variant());
        const Variant size_value = area.get("size", Variant());
        const Variant area_rotation_value = area.get("rotation", Array::make(0.0, 0.0, 0.0, 0.0));
        if (!finite_vector(center_value, 3) || !finite_vector(size_value, 3) || !finite_vector(area_rotation_value, 4)) return false;
        area_rotation = area_rotation_value;
        if (!normalized_axis_angle(area_rotation)) return false;
        const Array center = center_value;
        const Array size = size_value;
        area_center = Vector3(center[0], center[1], center[2]);
        area_half_extents = Vector3(std::abs(static_cast<double>(size[0])) / 2.0,
                                    std::abs(static_cast<double>(size[1])) / 2.0,
                                    std::abs(static_cast<double>(size[2])) / 2.0);
        if (!finite_vector3(area_center) || !finite_vector3(area_half_extents)) return false;
        for (int64_t i = 0; i < 3; ++i) if (area_half_extents[i] <= 0.0) return false;
        minimum = bounds["min"];
        maximum = bounds["max"];
        if (!finite_vector(minimum, 3) || !finite_vector(maximum, 3)) return false;
    }
    for (int64_t i = 0; i < 3; ++i) {
        if (static_cast<double>(minimum[i]) > static_cast<double>(maximum[i])) return false;
    }
    const Dictionary transform = mutation["transform"];
    const Array position = transform["position"];
    const Array rotation = transform["rotation"];
    const Array scale = transform["scale"];
    const Vector3 position_vector(position[0], position[1], position[2]);
    if (!finite_vector3(position_vector)) return false;
    for (int64_t ix = 0; ix < 2; ++ix) for (int64_t iy = 0; iy < 2; ++iy) for (int64_t iz = 0; iz < 2; ++iz) {
        const Vector3 local(static_cast<double>(ix ? maximum[0] : minimum[0]) * static_cast<double>(scale[0]), static_cast<double>(iy ? maximum[1] : minimum[1]) * static_cast<double>(scale[1]), static_cast<double>(iz ? maximum[2] : minimum[2]) * static_cast<double>(scale[2]));
        if (!finite_vector3(local)) return false;
        const Vector3 world_point = position_vector +
                                    (producer_geometry ? rotate_radians(local, rotation) : rotate(local, rotation));
        if (!finite_vector3(world_point)) return false;
        const Vector3 delta = world_point - area_center;
        if (!finite_vector3(delta)) return false;
        Vector3 area_local;
        if (producer_geometry) {
            // The converter provides a row-major local-to-world basis; apply
            // its transpose for an exact oriented-box query (not the AABB envelope).
            area_local = Vector3(
                static_cast<double>(Array(basis_rows[0])[0]) * delta.x + static_cast<double>(Array(basis_rows[1])[0]) * delta.y + static_cast<double>(Array(basis_rows[2])[0]) * delta.z,
                static_cast<double>(Array(basis_rows[0])[1]) * delta.x + static_cast<double>(Array(basis_rows[1])[1]) * delta.y + static_cast<double>(Array(basis_rows[2])[1]) * delta.z,
                static_cast<double>(Array(basis_rows[0])[2]) * delta.x + static_cast<double>(Array(basis_rows[1])[2]) * delta.y + static_cast<double>(Array(basis_rows[2])[2]) * delta.z);
        } else {
            const Array inverse_rotation = Array::make(-static_cast<double>(area_rotation[0]), -static_cast<double>(area_rotation[1]), -static_cast<double>(area_rotation[2]), area_rotation[3]);
            area_local = rotate(delta, inverse_rotation);
        }
        if (!finite_vector3(area_local)) return false;
        if (std::abs(area_local.x) > area_half_extents.x ||
            std::abs(area_local.y) > area_half_extents.y ||
            std::abs(area_local.z) > area_half_extents.z) return false;
    }
    return true;
}

Array OVStreamRuntime::effective_chunk(const String &key, const Array &records) const {
    Dictionary state;
    for (int64_t i = 0; i < records.size(); ++i) {
        const Dictionary record = records[i];
        state[record["object_id"]] = record.duplicate(true);
    }
    const Dictionary replay = replay_overlay(overlay_root);
    if (bool(replay.get("ok", false))) {
        const Array mutations = replay["mutations"];
        for (int64_t i = 0; i < mutations.size(); ++i) {
            const Dictionary mutation = mutations[i];
            if (mutation.get("chunk_key", Variant()) != key) continue;
            const String object_id = mutation.get("object_id", mutation.get("mutation_id", ""));
            if (mutation.get("action", Variant()) == "place") {
                Dictionary placed = mutation.duplicate(true);
                placed["object_id"] = object_id;
                state[object_id] = placed;
            } else state.erase(object_id);
        }
    }
    Array result;
    const Array keys = state.keys();
    for (int64_t i = 0; i < keys.size(); ++i) result.push_back(state[keys[i]]);
    sort_records(result);
    return result;
}

Dictionary OVStreamRuntime::replay_overlay(const String &journal_root) const {
    Dictionary result = read_overlay_journal(journal_root);
    if (!bool(result.get("ok", false))) return result;
    if (!validate_sequence(result["mutations"])) return make_dictionary("ok", false, "error", "overlay_authority_replay_rejected");
    return result;
}

bool OVStreamRuntime::append_overlay(const Dictionary &mutation, const String &journal_root) {
    Dictionary existing = read_overlay_journal(journal_root);
    if (!bool(existing.get("ok", false))) return false;
    Array mutations = existing["mutations"];
    const Variant mutation_id = mutation.get("mutation_id", Variant());
    for (int64_t i = 0; i < mutations.size(); ++i) {
        if (Dictionary(mutations[i]).get("mutation_id", Variant()) == mutation_id) return false;
    }
    mutations.push_back(mutation.duplicate(true));
    sort_mutations(mutations);
    if (!validate_sequence(mutations)) return false;
    const String key = mutation.get("chunk_key", "");
    const String path = journal_path(journal_root, key);
    if (path.is_empty()) return false;
    const String directory = path.get_base_dir();
    if (DirAccess::make_dir_recursive_absolute(directory) != OK && !DirAccess::dir_exists_absolute(directory)) return false;
    Ref<FileAccess> file = FileAccess::open(path, FileAccess::READ_WRITE);
    if (file.is_null()) file = FileAccess::open(path, FileAccess::WRITE);
    if (file.is_null()) return false;
    file->seek_end();
    file->store_line(json_line(mutation));
    file->flush();
    chunk_cache.erase(key);
    return true;
}

PackedByteArray OVStreamRuntime::encode_transport(const PackedByteArray &payload) const {
    PackedByteArray result;
    for (int64_t i = 0; i < 4; ++i) result.push_back(static_cast<uint8_t>(TRANSPORT_MAGIC[i]));
    const uint64_t size = static_cast<uint64_t>(payload.size());
    for (int shift : {56, 48, 40, 32, 24, 16, 8, 0}) result.push_back(static_cast<uint8_t>((size >> shift) & 255));
    result.append_array(hash_bytes(payload));
    result.append_array(payload.compress(FileAccess::COMPRESSION_ZSTD));
    return result;
}

bool OVStreamRuntime::export_overlay(const String &journal_root, const String &destination) const {
    const Dictionary replay = replay_overlay(journal_root);
    if (!bool(replay.get("ok", false))) return false;
    Dictionary document;
    document["world_id"] = world_id;
    document["base_hash"] = base_hash;
    document["mutations"] = replay["mutations"];
    const PackedByteArray envelope = encode_transport(utf8(json_line(document)));
    const String path = destination.simplify_path();
    if (path.is_empty() || path.contains("..")) return false;
    Ref<FileAccess> file = FileAccess::open(path, FileAccess::WRITE);
    if (file.is_null()) return false;
    file->store_buffer(envelope);
    file->flush();
    return FileAccess::get_open_error() == OK;
}

bool OVStreamRuntime::import_overlay(const PackedByteArray &block, const String &journal_root) {
    const Dictionary decoded = decode_transport(block);
    if (!bool(decoded.get("ok", false))) return false;
    const Variant document_value = parse_json(decoded["payload"]);
    if (document_value.get_type() != Variant::DICTIONARY) return false;
    const Dictionary document = document_value;
    const Variant incoming_value = document.get("mutations", Variant());
    if (document.get("world_id", Variant()) != world_id || document.get("base_hash", Variant()) != base_hash || incoming_value.get_type() != Variant::ARRAY) return false;
    const Dictionary current = replay_overlay(journal_root);
    if (!bool(current.get("ok", false))) return false;
    Array combined = Array(current["mutations"]).duplicate(true);
    Dictionary ids;
    for (int64_t i = 0; i < combined.size(); ++i) ids[Dictionary(combined[i]).get("mutation_id", Variant())] = true;
    const Array incoming = incoming_value;
    for (int64_t i = 0; i < incoming.size(); ++i) {
        if (incoming[i].get_type() != Variant::DICTIONARY) return false;
        const Dictionary mutation = incoming[i];
        const Variant id = mutation.get("mutation_id", Variant());
        if (ids.has(id)) return false;
        ids[id] = true;
        combined.push_back(mutation);
    }
    sort_mutations(combined);
    if (!validate_sequence(combined)) return false;
    // Validate the complete import before appending; filesystem errors can still
    // interrupt later writes, matching the append-only source journal contract.
    for (int64_t i = 0; i < incoming.size(); ++i) {
        const Dictionary mutation = incoming[i];
        const String path = journal_path(journal_root, String(mutation.get("chunk_key", "")));
        if (path.is_empty() || (DirAccess::make_dir_recursive_absolute(path.get_base_dir()) != OK && !DirAccess::dir_exists_absolute(path.get_base_dir()))) return false;
        Ref<FileAccess> file = FileAccess::open(path, FileAccess::READ_WRITE);
        if (file.is_null()) file = FileAccess::open(path, FileAccess::WRITE);
        if (file.is_null()) return false;
        file->seek_end();
        file->store_line(json_line(mutation));
        file->flush();
    }
    chunk_cache.clear();
    return true;
}

} // namespace godot
