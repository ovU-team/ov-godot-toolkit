shader_type spatial;
// Source terrain surface, sunlit: the look a world has when it has no ground lightmap (UNB-058, UNB-057, UNB-207 terrain).
// Torque-split triangles from OVTerrainMesh, blended as the 2015 Mac client's Blender does (the blend is shared with the lightmapped
// variant in source_terrain_blend.gdshaderinc) and lit by the engine's sun and ambient. This is the default shader of the native terrain
// runtime. A world that has a usable lighting record is switched to source_terrain_lightmap.gdshader by the client's
// TerrainLightmapBinding; a world without one keeps this shader unchanged.
render_mode blend_mix, depth_draw_opaque, cull_back, diffuse_burley, specular_schlick_ggx;

uniform sampler2D square_layers : hint_default_white, filter_nearest, repeat_disable;
uniform sampler2D corner_00 : hint_default_black, filter_nearest, repeat_disable;
uniform sampler2D corner_10 : hint_default_black, filter_nearest, repeat_disable;
uniform sampler2D corner_01 : hint_default_black, filter_nearest, repeat_disable;
uniform sampler2D corner_11 : hint_default_black, filter_nearest, repeat_disable;
// Raw bytes: the byte arithmetic above must not see sRGB decoding; the result is decoded once at the end.
// Sampling (UNB-049, UNB-058): the original samples terrain textures trilinearly (OpenGL::textureTrilinear in every
// preset above 1) and adds anisotropy from preset 3 (OpenGL::textureAnisotropy). The anisotropic hint follows the
// viewport's anisotropic_filtering_level, which the client maps from that preset; at level 0 it is plain trilinear.
uniform sampler2DArray layers : filter_linear_mipmap_anisotropic, repeat_enable;
uniform int layer_count = 1;
uniform vec2 grid_origin = vec2(-1024.0, -1024.0);
uniform float grid_spacing = 8.0;
// UNB-025 debug layer: a host project declares this global bool (project.godot [shader_globals], default false).
// True shows the first layer of each square as it is, the one-layer path, instead of the original blend.
global uniform bool ovu_layer_off_terrain_blend;

#include "res://addons/ov_toolkit/resources/shaders/source_terrain_blend.gdshaderinc"

varying vec2 square_position;

void vertex() {
	square_position = ov_terrain_square_position(VERTEX);
}

vec3 srgb_to_linear(vec3 c) {
	return mix(c / 12.92, pow((c + 0.055) / 1.055, vec3(2.4)), step(0.04045, c));
}

void fragment() {
	vec3 bytes = ov_terrain_blended_bytes(square_position);
	ALBEDO = srgb_to_linear(bytes / 255.0);
	ROUGHNESS = 1.0;
	SPECULAR = 0.2;
}
