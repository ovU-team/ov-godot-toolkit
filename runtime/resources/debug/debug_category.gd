class_name OVDebugCategory
extends Node3D
## One page of OVDebugShell: rows of colour swatch, name and value, optional
## visuals above the rows, optional extra panels and optional 3D drawings.
##
## A subclass sets `id` and `title` in _init() and overrides what it needs:
## - rows(): [{"key", "label", "color"}] in display order. Emit layout_changed
##   when the set of rows changes; the shell then rebuilds the column.
## - value_sample(): the widest value text expected, so a value column keeps
##   its width from tick to tick.
## - topics() and consume(): data the host pushes with OVDebugShell.publish().
## - refresh(): pulls from `provider` (OVDebugShell.set_provider()); called
##   while the category is on screen.
## - build_visuals(): a Control placed above the rows. Visuals come before text.
## - build_extra_panels(): Controls the shell places beside the column.
## - draw_world(): 3D drawings made with the helpers below. Called only while
##   the shell shows this category's drawings (active, or pinned).
## Values reach the panel through set_value(); the shell reads value_text() and
## value_tone(). A key without a value shows OVDebugStyle.UNKNOWN.
## Visibility toggles (edit mode) call set_item_enabled(); a category honours
## is_item_enabled() in draw_world().

const Style = preload("debug_style.gd")

signal layout_changed

var id: String = ""
var title: String = ""
## Host callback this category reads in refresh(); its return shape is the
## subclass's contract.
var provider: Callable = Callable()
## Shell this category is registered with; set by OVDebugShell.register_category().
var shell: Node3D

var _values: Dictionary = {}
var _enabled: Dictionary = {}
var _mesh: ImmediateMesh
var _mesh_instance: MeshInstance3D
var _labels: Array[Label3D] = []
var _label_count: int = 0
var _drawing: bool = false

func rows() -> Array[Dictionary]:
	return []

func value_sample() -> String:
	return "-00.00, -00.00, -00.00"

func topics() -> PackedStringArray:
	return PackedStringArray()

func consume(_topic: String, _data: Variant) -> void:
	pass

func refresh() -> void:
	pass

## Short text after the title in the panel header, such as a tick.
func subtitle() -> String:
	return ""

## Widest subtitle(), so the header keeps its width.
func subtitle_sample() -> String:
	return ""

func build_visuals() -> Control:
	return null

func build_extra_panels() -> Array[Control]:
	return []

func draw_world() -> void:
	pass

func set_value(key: String, text: String, tone: String = "value") -> void:
	var entry: Dictionary = {"text": text, "tone": tone}
	if _values.get(key, {}) != entry:
		_values[key] = entry

func clear_values() -> void:
	_values.clear()

func value_text(key: String) -> String:
	return _values.get(key, {}).get("text", Style.UNKNOWN)

func value_tone(key: String) -> String:
	return _values.get(key, {}).get("tone", "muted")

## Turns one row's drawing on or off; the row stays listed.
func set_item_enabled(key: String, enabled: bool) -> void:
	_enabled[key] = enabled
	if shell != null:
		shell.call("_item_toggled", self, key, enabled)

func is_item_enabled(key: String) -> bool:
	return _enabled.get(key, true)

## Rebuilds this category's 3D drawings; the shell calls it after new data and
## when the category becomes visible.
func redraw_world() -> void:
	_ensure_mesh()
	_mesh.clear_surfaces()
	_label_count = 0
	_drawing = true
	_mesh.surface_begin(Mesh.PRIMITIVE_LINES)
	draw_world()
	line(global_position, global_position, Color.TRANSPARENT)  # keeps the surface valid when nothing else was drawn
	_mesh.surface_end()
	_drawing = false
	for index: int in range(_label_count, _labels.size()):
		_labels[index].visible = false

func clear_world() -> void:
	if _mesh != null:
		_mesh.clear_surfaces()
	for label: Label3D in _labels:
		label.visible = false

## Whether draw_world() is running; drawing helpers do nothing otherwise.
func is_drawing() -> bool:
	return _drawing

func _ensure_mesh() -> void:
	if _mesh != null:
		return
	_mesh = ImmediateMesh.new()
	_mesh_instance = MeshInstance3D.new()
	var material: StandardMaterial3D = StandardMaterial3D.new()
	material.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	material.vertex_color_use_as_albedo = true
	material.no_depth_test = true
	material.render_priority = 10
	_mesh_instance.mesh = _mesh
	_mesh_instance.material_override = material
	_mesh_instance.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	add_child(_mesh_instance)

func line(from: Vector3, to: Vector3, color: Color) -> void:
	if not _drawing:
		return
	_mesh.surface_set_color(color)
	_mesh.surface_add_vertex(from - global_position)
	_mesh.surface_set_color(color)
	_mesh.surface_add_vertex(to - global_position)

func arrow(from: Vector3, to: Vector3, color: Color) -> void:
	line(from, to, color)
	var direction: Vector3 = to - from
	var length: float = direction.length()
	if length < 0.0001:
		return
	direction /= length
	var side: Vector3 = direction.cross(Vector3.UP if absf(direction.y) < 0.9 else Vector3.RIGHT).normalized()
	var head: float = minf(0.15, length * 0.35)
	line(to, to - direction * head + side * head * 0.5, color)
	line(to, to - direction * head - side * head * 0.5, color)

func ring(centre: Vector3, radius: float, color: Color) -> void:
	var segments: int = 32
	for index: int in segments:
		var a: float = TAU * index / segments
		var b: float = TAU * (index + 1) / segments
		line(centre + Vector3(cos(a), 0, sin(a)) * radius, centre + Vector3(cos(b), 0, sin(b)) * radius, color)

func cross(point: Vector3, half: float, color: Color) -> void:
	line(point - Vector3(half, 0, 0), point + Vector3(half, 0, 0), color)
	line(point - Vector3(0, half, 0), point + Vector3(0, half, 0), color)
	line(point - Vector3(0, 0, half), point + Vector3(0, 0, half), color)

func plane(point: Vector3, normal: Vector3, half: float, color: Color) -> void:
	var tangent: Vector3 = normal.cross(Vector3.UP if absf(normal.y) < 0.9 else Vector3.RIGHT).normalized() * half
	var bitangent: Vector3 = normal.cross(tangent).normalized() * half
	var corners: Array[Vector3] = [point + tangent + bitangent, point - tangent + bitangent, point - tangent - bitangent, point + tangent - bitangent]
	for index: int in 4:
		line(corners[index], corners[(index + 1) % 4], color)
	line(corners[0], corners[2], color)
	line(corners[1], corners[3], color)

## Wireframe box from `low` to `high`.
func box(low: Vector3, high: Vector3, color: Color) -> void:
	var corners: Array[Vector3] = []
	for index: int in 8:
		corners.append(Vector3(high.x if index & 1 else low.x, high.y if index & 2 else low.y, high.z if index & 4 else low.z))
	for edge: Array in [[0, 1], [2, 3], [4, 5], [6, 7], [0, 2], [1, 3], [4, 6], [5, 7], [0, 4], [1, 5], [2, 6], [3, 7]]:
		line(corners[edge[0]], corners[edge[1]], color)

## Billboard text at a world position, placed by the shell so it clears panels,
## the reserved band and earlier labels. Its physical size matches panel text.
func world_label(position: Vector3, text: String, color: Color) -> void:
	if not _drawing or shell == null:
		return
	var placed: Variant = shell.call("place_world_label", position, text)
	if placed == null:
		return
	if _label_count == _labels.size():
		var created: Label3D = Label3D.new()
		created.billboard = BaseMaterial3D.BILLBOARD_ENABLED
		created.no_depth_test = true
		created.fixed_size = true
		created.render_priority = 20
		created.outline_render_priority = 19
		add_child(created)
		_labels.append(created)
	var label: Label3D = _labels[_label_count]
	_label_count += 1
	label.font_size = shell.call("world_label_size")
	label.outline_size = maxi(roundi(Style.WORLD_LABEL_OUTLINE * label.font_size / float(Style.WORLD_LABEL_FONT_SIZE)), 2)
	label.pixel_size = shell.call("world_label_pixel_size")
	label.visible = true
	label.text = text
	label.modulate = color
	label.global_position = placed

## Visible world labels of the last drawing.
func world_labels() -> Array[Label3D]:
	var visible_labels: Array[Label3D] = []
	for label: Label3D in _labels:
		if label.visible:
			visible_labels.append(label)
	return visible_labels
