// Shared by the shaders that apply a 2015 baked lightmap (UNB-057, UNB-207 terrain, UNB-207 interiors).
//
// The original combines two 8-bit textures in gamma space on the fixed-function pipeline: the lightmap is the lighting
// (there is no sun or ambient term), the other texture is modulated by it with RGB scale 2.0 (sgSetupState 0x645830 for
// interiors, TerrainRender::renderBlock 0x60f260 for terrain; the scale constant is at 0x753778):
//     out = clamp(rgb_scale * lightmap * base, 0, 1)
// Both inputs are the stored bytes divided by 255: a lightmap channel c (5 bits, 0..31) is the byte round(c * 255 / 31), so
// c / 31 is the light factor. A factor of 0.5 leaves the base unchanged after the scale.
//
// Gamma handling: those bytes are display values. When the renderer writes ALBEDO straight to an sRGB target (OUTPUT_IS_SRGB,
// true in the Compatibility renderer, measured by tests/rendering_original) an unshaded surface shows the written value as it is,
// so the result is written unchanged. Otherwise the renderer treats ALBEDO as linear light and encodes it, so the result is
// decoded with the exact sRGB curve first and the encode restores the stored byte. (A lit surface in Compatibility is
// encoded by the renderer, which is why the old lit terrain shader decoded unconditionally.)
// Callers must not sample either texture with source_color (that would decode them before the multiply, which is not what
// the original did) and must render unshaded so no engine light is added on top.

// The light factor that is neutral for rgb_scale: used when a surface has no lightmap, so it keeps its base colour
// instead of going black.
vec3 ov_lightmap_neutral(float rgb_scale) {
	return vec3(1.0 / rgb_scale);
}

// clamp(rgb_scale * lightmap * base) on gamma-space values in 0..1.
vec3 ov_lightmap_modulate(vec3 lightmap, vec3 base, float rgb_scale) {
	return clamp(rgb_scale * lightmap * base, vec3(0.0), vec3(1.0));
}

// Gamma-space colour in 0..1 to the value to write to ALBEDO so it appears unchanged on screen.
vec3 ov_gamma_to_output(vec3 c) {
	if (OUTPUT_IS_SRGB) {
		return c;
	}
	bvec3 cutoff = lessThan(c, vec3(0.04045));
	vec3 higher = pow((c + vec3(0.055)) / vec3(1.055), vec3(2.4));
	return mix(higher, c / vec3(12.92), cutoff);
}
