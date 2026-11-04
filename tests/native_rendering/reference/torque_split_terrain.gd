extends RefCounted
## Torque TerrainBlock level-0 triangulation for the SLI-007 source footprint.
##
## Binary evidence (onverse.bin sha1 47e2e1f5..., stripped i386 ELF):
## - Grid build at 0x0836d8d0 walks levels 8..0. For level 0 (0x0836e02f..0x0836e062)
##   it sets GridSquare::Split45 (flags bit 0x1) exactly when ((x ^ y) & 1) == 0;
##   height deviance only chooses splits for coarser LOD levels.
## - TerrainBlock::getHeight at 0x0836b100 floors x/y, wraps with & 0xff, returns
##   false for flags & 0x2 (Empty), then interpolates on triangles:
##   Split45: fx > fy -> (BL, BR, TR), else (BL, TL, TR)        (diagonal BL-TR)
##   other:   fx + fy < 1 -> (BL, BR, TL), else (BR, TR, TL)    (diagonal BR-TL)
## - getNormal variants (0x0836bb5a, 0x0836bdd2), ray casting (0x08367d29) and the
##   polylist/convex emitter (0x0836718e) read the same flags bit 0x1.
## Godot axes: X = source x, Y = height, Z = -source y, so source (x, y) sits at
## (origin_x + x * spacing, h, -(origin_y + y * spacing)).

const SPLIT_RULE := "torque_level0_split45_when_x_xor_y_even"


static func is_split45(source_x: int, source_y: int) -> bool:
	return ((source_x ^ source_y) & 1) == 0


## Copies the 256x256 source footprint out of the centered 512x512 canvas.
static func source_heights(height_image: Image, width: int, depth: int) -> PackedFloat32Array:
	var heights := PackedFloat32Array()
	heights.resize(width * depth)
	for source_y: int in range(depth):
		var canvas_y := 384 - source_y
		for source_x: int in range(width):
			var canvas_x := 128 + source_x
			heights[source_y * width + source_x] = height_image.get_pixel(canvas_x, canvas_y).r
	return heights


## Triangle corner offsets (dx, dy) in source units, ordered clockwise when seen
## from above in Godot (front faces and ConcavePolygonShape3D normals point +Y).
static func square_triangles(source_x: int, source_y: int) -> Array[Vector2i]:
	if is_split45(source_x, source_y):
		# Diagonal BL-TR: (BL, BR, TR) and (BL, TL, TR).
		return [Vector2i(0, 0), Vector2i(1, 1), Vector2i(1, 0), Vector2i(0, 0), Vector2i(0, 1), Vector2i(1, 1)]
	# Diagonal BR-TL: (BL, BR, TL) and (BR, TR, TL).
	return [Vector2i(0, 0), Vector2i(0, 1), Vector2i(1, 0), Vector2i(1, 0), Vector2i(0, 1), Vector2i(1, 1)]


## Builds collision faces and an indexed render mesh from the same triangles.
static func build(heights: PackedFloat32Array, width: int, depth: int, origin: Vector2, spacing: float) -> Dictionary:
	var vertices := PackedVector3Array()
	vertices.resize(width * depth)
	var normals := PackedVector3Array()
	normals.resize(width * depth)
	var uvs := PackedVector2Array()
	uvs.resize(width * depth)
	for source_y: int in range(depth):
		var y_low := maxi(source_y - 1, 0)
		var y_high := mini(source_y + 1, depth - 1)
		for source_x: int in range(width):
			var index := source_y * width + source_x
			vertices[index] = Vector3(origin.x + source_x * spacing, heights[index], -(origin.y + source_y * spacing))
			# Alpha texel centres line up with source vertices.
			uvs[index] = Vector2((source_x + 0.5) / float(width), (source_y + 0.5) / float(depth))
			var x_low := maxi(source_x - 1, 0)
			var x_high := mini(source_x + 1, width - 1)
			var slope_x := (heights[source_y * width + x_high] - heights[source_y * width + x_low]) / (float(x_high - x_low) * spacing)
			var slope_y := (heights[y_high * width + source_x] - heights[y_low * width + source_x]) / (float(y_high - y_low) * spacing)
			# dh/dX = slope_x; dh/dZ = -slope_y because Z = -source y.
			normals[index] = Vector3(-slope_x, 1.0, slope_y).normalized()
	var squares_x := width - 1
	var squares_y := depth - 1
	var indices := PackedInt32Array()
	indices.resize(squares_x * squares_y * 6)
	var faces := PackedVector3Array()
	faces.resize(squares_x * squares_y * 6)
	var cursor := 0
	for source_y: int in range(squares_y):
		for source_x: int in range(squares_x):
			for corner: Vector2i in square_triangles(source_x, source_y):
				var vertex_index := (source_y + corner.y) * width + source_x + corner.x
				indices[cursor] = vertex_index
				faces[cursor] = vertices[vertex_index]
				cursor += 1
	var arrays: Array = []
	arrays.resize(Mesh.ARRAY_MAX)
	arrays[Mesh.ARRAY_VERTEX] = vertices
	arrays[Mesh.ARRAY_NORMAL] = normals
	arrays[Mesh.ARRAY_TEX_UV] = uvs
	arrays[Mesh.ARRAY_INDEX] = indices
	var mesh := ArrayMesh.new()
	mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	return {"mesh": mesh, "faces": faces, "triangle_count": indices.size() / 3, "vertex_count": vertices.size()}


## Port of TerrainBlock::getHeight (0x0836b100) over the converted footprint.
## Returns NAN outside the 255x255 squares built here (Torque wraps instead).
static func height_at(heights: PackedFloat32Array, width: int, depth: int, origin: Vector2, spacing: float, world_x: float, world_z: float) -> float:
	var xp := (world_x - origin.x) / spacing
	var yp := (-world_z - origin.y) / spacing
	var x := floori(xp)
	var y := floori(yp)
	if x < 0 or y < 0 or x >= width - 1 or y >= depth - 1:
		return NAN
	var fx := xp - x
	var fy := yp - y
	var bl := heights[y * width + x]
	var br := heights[y * width + x + 1]
	var tl := heights[(y + 1) * width + x]
	var tr := heights[(y + 1) * width + x + 1]
	if is_split45(x, y):
		if fx > fy:
			return bl + fx * (br - bl) + fy * (tr - br)
		return bl + fx * (tr - tl) + fy * (tl - bl)
	if 1.0 - fx > fy:
		return bl + fx * (br - bl) + fy * (tl - bl)
	return tr + (1.0 - fx) * (tl - tr) + (1.0 - fy) * (br - tr)


## Packs eight source alpha planes (layer * w * d + y * w + x) into two RGBA8 maps.
static func alpha_textures(alpha_bytes: PackedByteArray, width: int, depth: int) -> Array[ImageTexture]:
	var result: Array[ImageTexture] = []
	var pixels := width * depth
	for group: int in 2:
		var packed := PackedByteArray()
		packed.resize(pixels * 4)
		for channel: int in 4:
			var plane := alpha_bytes.slice((group * 4 + channel) * pixels, (group * 4 + channel + 1) * pixels)
			for index: int in pixels:
				packed[index * 4 + channel] = plane[index]
		result.append(ImageTexture.create_from_image(Image.create_from_data(width, depth, false, Image.FORMAT_RGBA8, packed)))
	return result
