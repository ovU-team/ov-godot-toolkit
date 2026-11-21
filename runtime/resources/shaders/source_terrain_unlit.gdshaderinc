// The terrain surface of every world: the blended ground layers times the block's lightmap page.
//
// The original draws terrain with GL lighting off (0x646260 is called before TerrainRender::renderBlock 0x60f260) and the terrain
// renderer sets no material, shininess or specular anywhere, so there is no sun, ambient or specular term here. The ground is the
// blended layers modulated by the page on texture unit 1 with RGB scale 2.0 (constant 0x753778), in gamma space. That separate
// lightmap x2 pass is the original's multitexture path (0x645700: sgBlendedTerrainDynamicLighting is 1, ARB_multitexture is present
// and not disabled, and the card has more than 2 texture units), which ovU follows. The original's fallback, used when those
// conditions fail, bakes the real lightmap into the blend instead; ovU does not implement it.
//     final = clamp(2 * lightmap * blended ground)
// where the lightmap value is the 5-bit channel c / 31. Every terrain block owns a page: a world whose saved lighting does not match
// its mission is relit live and the result saved (0x654550, 0x65b550, 0x657c80), which the converter reproduces, so no shader path
// lights the ground another way. The layers were blended against a constant neutral lumel: the lumel map is filled with 0x7bdf
// (written at 0x60e31c), which unpacks to 15 in every channel, and the blender's lumel multiply is
// out = min(255, 4 * ((texel * c) >> 6)), about c / 16 per channel. That multiply by 15 is applied to the blended byte below.
// One-layer squares are multiplied too: cases 0 and 1 of the blender at 0x5f3480 jump to 0x5f3740, the lumel multiply.
// Texture coordinates are object-linear: S = x / (256 * squareSize), T = y / (256 * squareSize) (planes 0x610528-0x6105ac), one
// 512 x 512 page per 256-square block (two texels per square), linear filtering, repeating, so each tiled copy of the block repeats
// the page. The block origin is -128 * squareSize (grid_origin), the corner the converter wrote the page for.
// The detail pass (a further x2 after the lightmap, drawn over the near ground) follows source_terrain_detail.gdshaderinc: a per-vertex
// alpha from the camera distance, then final = 2 * lit ground * lerp(0.5, detail, a). Its texture coordinates are object-linear too:
// u = x * 62 / textureWidth, v = y * 62 / textureHeight with x, y the block coordinates in world units (62.0 at 0x78e430), repeating.
// Not here yet: the scene haze term of the alpha (the terrain has no fog; H is 0), the ground cache resolution and 16-bit precision.
//
// Shared by source_terrain.gdshader and source_terrain_lightmap.gdshader, which differ only in name: the client attaches the
// second one when it binds a page, and the native terrain runtime starts with the first.

#include "res://addons/ov_toolkit/resources/shaders/original_lightmap.gdshaderinc"
#include "res://addons/ov_toolkit/resources/shaders/source_terrain_detail.gdshaderinc"
uniform sampler2D square_layers : hint_default_white, filter_nearest, repeat_disable;
uniform sampler2D corner_00 : hint_default_black, filter_nearest, repeat_disable;
uniform sampler2D corner_10 : hint_default_black, filter_nearest, repeat_disable;
uniform sampler2D corner_01 : hint_default_black, filter_nearest, repeat_disable;
uniform sampler2D corner_11 : hint_default_black, filter_nearest, repeat_disable;
// Raw bytes: the byte arithmetic above must not see sRGB decoding; the result is decoded once at the end.
// Sampling: the original samples terrain textures trilinearly (OpenGL::textureTrilinear in every
// preset above 1) and adds anisotropy from preset 3 (OpenGL::textureAnisotropy). The anisotropic hint follows the
// viewport's anisotropic_filtering_level, which the client maps from that preset; at level 0 it is plain trilinear.
uniform sampler2DArray layers : filter_linear_mipmap_anisotropic, repeat_enable;
uniform int layer_count = 1;
uniform vec2 grid_origin = vec2(-1024.0, -1024.0);
uniform float grid_spacing = 8.0;
// Debug layer: a host project declares this global bool (project.godot [shader_globals], default false).
// True shows the first layer of each square as it is, the one-layer path, instead of the original blend.
global uniform bool ovu_layer_off_terrain_blend;

#include "res://addons/ov_toolkit/resources/shaders/source_terrain_blend.gdshaderinc"

// Debug layer for the baked ground lighting: true shows the neutral factor instead of the page. The neutral factor exists
// for these two cases only: the debug layer, and an unbound material (lightmap_present false) in the moment before the client
// attaches the world's page. It is not a lighting path for any world: the original has no pageless ground, every terrain block
// always owns a page, so a world is not complete until its page is bound.
global uniform bool ovu_layer_off_terrain_lightmap;
// The block's lightmap page as raw bytes (no source_color) and whether the world has one.
uniform sampler2D lightmap_page : filter_linear, repeat_enable;
uniform bool lightmap_present = false;
uniform float rgb_scale = 2.0;

// The block's detail texture as stored bytes (no source_color), mipmapped, linear magnification, LINEAR_MIPMAP_LINEAR minification
// ($pref::OpenGL::textureTrilinear, default 1); and $pref::Terrain::enableDetails (0x7f2e08, default 1).
uniform sampler2D detail_texture : filter_linear_mipmap, repeat_enable;
uniform bool detail_present = false;
uniform bool detail_enabled = true;

varying vec2 square_position;
varying float detail_alpha;

void vertex() {
	square_position = ov_terrain_square_position(VERTEX);
	// d is the true 3D distance camera to vertex. The scene haze H is 0 here (no fog term in this terrain yet).
	float range = ov_detail_range(grid_spacing, ov_detail_projection_scale(VIEWPORT_SIZE.x, PROJECTION_MATRIX[0][0]));
	detail_alpha = ov_detail_alpha(distance(CAMERA_POSITION_WORLD, (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz), range, 0.0);
}

// Blender lumel multiply with the neutral lumel c = 15: out = min(255, 4 * ((texel * 15) >> 6)) per channel, on bytes.
vec3 neutral_lumel(vec3 bytes) {
	return min(vec3(255.0), 4.0 * floor(bytes * 15.0 / 64.0));
}

// Page coordinates of a point given in squares from the block corner: S = x / (256 * squareSize) is x in squares / 256.
vec2 lightmap_uv(vec2 position_in_squares) {
	return position_in_squares / 256.0;
}

void fragment() {
	vec3 bytes = neutral_lumel(ov_terrain_blended_bytes(square_position));
	vec3 light = (lightmap_present && !ovu_layer_off_terrain_lightmap) ? texture(lightmap_page, lightmap_uv(square_position)).rgb : ov_lightmap_neutral(rgb_scale);
	vec3 lit = ov_lightmap_modulate(light, bytes / 255.0, rgb_scale);
	if (detail_present && detail_enabled) {
		vec2 detail_uv = square_position * grid_spacing * 62.0 / vec2(textureSize(detail_texture, 0));
		lit = ov_detail_blend(lit, texture(detail_texture, detail_uv).rgb, detail_alpha);
	}
	ALBEDO = ov_gamma_to_output(lit);
}