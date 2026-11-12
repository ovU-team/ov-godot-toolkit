shader_type spatial;
// Source terrain surface: Torque-split triangles from OVTerrainMesh, blended as the 2015 Mac client's Blender does (UNB-058).
//
// Per square (Blender::blend_c, Mac 0.7.3 0x3662a0):
//  * layers = the first four layers, in ascending order, that have a non-zero layer-map value at any of the square's
//    four corners (map indices wrapped with & 0xff; TerrainFile::buildGridMap 0x22b8c0-0x22b914; the cap is cmp ebx, 4 at 0x36657b);
//  * one layer: the texture as it is (blend_c uses the texture pointer directly);
//  * two to four layers (_doSquare2/3/4, 0x2d1b26 / 0x2d17f1 / 0x2d13c2): each layer's weight is the corner value << 7, interpolated
//    bilinearly across the square with the corners (x,y) (x+1,y) (x,y+1) (x+1,y+1); each colour byte becomes
//    (t * weight) >> 16 (pmulhw), the layer terms are added as bytes (paddb, wrapping at 256) and the sum is doubled (paddb again, wrapping).
//    There is no normalisation: weights summing above 255 overflow and wrap, exactly as in the original.
// Differences kept from the original's CPU bake: layer textures are sampled with mipmaps and linear filtering at the fragment, and
// the original's stepwise integer interpolation is evaluated in floating point (under one byte of difference).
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
// True shows the first layer of each square as it is, the one-layer path below, instead of the original blend.
global uniform bool ovu_layer_off_terrain_blend;

varying vec2 square_position;

void vertex() {
	// Mesh-local coordinates: copies of the block (tile = 1) share one mesh, so squares repeat with period 256.
	square_position = vec2(VERTEX.x - grid_origin.x, -VERTEX.z - grid_origin.y) / grid_spacing;
}

vec3 srgb_to_linear(vec3 c) {
	return mix(c / 12.92, pow((c + 0.055) / 1.055, vec3(2.4)), step(0.04045, c));
}

void fragment() {
	vec2 square = floor(square_position);
	vec2 fraction = square_position - square;
	ivec2 cell = ivec2(mod(square, 256.0));
	// One texture repeat covers 8 squares (Blender::addSourceTexture 0x08363fc0); the block origin is a multiple of 8 squares.
	vec2 layer_uv = square_position / 8.0;
	vec2 dx = dFdx(layer_uv);
	vec2 dy = dFdy(layer_uv);
	vec4 ids = texelFetch(square_layers, cell, 0) * 255.0;
	vec4 c00 = floor(texelFetch(corner_00, cell, 0) * 255.0 + 0.5);
	vec4 c10 = floor(texelFetch(corner_10, cell, 0) * 255.0 + 0.5);
	vec4 c01 = floor(texelFetch(corner_01, cell, 0) * 255.0 + 0.5);
	vec4 c11 = floor(texelFetch(corner_11, cell, 0) * 255.0 + 0.5);
	vec4 weight = mix(mix(c00, c10, fraction.x), mix(c01, c11, fraction.x), fraction.y) * 128.0;
	vec3 sum = vec3(0.0);
	int count = 0;
	vec3 first = vec3(0.0);
	for (int i = 0; i < 4; i++) {
		float id = ids[i];
		if (id > 254.5 || int(id + 0.5) >= layer_count) {
			continue;
		}
		vec3 texel = floor(textureGrad(layers, vec3(layer_uv, id), dx, dy).rgb * 255.0 + 0.5);
		if (count == 0) {
			first = texel;
		}
		// pmulhw: (texel * weight) >> 16, one byte per colour channel.
		sum += floor(texel * weight[i] / 65536.0);
		count++;
	}
	vec3 bytes;
	if (count == 0) {
		// No layer joins the square (all four corners zero): the original reuses stale memory here; layer 0 is shown instead.
		bytes = floor(textureGrad(layers, vec3(layer_uv, 0.0), dx, dy).rgb * 255.0 + 0.5);
	} else if (count == 1 || ovu_layer_off_terrain_blend) {
		bytes = first;
	} else {
		// paddb of the layer terms, then paddb of the sum with itself: both wrap modulo 256.
		bytes = mod(2.0 * mod(sum, 256.0), 256.0);
	}
	ALBEDO = srgb_to_linear(bytes / 255.0);
	ROUGHNESS = 1.0;
	SPECULAR = 0.2;
}
