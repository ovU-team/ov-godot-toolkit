extends "motion_category.gd"
## Network: local predicted and authority positions, the correction between
## them, replayed ticks, peer states (received, extrapolated, prediction ticks)
## and the warp correction path.

func _init() -> void:
	id = "network"
	title = "Network"
