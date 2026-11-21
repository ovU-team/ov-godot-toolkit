// The terrain detail pass of the 2015 client, as pure functions (no uniforms, no varyings) so tests can call them directly.
//
// TerrainRender::renderBlock 0x60f260 (0x6106d3-0x6108f1) draws, when $pref::Terrain::enableDetails (0x7f2e08, default 1) is set and the
// block's detail texture loaded, a second pass over the near ground after the base ground:
//     final = 2 * ground * lerp(0.5, detail, a)
// (texenv COMBINE / INTERPOLATE with the constant 0.5 at 0x753838, then glBlendFunc(GL_DST_COLOR, GL_SRC_COLOR): src * dst + dst * src).
// A mid-grey detail texel is neutral and a = 0 leaves the ground as it is. Everything is on gamma-space values in 0..1.
//
// a is computed per vertex and interpolated across the triangle (constants 0x754740, 0x753710):
//     a = trunc((1 - H(d, z)) * clamp((D - d) / D, 0, 1) * 255 + 0.5) / 255
// d is the 3D distance from the camera to the vertex, H the scene haze (0x5d5c90) evaluated with z the vertex's absolute height (the
// original's quirk, kept), D the distance at which one terrain square covers 64 pixels (0x60f780-0x60f7e7, 0x77dc80):
//     k = viewportWidth * near / (right - left)            (projection scale; the projection matrix's x scale times width / 2)
//     D = 0.015625 * squareSize * k - (squareSize >> 1)

/** @brief Projection scale k of the original: viewport width in pixels times the projection matrix's x scale (2 near / (right - left)), halved. */
float ov_detail_projection_scale(float viewport_width, float projection_x_scale) {
	return viewport_width * projection_x_scale * 0.5;
}

/** @brief Distance D (world units) at which a terrain square of square_size covers 64 pixels; square_size >> 1 is an integer shift, so floor. */
float ov_detail_range(float square_size, float k) {
	return 0.015625 * square_size * k - floor(square_size * 0.5);
}

/** @brief The vertex alpha a in 0..1, quantised to a byte like the original. A range <= 0 has no near ground: a = 0 (what the original does there is not traced). */
float ov_detail_alpha(float distance_to_camera, float range, float haze) {
	if (range <= 0.0) {
		return 0.0;
	}
	float fade = clamp((range - distance_to_camera) / range, 0.0, 1.0);
	return floor((1.0 - haze) * fade * 255.0 + 0.5) / 255.0;
}

/** @brief 2 * ground * lerp(0.5, detail, a), clamped: the framebuffer clamp of the blend result. */
vec3 ov_detail_blend(vec3 ground, vec3 detail, float alpha) {
	return clamp(2.0 * ground * mix(vec3(0.5), detail, alpha), vec3(0.0), vec3(1.0));
}
