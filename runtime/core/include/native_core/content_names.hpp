#pragma once

#include <string_view>

/**
 * Names the native runtime reads from converted content, with the retired SLI names it still accepts
 * (UNB-209 contract v2). One of three tables that must agree; the others are converters/content_names.py and
 * tools/content_names.gd, and tests/converters/test_content_names.py fails when they differ.
 *
 * Pairs are {retired, current}. Writers use the current names; readers accept both until the maintainer removes
 * the tables. Today the runtime reads only the node groups; the other tables are here so the three languages hold
 * the same pairs. Every lookup is O(L) for the L pairs of one table (at most 27) and allocates nothing.
 */
namespace native_core::content_names {

/// One renamed name.
struct Pair {
    std::string_view retired;
    std::string_view current;
};

/// Layer folders under generated/, as paths relative to it.
inline constexpr Pair layer_folders[] = {
    {"sli005", "packages"},
    {"sli007", "terrain"},
    {"sli008", "world"},
    {"sli009", "streaming"},
    {"sli010/world_catalog", "catalog"},
    {"sli010/avatar", "avatar"},
};

/// Format IDs: the slice number is dropped and the version goes up by one; the three world indexes keep their
/// component names.
inline constexpr Pair format_ids[] = {
    {"sli005.chunk-index.v2", "ovu.chunk-index.v3"},
    {"sli005.chunk-payload.v1", "ovu.chunk-payload.v2"},
    {"sli005.static-avatar.v1", "ovu.static-avatar.v2"},
    {"sli005.static-dts.v1", "ovu.static-dts.v2"},
    {"sli005.world-index.v2", "ovu.world-index.v3"},
    {"sli005.world-ir.v1", "ovu.world-ir.v2"},
    {"sli005.world-manifest.v1", "ovu.world-manifest.v2"},
    {"sli005.world-overlay.v1", "ovu.world-overlay.v2"},
    {"sli005.world-package.v2", "ovu.world-package.v3"},
    {"sli007.artifact-set.v1", "ovu.artifact-set.v2"},
    {"sli007.terrain3d-resource.v1", "ovu.terrain3d-resource.v2"},
    {"sli007.world-index.v1", "ovu.terrain-index.v2"},
    {"sli007.world-records.v1", "ovu.world-records.v2"},
    {"sli008.collision.v1", "ovu.collision.v2"},
    {"sli008.interior-renderable.v1", "ovu.interior-renderable.v2"},
    {"sli008.interior.v3", "ovu.interior.v4"},
    {"sli008.renderable.v1", "ovu.renderable.v2"},
    {"sli008.renderable.v9", "ovu.renderable.v10"},
    {"sli008.source-liquid.v1", "ovu.source-liquid.v2"},
    {"sli008.static-placement.v1", "ovu.static-placement.v2"},
    {"sli008.world-object-records.v1", "ovu.world-object-records.v2"},
    {"sli009.catalog-manifest.v1", "ovu.catalog-manifest.v2"},
    {"sli009.world-index.v1", "ovu.streaming-index.v2"},
    {"sli010.avatar.v1", "ovu.avatar.v2"},
    {"sli010.world-catalog-index.v1", "ovu.world-catalog-index.v2"},
    {"sli010.world-catalog.v1", "ovu.world-catalog.v2"},
    {"sli011.torque_action_animation.v1", "ovu.torque_action_animation.v2"},
    {"sli-004-area-directory-v1", "ovu.area-directory.v2"},
};

/// Scene node groups written into world and terrain scenes.
inline constexpr Pair groups[] = {
    {"sli008_placed_interior", "placed_interior"},
    {"sli008_placed_interactive", "placed_interactive"},
    {"sli008_placed_static", "placed_static"},
    {"sli008_placed_static_collision", "placed_static_collision"},
    {"sli008_placed_liquid", "placed_liquid"},
    {"sli007_terrain_camera", "terrain_camera"},
};

/// Package transport magic, without its terminating NUL byte.
inline constexpr Pair package_magics[] = {{"SLI005ZSTD", "OVUPKZST"}};

/// The client's terrain runtime script that terrain scenes reference by path.
inline constexpr Pair terrain_runtime_scripts[] = {
    {"res://scripts/sli007_terrain_runtime.gd", "res://world/rendering/terrain_runtime.gd"},
};

/// Field names inside converted documents.
inline constexpr Pair fields[] = {
    {"sli007_chunk_key", "source_chunk_key"},
    {"sli007_artifacts", "artifacts"},
    {"sli008_records_sha256", "records_sha256"},
};

/// Text a tool prints and the converter parses back.
inline constexpr Pair texts[] = {{"SLI009_UID_REGISTRY_RECEIPT", "UID_REGISTRY_RECEIPT"}};

/**
 * The other spelling of a node group: the retired name for a current one and the current name for a retired one.
 *
 * @return the counterpart, or an empty view when `group` is in neither column of the table.
 */
constexpr std::string_view group_counterpart(std::string_view group) {
    for (const Pair &pair : groups) {
        if (group == pair.current) return pair.retired;
        if (group == pair.retired) return pair.current;
    }
    return {};
}

} // namespace native_core::content_names
