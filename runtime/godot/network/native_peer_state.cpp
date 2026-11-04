#include "native_peer_state.hpp"
#include <godot_cpp/variant/quaternion.hpp>

#include "ov_native_codec.hpp"
#include "../motion/motion_adapters.hpp"

#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/packed_byte_array.hpp>

#include <algorithm>
#include <cmath>
#include <limits>

namespace godot {
namespace {
constexpr int64_t kMaxBindingValue = 4294967295LL;
constexpr int64_t kMaxActors = 64;
constexpr int64_t kMaxEncodedRoster = 262144;
constexpr int64_t kMaxRosterActorBytes = 4096;
constexpr double kInputStepSeconds = 0.032;
constexpr double kSimulationStepSeconds = 1.0 / 60.0;

bool number(const Variant &value) {
    return value.get_type() == Variant::INT || value.get_type() == Variant::FLOAT;
}

Dictionary result_ok(const Array &packets) {
    Dictionary result;
    result["ok"] = true;
    result["packets"] = packets;
    return result;
}

Array empty_packets() { return Array(); }

double numeric(const Variant &value) { return double(value); }
} // namespace

void OVNativePeerState::_bind_methods() {
    ClassDB::bind_method(D_METHOD("clear", "next_generation"), &OVNativePeerState::clear, DEFVAL(0));
    ClassDB::bind_method(D_METHOD("expire", "now_us"), &OVNativePeerState::expire);
    ClassDB::bind_method(D_METHOD("enable_motion_checkpoints", "enabled"), &OVNativePeerState::enable_motion_checkpoints);
    ClassDB::bind_method(D_METHOD("set_motion_session_epoch", "session_epoch"), &OVNativePeerState::set_motion_session_epoch);
    ClassDB::bind_method(D_METHOD("receive_motion_checkpoint", "body", "now_us"), &OVNativePeerState::receive_motion_checkpoint);
    ClassDB::bind_method(D_METHOD("receive", "kind", "body", "now_us"), &OVNativePeerState::receive);
    ClassDB::bind_method(D_METHOD("valid_world", "body"), &OVNativePeerState::valid_world);
    ClassDB::bind_method(D_METHOD("valid_identity", "actor"), &OVNativePeerState::valid_identity);
    ClassDB::bind_method(D_METHOD("set_position_limit", "limit"), &OVNativePeerState::set_position_limit);
    ClassDB::bind_method(D_METHOD("get_generation"), &OVNativePeerState::get_generation);
    ClassDB::bind_method(D_METHOD("get_roster_revision"), &OVNativePeerState::get_roster_revision);
    ClassDB::bind_method(D_METHOD("get_latest_snapshot"), &OVNativePeerState::get_latest_snapshot);
    ClassDB::bind_method(D_METHOD("get_world"), &OVNativePeerState::get_world);
    ClassDB::bind_method(D_METHOD("get_roster"), &OVNativePeerState::get_roster);
    ClassDB::bind_static_method("OVNativePeerState", D_METHOD("uint_value", "value", "maximum"), &OVNativePeerState::uint_value);
    ClassDB::bind_static_method("OVNativePeerState", D_METHOD("text_value", "value", "maximum", "allow_empty"), &OVNativePeerState::text_value, DEFVAL(false));
    ClassDB::bind_static_method("OVNativePeerState", D_METHOD("valid_wallet", "value", "allow_json_numbers"), &OVNativePeerState::valid_wallet, DEFVAL(false));
}

void OVNativePeerState::enable_motion_checkpoints(bool enabled) {
    motion_checkpoints_enabled = enabled;
    snapshots.clear();
}
void OVNativePeerState::set_motion_session_epoch(const String &value) { motion_session_epoch = value; }

void OVNativePeerState::clear(int64_t next_generation) {
    generation = std::max<int64_t>(0, next_generation);
    world.clear();
    roster.clear();
    roster_revision = 0;
    latest_snapshot = -1;
    roster_transfer.clear();
    snapshots.clear();
    motion_session_epoch = "";
}

void OVNativePeerState::expire(int64_t now_us) {
    Array ids = snapshots.keys();
    for (int64_t i = 0; i < ids.size(); ++i) {
        const int64_t id = int64_t(ids[i]);
        Dictionary pending = snapshots[id];
        if (now_us - int64_t(pending.get("received_us", now_us)) > SET_LIFETIME_US)
            snapshots.erase(id);
    }
}

Dictionary OVNativePeerState::receive(const String &kind, const Dictionary &body, int64_t now_us) {
    expire(now_us);
    if (kind == "world_state") {
        if (!valid_world(body)) return rejected("world_state_rejected");
        if (!world.is_empty() && body.get("world_id", Variant()) != world.get("world_id", Variant()))
            return rejected("world_generation_required");
        world = body.duplicate(true);
        Array ids = snapshots.keys();
        for (int64_t i = 0; i < ids.size(); ++i) {
            Dictionary pending = snapshots[ids[i]];
            Dictionary header = pending["header"];
            if (int64_t(header.get("roster_revision", 0)) < int64_t(world.get("roster_revision", 0)))
                snapshots.erase(ids[i]);
        }
    } else if (kind == "roster") {
        if (!receive_roster(body)) {
            roster_transfer.clear();
            snapshots.clear();
            if (!world.is_empty()) {
                world["world_ready"] = false;
            }
            return rejected("roster_rejected");
        }
    } else if (kind == "motion_checkpoint") {
        return receive_motion_checkpoint(body, now_us);
    } else if (kind == "snapshot_chunk") {
        if (!receive_motion(body, now_us)) return rejected("snapshot_set_rejected");
    } else {
        return rejected("unknown_state_record");
    }
    return completed();
}

bool OVNativePeerState::valid_world(const Dictionary &body) const {
    if (!text_value(body.get("world_id", Variant()), 128) || !uint_value(body.get("world_generation", Variant()), kMaxBindingValue) ||
            int64_t(body.get("world_generation", 0)) != generation) return false;
    Variant ready = body.get("world_ready", Variant());
    Variant revision = body.get("roster_revision", Variant());
    if (ready.get_type() != Variant::BOOL || !uint_value(revision, kMaxBindingValue) || int64_t(revision) < roster_revision)
        return false;
    for (const char *key : {"tick_interval", "input_step_seconds", "simulation_step_seconds", "movement_speed"}) {
        Variant value = body.get(key, Variant());
        if (!number(value) || !std::isfinite(numeric(value)) || numeric(value) <= 0.0) return false;
    }
    return std::abs(numeric(body["input_step_seconds"]) - kInputStepSeconds) <= 0.000001 &&
            std::abs(numeric(body["simulation_step_seconds"]) -
                     (motion_checkpoints_enabled ? kInputStepSeconds : kSimulationStepSeconds)) <= 0.000001;
}

bool OVNativePeerState::receive_roster(const Dictionary &body) {
    if (body.size() != 5 || !body.has("revision") || !body.has("chunk_index") || !body.has("chunk_count") ||
            !body.has("total_actor_count") || !body.has("actors")) return false;
    if (!uint_value(body["revision"], kMaxBindingValue) || int64_t(body["revision"]) < roster_revision ||
            !uint_value(body["total_actor_count"], kMaxActors) || !uint_value(body["chunk_index"], 63)) return false;
    const int64_t total = body["total_actor_count"];
    const int64_t expected_chunks = std::max<int64_t>(1, total);
    if (!uint_value(body["chunk_count"], 64) || int64_t(body["chunk_count"]) != expected_chunks ||
            int64_t(body["chunk_index"]) >= expected_chunks) return false;
    if (body["actors"].get_type() != Variant::ARRAY) return false;
    Array actors = body["actors"];
    if (actors.size() != std::min<int64_t>(1, total)) return false;
    for (int64_t i = 0; i < actors.size(); ++i)
        if (!valid_identity(actors[i])) return false;
    if (!roster_transfer.is_empty() && int64_t(body["revision"]) < int64_t(roster_transfer["revision"])) return true;
    if (roster_transfer.is_empty() || int64_t(body["revision"]) != int64_t(roster_transfer["revision"])) {
        roster_transfer["revision"] = body["revision"];
        roster_transfer["total"] = total;
        roster_transfer["chunks"] = Dictionary();
        roster_transfer["bytes"] = 0;
    }
    if (total != int64_t(roster_transfer["total"])) return false;
    Dictionary chunks = roster_transfer["chunks"];
    const int64_t index = body["chunk_index"];
    if (chunks.has(index)) return bool(chunks[index] == body);
    const PackedByteArray encoded = OVNativeCodec::encode_packet("roster", body, 1, generation);
    const int64_t bytes = encoded.size();
    if (bytes == 0 || int64_t(roster_transfer["bytes"]) + bytes > kMaxEncodedRoster) return false;
    chunks[index] = body.duplicate(true);
    roster_transfer["chunks"] = chunks;
    roster_transfer["bytes"] = int64_t(roster_transfer["bytes"]) + bytes;
    if (chunks.size() != int64_t(body["chunk_count"])) return true;
    Dictionary assembled;
    Dictionary sessions;
    Array chunk_ids = chunks.keys();
    for (int64_t i = 0; i < chunk_ids.size(); ++i) {
        Dictionary chunk = chunks[chunk_ids[i]];
        Array chunk_actors = chunk["actors"];
        for (int64_t j = 0; j < chunk_actors.size(); ++j) {
            Dictionary actor = chunk_actors[j];
            const int64_t handle = actor["actor_handle"];
            const String session = actor["session_id"];
            if (assembled.has(handle) || sessions.has(session)) {
                roster_transfer.clear();
                return false;
            }
            assembled[handle] = actor;
            sessions[session] = true;
        }
    }
    const int64_t revision = body["revision"];
    if (revision == roster_revision && assembled != roster) {
        roster_transfer.clear();
        return false;
    }
    roster = assembled;
    roster_revision = revision;
    roster_transfer.clear();
    Array ids = snapshots.keys();
    for (int64_t i = 0; i < ids.size(); ++i) {
        Dictionary pending = snapshots[ids[i]];
        Dictionary header = pending["header"];
        if (int64_t(header.get("roster_revision", 0)) < roster_revision) snapshots.erase(ids[i]);
    }
    return true;
}

bool OVNativePeerState::valid_identity(const Variant &actor_value) const {
    if (actor_value.get_type() != Variant::DICTIONARY) return false;
    Dictionary actor = actor_value;
    if (actor.size() != 8 || !actor.has("actor_handle") || !actor.has("session_id") || !actor.has("player_id") ||
            !actor.has("display_name") || !actor.has("roles") || !actor.has("skin_asset_id") ||
            !actor.has("hair_asset_id") || !actor.has("world_id")) return false;
    if (!uint_value(actor["actor_handle"], 64) || int64_t(actor["actor_handle"]) == 0) return false;
    for (const char *key : {"session_id", "player_id", "world_id"})
        if (!text_value(actor[key], 128)) return false;
    if (!text_value(actor["display_name"], 64) || !text_value(actor["skin_asset_id"], 4096, true) ||
            !text_value(actor["hair_asset_id"], 4096, true)) return false;
    if (!world.is_empty() && actor["world_id"] != world.get("world_id", Variant())) return false;
    if (actor["roles"].get_type() != Variant::ARRAY) return false;
    Array roles = actor["roles"];
    if (roles.size() > 32) return false;
    for (int64_t i = 0; i < roles.size(); ++i) {
        if (!text_value(roles[i], 128)) return false;
        const PackedByteArray bytes = String(roles[i]).to_utf8_buffer();
        if (bytes.size() > 128) return false;
    }
    const PackedByteArray encoded = OVNativeCodec::encode_packet("roster", actor, 1, generation);
    return !encoded.is_empty() && encoded.size() - 20 <= kMaxRosterActorBytes;
}

bool OVNativePeerState::valid_motion_checkpoint(const Dictionary &body) const {
    if (!motion_checkpoints_enabled || !world.size() || body.get("checkpoint_profile", Variant()).get_type() != Variant::INT || int64_t(body["checkpoint_profile"]) != 1)
        return false;
    for (const char *key : {"snapshot_id", "roster_revision", "world_generation"})
        if (!uint_value(body.get(key, Variant()), 4294967295LL)) return false;
    for (const char *key : {"simulation_tick", "simulation_time_us"})
        if (!uint_value(body.get(key, Variant()), 9007199254740991LL)) return false;
    if (int64_t(body["world_generation"]) != generation || int64_t(body["roster_revision"]) != roster_revision ||
            int64_t(body["roster_revision"]) != int64_t(world.get("roster_revision", int64_t(-1))) ||
            body.get("world_id", Variant()) != world.get("world_id", Variant()) ||
            !text_value(body.get("collision_revision", Variant()), 256) || body.get("players", Variant()).get_type() != Variant::ARRAY)
        return false;
    if (body.has("motion_revision") && (!uint_value(body["motion_revision"], 1) || int64_t(body["motion_revision"]) != 1)) return false;
    if (body.has("session_epoch") && (motion_session_epoch.is_empty() || body["session_epoch"].get_type() != Variant::STRING || String(body["session_epoch"]) != motion_session_epoch)) return false;
    if (body.has("world_epoch") && (!uint_value(body["world_epoch"], 9007199254740991LL) || int64_t(body["world_epoch"]) != generation)) return false;
    if (body.has("state_tick") && (!uint_value(body["state_tick"], 9007199254740991LL) || int64_t(body["state_tick"]) != int64_t(body["simulation_tick"]))) return false;
    Array players = body["players"];
    if (!uint_value(body.get("total_actor_count", Variant()), kMaxActors) ||
            !uint_value(body.get("chunk_count", Variant()), kMaxActors) ||
            !uint_value(body.get("chunk_index", Variant()), kMaxActors) ||
            int64_t(body["total_actor_count"]) != roster.size() ||
            int64_t(body["chunk_count"]) != std::max<int64_t>(1, int64_t(body["total_actor_count"])) ||
            int64_t(body["chunk_index"]) >= int64_t(body["chunk_count"]) ||
            players.size() != std::min<int64_t>(1, int64_t(body["total_actor_count"]))) return false;
    Dictionary handles;
    for (int64_t i = 0; i < players.size(); ++i) {
        if (players[i].get_type() != Variant::DICTIONARY) return false;
        Dictionary player = players[i];
        if (!uint_value(player.get("actor_handle", Variant()), 64) || int64_t(player["actor_handle"]) == 0 ||
                !roster.has(player["actor_handle"]) || handles.has(player["actor_handle"])) return false;
        Dictionary identity = roster[player["actor_handle"]];
        for (const char *field : {"session_id", "player_id", "display_name", "skin_asset_id", "hair_asset_id", "world_id"})
            if (player.get(field, Variant()) != identity.get(field, Variant())) return false;
        if (player.get("roles", Variant()) != identity.get("roles", Variant()) || identity.get("world_id", Variant()) != body["world_id"]) return false;
        handles[player["actor_handle"]] = true;
        auto valid_vec = [&](const Variant &value, bool bounded) {
            if (value.get_type() != Variant::ARRAY) return false;
            Array vector = value; if (vector.size() != 3) return false;
            for (int64_t axis = 0; axis < 3; ++axis) {
                if (!number(vector[axis]) || !std::isfinite(numeric(vector[axis]))) return false;
                const real_t narrowed = static_cast<real_t>(numeric(vector[axis]));
                if (!std::isfinite(static_cast<double>(narrowed)) || (bounded && std::abs(double(narrowed)) > position_limit)) return false;
            }
            return true;
        };
        if (!valid_vec(player.get("position", Variant()), true) || !valid_vec(player.get("velocity", Variant()), false)) return false;
        Variant rotation_value = player.get("rotation", Variant());
        if (rotation_value.get_type() != Variant::ARRAY) return false;
        Array rotation = rotation_value; if (rotation.size() != 4) return false;
        double norm = 0.0;
        for (int64_t component = 0; component < 4; ++component) {
            if (!number(rotation[component]) || !std::isfinite(numeric(rotation[component]))) return false;
            real_t narrowed = static_cast<real_t>(numeric(rotation[component]));
            if (!std::isfinite(static_cast<double>(narrowed))) return false;
            norm += numeric(rotation[component]) * numeric(rotation[component]);
        }
        if (!std::isfinite(norm) || norm < 1.0e-12 || std::abs(norm - 1.0) > 0.001 ||
                !number(player.get("vertical_velocity", Variant())) || !std::isfinite(numeric(player["vertical_velocity"])) ||
                player.get("grounded", Variant()).get_type() != Variant::BOOL ||
                !uint_value(player.get("sequence", Variant()), 4294967295LL)) return false;
        Variant cursor_value = player.get("input_cursor", Variant()), contact_value = player.get("contact_state", Variant());
        if (cursor_value.get_type() != Variant::DICTIONARY || contact_value.get_type() != Variant::DICTIONARY) return false;
        Dictionary cursor = cursor_value, contact = contact_value;
        if (!uint_value(cursor.get("sequence", Variant()), 4294967295LL) || !uint_value(cursor.get("step_index", Variant()), 15) ||
                !number(cursor.get("seconds", Variant())) || !std::isfinite(numeric(cursor["seconds"])) || numeric(cursor["seconds"]) < 0.0 || numeric(cursor["seconds"]) > 0.05 ||
                cursor.get("complete", Variant()).get_type() != Variant::BOOL || int64_t(cursor["sequence"]) < int64_t(player["sequence"]) ||
                (bool(cursor["complete"]) && int64_t(cursor["sequence"]) != int64_t(player["sequence"]))) return false;
        for (const char *field : {"static_grounded", "player_grounded", "ceiling"})
            if (contact.get(field, Variant()).get_type() != Variant::BOOL) return false;
        if (contact.get("support_session_id", Variant()).get_type() != Variant::STRING) return false;
    }
    return true;
}

bool OVNativePeerState::admit_motion_checkpoint(const Dictionary &body, int64_t now_us) {
    if (!valid_motion_checkpoint(body)) return false;
    const int64_t id = body["snapshot_id"];
    if (id <= latest_snapshot) return true;
    if (!snapshots.has(id)) {
        if (snapshots.size() == 2) {
            Array ids = snapshots.keys(); ids.sort();
            if (id < int64_t(ids[0])) return true;
            snapshots.erase(ids[0]);
        }
        Dictionary pending; pending["header"] = Dictionary(); pending["chunks"] = Dictionary();
        pending["received_us"] = now_us; snapshots[id] = pending;
    }
    Dictionary pending = snapshots[id];
    Dictionary checkpoint_header = body.duplicate(true);
    checkpoint_header.erase("players"); checkpoint_header.erase("chunk_index");
    Dictionary prior_header = pending.get("checkpoint_header", Dictionary());
    if (!prior_header.is_empty() && prior_header != checkpoint_header) { snapshots.erase(id); return false; }
    Dictionary header = pending.get("header", Dictionary());
    if (!header.is_empty() && (header.get("simulation_tick", Variant()) != body.get("simulation_tick", Variant()) ||
            header.get("simulation_time_us", Variant()) != body.get("simulation_time_us", Variant()) ||
            header.get("roster_revision", Variant()) != body.get("roster_revision", Variant()) ||
            header.get("snapshot_id", Variant()) != body.get("snapshot_id", Variant()))) {
        snapshots.erase(id); return false;
    }
    if (prior_header.is_empty()) pending["checkpoint_header"] = checkpoint_header;
    Dictionary parts = pending.get("checkpoint_parts", Dictionary());
    const int64_t part_index = body["chunk_index"];
    Array part_players = body["players"];
    if (parts.has(part_index)) {
        if (parts[part_index] != part_players) { snapshots.erase(id); return false; }
        return true;
    }
    for (int64_t i = 0; i < part_players.size(); ++i) {
        int64_t handle = int64_t(Dictionary(part_players[i])["actor_handle"]);
        Array prior_indices = parts.keys();
        for (int64_t j = 0; j < prior_indices.size(); ++j) {
            Array prior_players = parts[prior_indices[j]];
            for (int64_t k = 0; k < prior_players.size(); ++k)
                if (int64_t(Dictionary(prior_players[k])["actor_handle"]) == handle) { snapshots.erase(id); return false; }
        }
    }
    parts[part_index] = part_players.duplicate(true);
    pending["checkpoint_parts"] = parts; snapshots[id] = pending;
    return true;
}
Dictionary OVNativePeerState::receive_motion_checkpoint(const Dictionary &body, int64_t now_us) {
    expire(now_us);
    if (!admit_motion_checkpoint(body, now_us)) return rejected("motion_checkpoint_rejected");
    return completed();
}

bool OVNativePeerState::receive_motion(const Dictionary &body, int64_t now_us) {
    const int64_t id = body["snapshot_id"];
    const int64_t revision = body["roster_revision"];
    if (id <= latest_snapshot || revision < std::max(roster_revision, int64_t(world.get("roster_revision", 0)))) return true;
    Dictionary header = body.duplicate(true);
    header.erase("actors");
    header.erase("chunk_index");
    if (!snapshots.has(id)) {
        if (snapshots.size() == 2) {
            Array ids = snapshots.keys();
            ids.sort();
            const int64_t oldest = ids[0];
            if (id < oldest) return true;
            snapshots.erase(oldest);
        }
        Dictionary pending;
        pending["header"] = header;
        pending["chunks"] = Dictionary();
        pending["received_us"] = now_us;
        snapshots[id] = pending;
    }
    Dictionary pending = snapshots[id];
    Dictionary saved_header = pending.get("header", Dictionary());
    if (saved_header.is_empty()) pending["header"] = header.duplicate(true);
    else if (saved_header != header) {
        snapshots.erase(id);
        return false;
    }
    Dictionary chunks = pending["chunks"];
    const int64_t index = body["chunk_index"];
    Array actors = body["actors"];
    if (chunks.has(index)) {
        if (chunks[index] != actors) {
            snapshots.erase(id);
            return false;
        }
        return true;
    }
    for (int64_t i = 0; i < actors.size(); ++i) {
        Dictionary actor = actors[i];
        Array position = actor["position"];
        for (int64_t component = 0; component < position.size(); ++component) {
            const Variant value = position[component];
            if (std::abs(numeric(value)) > position_limit) {
                snapshots.erase(id);
                return false;
            }
        }
        Array prior_ids = chunks.keys();
        for (int64_t prior_index = 0; prior_index < prior_ids.size(); ++prior_index) {
            Array prior_actors = chunks[prior_ids[prior_index]];
            for (int64_t prior_actor_index = 0; prior_actor_index < prior_actors.size(); ++prior_actor_index) {
                Dictionary prior = prior_actors[prior_actor_index];
                if (int64_t(prior["actor_handle"]) == int64_t(actor["actor_handle"])) {
                    snapshots.erase(id);
                    return false;
                }
            }
        }
    }
    chunks[index] = actors.duplicate(true);
    pending["chunks"] = chunks;
    snapshots[id] = pending;
    return true;
}

Dictionary OVNativePeerState::completed() {
    Array packets;
    Array ids = snapshots.keys();
    ids.sort();
    for (int64_t i = 0; i < ids.size(); ++i) {
        const int64_t id = ids[i];
        Dictionary pending = snapshots[id];
        Dictionary header = pending.get("header", Dictionary());
        Dictionary chunks = pending["chunks"];
        if (header.is_empty()) continue;
        const int64_t chunk_count = header["chunk_count"];
        Dictionary checkpoint_header = pending.get("checkpoint_header", Dictionary());
        Dictionary checkpoint_parts = pending.get("checkpoint_parts", Dictionary());
        int64_t checkpoint_chunk_count = checkpoint_header.get("chunk_count", int64_t(0));
        if (world.is_empty() || int64_t(header["roster_revision"]) != roster_revision || chunks.size() != chunk_count ||
                (motion_checkpoints_enabled && (checkpoint_header.is_empty() || checkpoint_parts.size() != checkpoint_chunk_count))) continue;
        Dictionary checkpoint = checkpoint_header.duplicate(true);
        if (motion_checkpoints_enabled) {
            Array checkpoint_players;
            for (int64_t checkpoint_index = 0; checkpoint_index < checkpoint_chunk_count; ++checkpoint_index) {
                if (!checkpoint_parts.has(checkpoint_index)) { checkpoint_players.clear(); break; }
                Array part_players = checkpoint_parts[checkpoint_index];
                for (int64_t player_index = 0; player_index < part_players.size(); ++player_index) checkpoint_players.push_back(part_players[player_index]);
            }
            checkpoint["players"] = checkpoint_players;
        }
        if (motion_checkpoints_enabled &&
                (int64_t(checkpoint.get("snapshot_id", -1)) != id ||
                 int64_t(checkpoint.get("simulation_tick", -1)) != int64_t(header["simulation_tick"]) ||
                 int64_t(checkpoint.get("simulation_time_us", -1)) != int64_t(header["simulation_time_us"]) ||
                 int64_t(checkpoint.get("roster_revision", -1)) != int64_t(header["roster_revision"]) ||
                 int64_t(checkpoint.get("world_generation", -1)) != generation ||
                 String(checkpoint.get("world_id", "")) != String(world.get("world_id", "")))) {
            snapshots.erase(id);
            return rejected("motion_checkpoint_mismatch");
        }
        if (motion_checkpoints_enabled) {
            checkpoint["motion_revision"] = 1;
            checkpoint["session_epoch"] = motion_session_epoch;
            checkpoint["world_epoch"] = generation;
            checkpoint["state_tick"] = checkpoint["simulation_tick"];
        }
        if (int64_t(header["total_actor_count"]) != roster.size()) {
            snapshots.erase(id);
            return rejected("snapshot_roster_count_mismatch");
        }
        Array players;
        Dictionary raw_actors_by_handle;
        for (int64_t index = 0; index < chunk_count; ++index) {
            if (!chunks.has(index)) continue;
            Array actors = chunks[index];
            for (int64_t actor_index = 0; actor_index < actors.size(); ++actor_index) {
                Dictionary actor = actors[actor_index];
                const int64_t handle = actor["actor_handle"];
                if (!roster.has(handle)) {
                    snapshots.erase(id);
                    return rejected("snapshot_unknown_handle");
                }
                Dictionary identity = roster[handle];
                if (identity["world_id"] != world["world_id"]) {
                    snapshots.erase(id);
                    return rejected("snapshot_world_mismatch");
                }
                raw_actors_by_handle[handle] = actor;
                if (motion_checkpoints_enabled) continue;
                const Quaternion source_rotation(Vector3(0, 1, 0), static_cast<real_t>(numeric(actor["yaw_radians"])));
                Dictionary player = identity.duplicate(true);
                Array rotation;
                rotation.push_back(double(source_rotation.x));
                rotation.push_back(double(source_rotation.y));
                rotation.push_back(double(source_rotation.z));
                rotation.push_back(double(source_rotation.w));
                const int64_t flags = actor["state_flags"];
                const int64_t animation = actor["animation"];
                static const char *animations[] = {"idle", "walk", "run", "jump", "fall"};
                player["position"] = actor["position"];
                player["rotation"] = rotation;
                player["velocity"] = actor["velocity"];
                player["sequence"] = actor["accepted_input_seq"];
                player["grounded"] = (flags & 1) != 0;
                player["moving"] = (flags & 2) != 0;
                player["sprinting"] = (flags & 4) != 0;
                player["animation"] = animations[animation];
                players.push_back(player);
            }
        }
        if (motion_checkpoints_enabled) {
            players = checkpoint["players"];
            if (players.size() != raw_actors_by_handle.size()) {
                snapshots.erase(id);
                return rejected("motion_checkpoint_roster_mismatch");
            }
            for (int64_t player_index = 0; player_index < players.size(); ++player_index) {
                Dictionary player = players[player_index];
                const int64_t handle = player["actor_handle"];
                if (!raw_actors_by_handle.has(handle)) {
                    snapshots.erase(id);
                    return rejected("motion_checkpoint_actor_mismatch");
                }
                Dictionary actor = raw_actors_by_handle[handle];
                if (int64_t(player["sequence"]) != int64_t(actor["accepted_input_seq"])) {
                    snapshots.erase(id);
                    return rejected("motion_checkpoint_sequence_mismatch");
                }
                Dictionary template_checkpoint;
                Dictionary parsed = OVAuthoritativeCheckpoint::parse(checkpoint, player, template_checkpoint);
                if (!bool(parsed.get("ok", false))) {
                    snapshots.erase(id);
                    return rejected(String(parsed.get("error", "motion_checkpoint_invalid")));
                }
            }
        }
        Dictionary snapshot = world.duplicate(true);
        snapshot["players"] = players;
        snapshot["snapshot_id"] = id;
        snapshot["server_tick"] = header["simulation_tick"];
        snapshot["server_time"] = double(header["simulation_time_us"]) / 1000000.0;
        snapshot["roster_revision"] = header["roster_revision"];
        snapshot["accepted_input_sequence"] = header["accepted_input_seq"];
        snapshot["world_ready"] = header["world_ready"];
        snapshot["chunk_requirements"] = Array();
        snapshot["overlay_events"] = Array();
        if (motion_checkpoints_enabled) {
            snapshot["checkpoint_profile"] = 1;
            snapshot["motion_revision"] = 1;
            snapshot["session_epoch"] = motion_session_epoch;
            snapshot["world_epoch"] = generation;
            snapshot["state_tick"] = checkpoint["simulation_tick"];
            snapshot["collision_revision"] = checkpoint["collision_revision"];
        }
        Dictionary outer;
        outer["kind"] = "snapshot";
        outer["body"] = snapshot;
        Dictionary packet;
        packet["ok"] = true;
        packet["type"] = "response";
        packet["body"] = outer;
        packets.push_back(packet);
        latest_snapshot = id;
        snapshots.erase(id);
    }
    Array remaining = snapshots.keys();
    for (int64_t i = 0; i < remaining.size(); ++i)
        if (int64_t(remaining[i]) <= latest_snapshot) snapshots.erase(remaining[i]);
    return result_ok(packets);
}

Dictionary OVNativePeerState::rejected(const String &reason) const {
    Dictionary result;
    result["ok"] = false;
    result["error"] = reason;
    result["packets"] = empty_packets();
    return result;
}

bool OVNativePeerState::uint_value(const Variant &value, int64_t maximum) {
    return value.get_type() == Variant::INT && int64_t(value) >= 0 && int64_t(value) <= maximum;
}

bool OVNativePeerState::text_value(const Variant &value, int64_t maximum, bool allow_empty) {
    if (value.get_type() != Variant::STRING) return false;
    const String text = value;
    if (text.length() > maximum || (!allow_empty && text.is_empty())) return false;
    for (int64_t index = 0; index < text.length(); ++index) {
        const char32_t scalar = text[index];
        if (scalar < 32 || (scalar >= 127 && scalar < 160)) return false;
    }
    return true;
}

bool OVNativePeerState::valid_wallet(const Variant &value, bool allow_json_numbers) {
    if (value.get_type() != Variant::DICTIONARY) return false;
    Dictionary wallet = value;
    if (wallet.size() != 5 || !wallet.has("subject") || !wallet.has("CC") || !wallet.has("PP") ||
            !wallet.has("revision") || !wallet.has("inventory") || !text_value(wallet["subject"], 128)) return false;
    for (const char *field : {"CC", "PP", "revision"}) {
        Variant number_value = wallet[field];
        if (allow_json_numbers && number_value.get_type() == Variant::FLOAT && std::isfinite(double(number_value)) &&
                double(number_value) == std::floor(double(number_value)) && double(number_value) >= 0.0 &&
                double(number_value) <= 9007199254740991.0) {
            wallet[field] = int64_t(number_value);
            number_value = wallet[field];
        }
        if (!uint_value(number_value, 9007199254740991LL)) return false;
    }
    if (wallet["inventory"].get_type() != Variant::ARRAY) return false;
    Array inventory = wallet["inventory"];
    if (inventory.size() > 64) return false;
    Dictionary ids;
    for (int64_t i = 0; i < inventory.size(); ++i) {
        if (inventory[i].get_type() != Variant::DICTIONARY) return false;
        Dictionary item = inventory[i];
        if (item.size() != 2 || !text_value(item.get("item_id", Variant()), 128)) return false;
        Variant quantity = item.get("quantity", Variant());
        if (allow_json_numbers && quantity.get_type() == Variant::FLOAT && std::isfinite(double(quantity)) &&
                double(quantity) == std::floor(double(quantity)) && double(quantity) >= 1.0 && double(quantity) <= 9007199254740991.0) {
            quantity = int64_t(quantity);
            item["quantity"] = quantity;
        }
        const String item_id = item["item_id"];
        if (!uint_value(quantity, 9007199254740991LL) || int64_t(quantity) == 0 || ids.has(item_id)) return false;
        ids[item_id] = true;
    }
    return true;
}

bool OVNativePeerState::set_position_limit(double limit) {
    if (!std::isfinite(limit) || limit <= 0.0) return false;
    position_limit = limit;
    return true;
}
int64_t OVNativePeerState::get_generation() const { return generation; }
int64_t OVNativePeerState::get_roster_revision() const { return roster_revision; }
int64_t OVNativePeerState::get_latest_snapshot() const { return latest_snapshot; }
Dictionary OVNativePeerState::get_world() const { return world; }
Dictionary OVNativePeerState::get_roster() const { return roster; }

} // namespace godot
