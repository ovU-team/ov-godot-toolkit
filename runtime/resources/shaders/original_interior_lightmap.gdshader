shader_type spatial;
// UNB-057: 2015 interior base lighting. Interior::renderLights (0x5a1a50) puts
// the lightmap page on texture unit 0 with GL_REPLACE and the material texture
// on unit 1 with GL_MODULATE and RGB scale 2 (sgSetupState 0x645830, constant
// 0x753778 = 2.0). Both are 8-bit values used as stored, so the combine is
// clamp(2 * lightmap * material) in gamma space, with no sun or ambient term.
// Detail-map stages (0x6439c0, 0x643fc0) and distance haze (0x5d5c90) are not
// part of this shader; UNB-056 and the haze outcome own them.
//
// unshaded + fog_disabled stop Godot's sun, ambient and fog from lighting the
// baked surface a second time.
render_mode blend_mix, depth_draw_opaque, cull_back, unshaded, fog_disabled;

// No source_color hint: both textures are fetched as the raw bytes the 2015
// client uploaded (GL_RGB8, 0x66a320), not sRGB-decoded.
uniform sampler2D lightmap_texture : filter_linear, repeat_enable;
uniform sampler2D material_texture : filter_linear_mipmap, repeat_enable;
uniform float rgb_scale = 2.0;
// UNB-025 debug layer: a host project declares this global bool (project.godot [shader_globals], default false) and
// sets it from a debug toggle. True shows the plain material texture, unlit, which is the legacy look without the
// lightmap. One uniform read per fragment; false (the default) leaves the result above unchanged.
global uniform bool ovu_layer_off_interior_lightmap;

vec3 gamma_to_output(vec3 c) {
	// The renderer writes ALBEDO as linear light and encodes to sRGB on output
	// unless OUTPUT_IS_SRGB. Pre-decoding with the exact sRGB curve makes the
	// stored 8-bit gamma-space result appear unchanged on screen.
	if (OUTPUT_IS_SRGB) {
		return c;
	}
	bvec3 cutoff = lessThan(c, vec3(0.04045));
	vec3 higher = pow((c + vec3(0.055)) / vec3(1.055), vec3(2.4));
	return mix(higher, c / vec3(12.92), cutoff);
}

void fragment() {
	// 0.5 * rgb_scale 2.0 = 1.0: the lightmap contributes nothing while the layer is off.
	vec3 light = ovu_layer_off_interior_lightmap ? vec3(1.0 / rgb_scale) : texture(lightmap_texture, UV2).rgb;
	vec3 base = texture(material_texture, UV).rgb;
	ALBEDO = gamma_to_output(clamp(rgb_scale * light * base, vec3(0.0), vec3(1.0)));
}
