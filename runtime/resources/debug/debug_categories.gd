class_name OVDebugCategories
extends RefCounted
## The toolkit's built-in debug categories, in tab order.
##
## skills/debug-panel/scaffold_panel.py adds new categories between the
## scaffold markers; keep the markers.

const OVERVIEW = preload("categories/overview_category.gd")
const MOVEMENT = preload("categories/movement_category.gd")
const COLLISION = preload("categories/collision_category.gd")
const NETWORK = preload("categories/network_category.gd")
# scaffold:preloads begin
const PERFORMANCE = preload("categories/performance_category.gd")
const WORLD_COLLISION = preload("categories/world_collision_category.gd")
# scaffold:preloads end

## New instances of every built-in category.
static func create_all() -> Array[Node3D]:
	var categories: Array[Node3D] = [
		OVERVIEW.new(),
		MOVEMENT.new(),
		COLLISION.new(),
		NETWORK.new(),
		# scaffold:instances begin
		PERFORMANCE.new(),
		WORLD_COLLISION.new(),
		# scaffold:instances end
	]
	return categories

## Registers every built-in category with `shell` (an OVDebugShell).
static func install(shell: Node3D) -> void:
	for category: Node3D in create_all():
		shell.call("register_category", category)
