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
//
// Lighting (UNB-057, UNB-207 terrain): the ground has no live sun or ambient light in the original; its lighting is the baked terrain
// lightmap. TerrainRender::renderBlock (0x60f260) binds that page on texture unit 1 with GL_COMBINE MODULATE and RGB scale 2.0
// (constant 0x753778), so in gamma space
//     final = clamp(2 * lightmap * blended ground)
// where the lightmap value is the 5-bit channel c / 31. The layers were blended against a constant neutral lumel: the lumel map is
// filled with 0x7bdf (written at 0x60e31c), which unpacks to 15 in every channel, and the blender's lumel multiply is
// out = min(255, 4 * ((texel * c) >> 6)), about c / 16 per channel. That multiply by 15 is applied to the blended byte below.
// (The packet's multiply formula was taken from research; only the constant 0x7bdf at 0x60e31c was re-read here. Whether the
// one-layer path of blend_c also multiplies is not established; it is multiplied here as the other paths are.)
// Texture coordinates are world-space object-linear: S = x / (256 * squareSize), T = y / (256 * squareSize), one 512 x 512 page per
// 256-square block (two texels per square), linear filtering, repeating, so each tiled copy of the block repeats the page. The
// block origin is -128 * squareSize (grid_origin), the same corner the converter wrote the page for.
// Without a page (lightmap_present false) or with the debug layer off, the factor is the neutral 0.5, which the scale makes 1.0, so
// the ground keeps its blended colour and is never black. The shader is unshaded: no engine sun or ambient is added.
// The detail texture stage (a further x2 after the lightmap) is not in this shader; the terrain has no detail texture here yet.
render_mode blend_mix, depth_draw_opaque, cull_back, unshaded;

#include "res://addons/ov_toolkit/resources/shaders/original_lightmap.gdshaderinc"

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
// UNB-025 debug layer for the baked ground lighting: true shows the neutral factor instead of the page.
global uniform bool ovu_layer_off_terrain_lightmap;
// The block's lightmap page as raw bytes (no source_color) and whether the world has one.
uniform sampler2D lightmap_page : filter_linear, repeat_enable;
uniform bool lightmap_present = false;
uniform float rgb_scale = 2.0;

varying vec2 square_position;

void vertex() {
	// Mesh-local coordinates: copies of the block (tile = 1) share one mesh, so squares repeat with period 256.
	square_position = vec2(VERTEX.x - grid_origin.x, -VERTEX.z - grid_origin.y) / grid_spacing;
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
	bytes = neutral_lumel(bytes);
	vec3 light = (lightmap_present && !ovu_layer_off_terrain_lightmap) ? texture(lightmap_page, lightmap_uv(square_position)).rgb : ov_lightmap_neutral(rgb_scale);
	ALBEDO = ov_gamma_to_output(ov_lightmap_modulate(light, bytes / 255.0, rgb_scale));
}
