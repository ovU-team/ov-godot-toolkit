#include "register_content.hpp"

#include "json_line_journal.hpp"
#include "loading_lifecycle.hpp"
#include "oriented_box.hpp"
#include "interior_physics_world.hpp"
#include "prepared_hulls.hpp"
#include "resource_registry.hpp"
#include "scene_collision_binder.hpp"
#include "source_blockers.hpp"
#include "source_terrain_samples.hpp"
#include "stream_runtime.hpp"
#include "static_authority.hpp"
#include "static_shape_collision.hpp"
#include "world_delivery_runtime.hpp"

#include <godot_cpp/core/class_db.hpp>

void register_content() {
    godot::ClassDB::register_class<godot::OVOrientedBoxQueries>();
    godot::ClassDB::register_class<godot::OVInteriorPhysicsWorld>();
    godot::ClassDB::register_class<godot::OVPreparedHulls>();
    godot::ClassDB::register_class<godot::OVLoadingLifecycle>();
    godot::ClassDB::register_class<godot::OVResourceUIDRegistry>();
    godot::ClassDB::register_class<godot::OVSourceTerrainSamples>();
    godot::ClassDB::register_class<godot::OVStreamRuntime>();
    godot::ClassDB::register_class<godot::OVStaticHullQueries>();
    godot::ClassDB::register_class<godot::OVStaticObjectBoxes>();
    godot::ClassDB::register_class<godot::OVStaticShapeCollision>();
    godot::ClassDB::register_class<godot::OVStaticWorldPolicy>();
    godot::ClassDB::register_class<godot::OVJsonLineJournal>();
    godot::ClassDB::register_class<godot::OVSceneCollisionBinder>();
    godot::ClassDB::register_class<godot::OVSourceBlockers>();
    godot::ClassDB::register_class<godot::OVWorldDeliveryRuntime>();
}
