extends "../debug_category.gd"
## Performance: engine frame, draw and memory values the toolkit reads itself,
## plus rows fed by a host provider.
##
## Provider contract: provider.call() returns either an Array of
## {"key", "label", "value", "color" (optional)} rows in display order, or a
## Dictionary {label: value}, or a Dictionary whose "rows" key holds that Array. Host rows follow the engine rows; a changed set
## of host rows lays the panel out again. Hosts set it with
## OVDebugShell.set_provider("performance", callable).
##
## A host can supply the graph's samples (frame times in ms, oldest first) as
## the Dictionary key "frame_samples"; the key is not a row. Taking the last 240. Without it the
## category records the engine's frame time itself on every refresh() frame.
##
## engine_sampler returns {engine row key: text}; it defaults to the engine's
## Performance monitors and can be replaced for reproducible captures.

const ENGINE_ROWS: Array[Dictionary] = [
	{"key": "fps", "label": "FPS", "color": Color(0.4, 1.0, 0.6)},
	{"key": "frame_ms", "label": "Frame time", "color": Color(1.0, 0.85, 0.3)},
	{"key": "draw_calls", "label": "Draw calls", "color": Color(0.6, 0.85, 1.0)},
	{"key": "memory", "label": "Static memory", "color": Color(0.9, 0.6, 1.0)},
]
const HOST_COLOR: Color = Color(0.8, 0.8, 0.8)
## Frame times the graph keeps, and the 60 and 30 fps reference lines (ms).
const GRAPH_SAMPLES: int = 240
const GRAPH_REFERENCES: Array[float] = [16.7, 33.3]

var engine_sampler: Callable = sample_engine

var _host_rows: Array[Dictionary] = []
var _frames: PackedFloat32Array = PackedFloat32Array()
var _host_frames: bool = false
var _last_frame: int = -1
var _graph: Control

func _init() -> void:
	id = "performance"
	title = "Performance"

func rows() -> Array[Dictionary]:
	var all: Array[Dictionary] = ENGINE_ROWS.duplicate()
	all.append_array(_host_rows)
	return all

func value_sample() -> String:
	return "-000000.00 ms"

func build_visuals() -> Control:
	_graph = Style.graph()
	_graph.name = "FrameGraph"
	_graph.capacity = GRAPH_SAMPLES
	_graph.floor_value = GRAPH_REFERENCES[1] * 1.5
	_graph.references = PackedFloat32Array(GRAPH_REFERENCES)
	_graph.samples = _frames
	return _graph

## Frame times currently graphed, in ms, oldest first.
func frame_samples() -> PackedFloat32Array:
	return _frames

## Adds one frame time (ms), keeping the last GRAPH_SAMPLES.
func record_frame(milliseconds: float) -> void:
	_frames.append(milliseconds)
	if _frames.size() > GRAPH_SAMPLES:
		_frames.remove_at(0)
	_show_frames()

func _show_frames() -> void:
	if is_instance_valid(_graph):
		_graph.samples = _frames

func refresh() -> void:
	var process_frame: int = Engine.get_process_frames()
	if not _host_frames and process_frame != _last_frame:
		_last_frame = process_frame
		record_frame(get_process_delta_time() * 1000.0)
	var engine: Dictionary = engine_sampler.call() if engine_sampler.is_valid() else {}
	for row: Dictionary in ENGINE_ROWS:
		var key: String = row["key"]
		if engine.has(key):
			set_value(key, str(engine[key]))
		else:
			set_value(key, Style.UNKNOWN, "muted")
	var provided: Variant = provider.call() if provider.is_valid() else []
	var host: Array[Dictionary] = []
	var values: Dictionary = {}
	_host_frames = false
	if provided is Dictionary and provided.has("rows"):
		var frames: Variant = provided.get("frame_samples")
		_host_frames = frames != null
		if _host_frames:
			_frames = PackedFloat32Array(frames).slice(-GRAPH_SAMPLES)
			_show_frames()
		provided = provided["rows"]
	if provided is Dictionary:
		if provided.has("frame_samples"):
			_host_frames = true
			_frames = PackedFloat32Array(provided["frame_samples"]).slice(-GRAPH_SAMPLES)
			_show_frames()
		for label: Variant in provided:
			if label == "frame_samples":
				continue
			host.append({"key": "host:" + str(label), "label": str(label), "color": HOST_COLOR})
			values["host:" + str(label)] = provided[label]
	elif provided is Array:
		for entry: Variant in provided:
			if entry is Dictionary and entry.has("key"):
				var key: String = "host:" + str(entry["key"])
				host.append({"key": key, "label": str(entry.get("label", entry["key"])), "color": entry.get("color", HOST_COLOR)})
				values[key] = entry.get("value")
	if host != _host_rows:
		_host_rows = host
		layout_changed.emit()
	for row: Dictionary in _host_rows:
		var value: Variant = values.get(row["key"])
		if value == null:
			set_value(row["key"], Style.UNKNOWN, "muted")
		else:
			set_value(row["key"], str(value))

## Engine values from the Performance monitors, formatted for the rows.
static func sample_engine() -> Dictionary:
	return {
		"fps": "%d" % roundi(Performance.get_monitor(Performance.TIME_FPS)),
		"frame_ms": "%.2f ms" % (Performance.get_monitor(Performance.TIME_PROCESS) * 1000.0),
		"draw_calls": "%d" % int(Performance.get_monitor(Performance.RENDER_TOTAL_DRAW_CALLS_IN_FRAME)),
		"memory": "%.1f MB" % (Performance.get_monitor(Performance.MEMORY_STATIC) / 1048576.0),
	}
