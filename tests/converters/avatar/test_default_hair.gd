extends SceneTree

func _initialize() -> void:
	_run.call_deferred()

func _run() -> void:
	const AVATAR_SCENE := "res://generated/sli010/avatar/avatar.tscn"
	if not ResourceLoader.exists(AVATAR_SCENE):
		push_error("converted avatar scene %s is not present; run the world catalog avatar converter into this project first" % AVATAR_SCENE)
		quit(1)
		return
	var packed: PackedScene = load(AVATAR_SCENE) as PackedScene
	var avatar: Node3D = packed.instantiate() as Node3D
	root.add_child(avatar)
	await process_frame
	var hair: MeshInstance3D = avatar.get_node("DefaultHair") as MeshInstance3D
	var skeleton: Skeleton3D = avatar.get_node("Skeleton3D") as Skeleton3D
	assert(hair.mesh.get_surface_count() > 0)
	assert(hair.skin.get_bind_count() == skeleton.get_bone_count())
	assert(hair.get_node(hair.skeleton) == skeleton)
	assert((hair.mesh.surface_get_material(0) as StandardMaterial3D).albedo_texture != null)
	var head: int = skeleton.find_bone("Bip01 Head")
	assert(head >= 0)
	var rest_head: Vector3 = skeleton.get_bone_global_pose(head).origin
	var hair_rest: AABB = _skinned_bounds(hair, skeleton)
	assert(hair_rest.get_center().distance_to(rest_head) < 0.3)
	skeleton.set_bone_pose_position(head, skeleton.get_bone_pose_position(head) + Vector3(0.0, 0.0, 0.25))
	var moved_head: Vector3 = skeleton.get_bone_global_pose(head).origin
	var hair_moved: AABB = _skinned_bounds(hair, skeleton)
	assert((hair_moved.get_center() - hair_rest.get_center()).distance_to(moved_head - rest_head) < 0.02)
	skeleton.reset_bone_poses()
	avatar.call("apply_appearance", {"hair_asset_id": ""})
	assert(not hair.visible)
	avatar.call("apply_appearance", {"hair_asset_id": "male/hair/hair.base"})
	assert(hair.visible)
	avatar.free()
	print("DEFAULT_HAIR_OK source mesh, texture, skeleton, bind space, head follow and appearance selection")
	quit(0)

## CPU-skins the hair surface with its Skin binds to measure where it renders.
func _skinned_bounds(hair: MeshInstance3D, skeleton: Skeleton3D) -> AABB:
	var arrays: Array = hair.mesh.surface_get_arrays(0)
	var vertices: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
	var bones: PackedInt32Array = arrays[Mesh.ARRAY_BONES]
	var weights: PackedFloat32Array = arrays[Mesh.ARRAY_WEIGHTS]
	@warning_ignore("integer_division")
	var stride: int = bones.size() / vertices.size()
	var bounds: AABB = AABB()
	for index: int in vertices.size():
		var skinned: Vector3 = Vector3.ZERO
		for slot: int in stride:
			var weight: float = weights[index * stride + slot]
			if weight <= 0.0:
				continue
			var bind_index: int = bones[index * stride + slot]
			var bone: int = hair.skin.get_bind_bone(bind_index)
			var matrix: Transform3D = skeleton.get_bone_global_pose(bone) * hair.skin.get_bind_pose(bind_index)
			skinned += weight * (matrix * vertices[index])
		bounds = AABB(skinned, Vector3.ZERO) if index == 0 else bounds.expand(skinned)
	return bounds
