extends "../debug_category.gd"
## World collision: every collider the world loads, coloured and labelled by
## source, with provenance.
##
## Provider contract: provider.call() returns a Dictionary
## {"index": OVWorldCollisionIndex, "origin": Vector3 (camera or avatar),
##  "radius": float (optional, metres; else `radius`)}.
## The category draws the index's colliders within the radius, one colour per
## kind, and labels the nearest ones with object id and converter step. Rows
## count colliders per kind in range and give the nearest collider's
## provenance. A host that publishes the topic "world_collision_blocked" with
## a rejected move ({"object_id", "error"}, as OVStaticWorldPolicy returns it)
## gets that object's converter step in the "Last blocked" row.
## Hosts set the provider with OVDebugShell.set_provider("world_collision", callable).
##
## Reading the index never touches physics state, so turning the category on
## or off cannot change a movement result.
##
## Wireframes are built over several frames: each refresh spends at most
## BUILD_BUDGET_USEC building the wireframes of colliders it has not drawn
## before (nearest first) and redraws as they arrive; built wireframes are kept,
## so later refreshes only select and draw. Collider and terrain lines go into
## one ArrayMesh surface per kind instead of per-vertex immediate drawing.

const Index = preload("../world_collision_index.gd")

const KIND_ROWS: Array[Dictionary] = [
	{"key": Index.KIND_TERRAIN, "label": "Terrain squares", "color": Color(0.45, 0.8, 0.35)},
	{"key": Index.KIND_HULL, "label": "Interior hulls", "color": Color(0.35, 0.7, 1.0)},
	{"key": Index.KIND_MESH, "label": "Static meshes", "color": Color(1.0, 0.8, 0.2)},
	{"key": Index.KIND_BLOCKER, "label": "Player blockers", "color": Color(1.0, 0.45, 0.75)},
	{"key": Index.KIND_BOX, "label": "Legacy boxes", "color": Color(1.0, 0.3, 0.3)},
	{"key": Index.KIND_VOLUME, "label": "Trigger / blocker", "color": Color(0.85, 0.45, 1.0)},
]
const DETAIL_COLOR: Color = Color(0.85, 0.85, 0.85)
const DETAIL_ROWS: Array[Dictionary] = [
	{"key": "nearest", "label": "Nearest", "color": DETAIL_COLOR},
	{"key": "nearest_class", "label": "Class", "color": DETAIL_COLOR},
	{"key": "nearest_asset", "label": "Asset", "color": DETAIL_COLOR},
	{"key": "nearest_profile", "label": "Profile", "color": DETAIL_COLOR},
	{"key": "nearest_step", "label": "Converter step", "color": DETAIL_COLOR},
	{"key": "nearest_component", "label": "Component", "color": DETAIL_COLOR},
	{"key": "last_blocked", "label": "Last blocked", "color": Color(1.0, 0.55, 0.3)},
]
## Converter steps as the "Last blocked" row abbreviates them.
const SHORT_STEPS: Dictionary = {"dif hull": "dif hull", "dts collision mesh": "dts mesh", "legacy visual box": "legacy box",
	"source blocker": "blocker"}
## The longest "Converter step" label ("terrain heightfield", 19) and "Component" ID ("toolkit.godot.content", 21) fit.
const STEP_CHARACTERS: int = 40
## Value text longer than this is cut with an ellipsis so the column keeps its width.
const VALUE_CHARACTERS: int = 26
## Nearest colliders that get a world label.
const LABELLED: int = 5
## Origin movement (metres) that rebuilds the drawing.
const REDRAW_DISTANCE: float = 0.5
## Wireframe building time one refresh may spend, microseconds.
const BUILD_BUDGET_USEC: int = 2000

## Drawing radius around the provider's origin, metres.
var radius: float = 40.0

var _snapshot: Dictionary = {}
var _index: Object
var _last_blocked: Dictionary = {}
var _wire: ArrayMesh
var _wire_instance: MeshInstance3D

func _init() -> void:
	id = "world_collision"
	title = "World collision"

func rows() -> Array[Dictionary]:
	var all: Array[Dictionary] = KIND_ROWS.duplicate()
	all.append_array(DETAIL_ROWS)
	return all

func value_sample() -> String:
	return "ClientEditInteractiveObjec"

func subtitle() -> String:
	return "%d m" % roundi(float(_snapshot.get("radius", radius)))

func subtitle_sample() -> String:
	return "0000 m"

func topics() -> PackedStringArray:
	return PackedStringArray(["world_collision_blocked"])

func consume(_topic: String, data: Variant) -> void:
	_last_blocked = data if data is Dictionary else {}
	_show_blocked()

## The snapshot last drawn (OVWorldCollisionIndex.snapshot() output).
func snapshot() -> Dictionary:
	return _snapshot

func refresh() -> void:
	var provided: Variant = provider.call() if provider.is_valid() else null
	if not (provided is Dictionary) or not (provided.get("index") is Object):
		_snapshot = {}
		_index = null
		for row: Dictionary in rows():
			set_value(row["key"], Style.UNKNOWN, "muted")
		return
	_index = provided["index"]
	var origin: Vector3 = provided.get("origin", Vector3.ZERO)
	var reach: float = float(provided.get("radius", radius))
	if not _snapshot.is_empty() and _snapshot["index"] == _index and is_equal_approx(float(_snapshot["radius"]), reach) \
			and bool(_snapshot.get("complete", true)) and (_snapshot["origin"] as Vector3).distance_to(origin) <= REDRAW_DISTANCE:
		return
	if not _snapshot.is_empty() and _snapshot["index"] == _index and not bool(_snapshot.get("complete", true)) \
			and (_snapshot["origin"] as Vector3).distance_to(origin) <= REDRAW_DISTANCE:
		origin = _snapshot["origin"]  # finish the pending build before following the origin
	_snapshot = _index.call("snapshot", origin, reach, BUILD_BUDGET_USEC)
	_snapshot["index"] = _index
	var counts: Dictionary = _snapshot["counts"]
	for row: Dictionary in KIND_ROWS:
		var count: int = int(counts.get(row["key"], 0))
		set_value(row["key"], str(count), "value" if count > 0 else "muted")
	var colliders: Array = _snapshot["colliders"]
	if colliders.is_empty():
		for key: String in ["nearest", "nearest_class", "nearest_asset", "nearest_profile", "nearest_step", "nearest_component"]:
			set_value(key, "none in range", "muted")
	else:
		var nearest: Dictionary = colliders[0]
		var source: Dictionary = nearest["provenance"]
		set_value("nearest", "%s  %.1f m" % [_cut(source["object_id"], VALUE_CHARACTERS - 9), nearest["distance"]])
		_set_source("nearest_class", source["class"])
		_set_source("nearest_asset", str(source["asset"]).get_file())
		_set_source("nearest_profile", source["collision_profile"])
		_set_source("nearest_step", source["step"] if source["step"] != Index.NO_SOURCE else "", STEP_CHARACTERS)
		_set_source("nearest_component", source["component"] if source["component"] != Index.NO_SOURCE else "", STEP_CHARACTERS)
	_show_blocked()
	if shell != null:
		shell.call("_redraw_world")

func _set_source(key: String, text: String, limit: int = VALUE_CHARACTERS) -> void:
	if text.is_empty():
		set_value(key, Index.NO_SOURCE, "absent")
	else:
		set_value(key, _cut(text, limit))

func _show_blocked() -> void:
	var object_id: String = str(_last_blocked.get("object_id", ""))
	if object_id.is_empty():
		set_value("last_blocked", "none published" if _last_blocked.is_empty() else _cut(str(_last_blocked.get("error", Style.UNKNOWN))), "muted")
		return
	var step: String = Index.NO_SOURCE if _index == null else str(_index.call("provenance", object_id, _blocked_kind(object_id))["step"])
	set_value("last_blocked", _cut("%s %s" % [object_id.left(12), SHORT_STEPS.get(step, step)]), "absent" if step == Index.NO_SOURCE else "value")

func _blocked_kind(object_id: String) -> String:
	for collider: Dictionary in _snapshot.get("colliders", []):
		if collider["object_id"] == object_id:
			return collider["kind"]
	return ""

func draw_world() -> void:
	_ensure_wire()
	_wire.clear_surfaces()
	if _snapshot.is_empty():
		return
	var colors: Dictionary = {}
	for row: Dictionary in KIND_ROWS:
		colors[row["key"]] = row["color"]
	var origin: Vector3 = _snapshot["origin"]
	ring(origin + Vector3(0, 0.05, 0), float(_snapshot["radius"]), Color(1, 1, 1, 0.35))
	var by_kind: Dictionary = {}
	if is_item_enabled(Index.KIND_TERRAIN):
		by_kind[Index.KIND_TERRAIN] = (_snapshot["terrain_segments"] as PackedVector3Array).duplicate()
	var labelled: int = 0
	for collider: Dictionary in _snapshot["colliders"]:
		var kind: String = collider["kind"]
		if not is_item_enabled(kind):
			continue
		var points: PackedVector3Array = by_kind.get(kind, PackedVector3Array())
		by_kind.erase(kind)  # sole owner, so appending does not copy the array
		points.append_array(collider["segments"])
		by_kind[kind] = points
		if labelled < LABELLED:
			labelled += 1
			var aabb: AABB = collider["aabb"]
			var source: Dictionary = collider["provenance"]
			var top: Vector3 = Vector3(clampf(origin.x, aabb.position.x, aabb.end.x), aabb.end.y, clampf(origin.z, aabb.position.z, aabb.end.z))
			world_label(top + Vector3(0, 0.3, 0), "%s · %s" % [str(source["object_id"]).left(10), source["step"]], colors[kind])
	for row: Dictionary in KIND_ROWS:
		var points: PackedVector3Array = by_kind.get(row["key"], PackedVector3Array())
		if points.size() < 2:
			continue
		var color: Color = row["color"]
		var tint: PackedColorArray = PackedColorArray()
		tint.resize(points.size())
		tint.fill(color.darkened(0.3) if row["key"] == Index.KIND_TERRAIN else color)
		var arrays: Array = []
		arrays.resize(Mesh.ARRAY_MAX)
		arrays[Mesh.ARRAY_VERTEX] = points
		arrays[Mesh.ARRAY_COLOR] = tint
		_wire.add_surface_from_arrays(Mesh.PRIMITIVE_LINES, arrays)

func clear_world() -> void:
	super.clear_world()
	if _wire != null:
		_wire.clear_surfaces()

## Collider and terrain line vertices drawn by the last redraw.
func drawn_wire_vertices() -> int:
	var total: int = 0
	if _wire != null:
		for surface: int in _wire.get_surface_count():
			total += _wire.surface_get_array_len(surface)
	return total

## The wire mesh sits at the world origin (segments are world-space) and uses
## the same vertex-colour material settings as the immediate drawing, so it
## needs no shader of its own.
func _ensure_wire() -> void:
	if _wire != null:
		return
	_wire = ArrayMesh.new()
	_wire_instance = MeshInstance3D.new()
	_wire_instance.mesh = _wire
	_wire_instance.top_level = true
	_wire_instance.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	var material: StandardMaterial3D = StandardMaterial3D.new()
	material.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	material.vertex_color_use_as_albedo = true
	material.no_depth_test = true
	material.render_priority = 10
	_wire_instance.material_override = material
	add_child(_wire_instance)

static func _cut(text: String, limit: int = VALUE_CHARACTERS) -> String:
	return text if text.length() <= limit else text.left(limit - 1) + "…"
