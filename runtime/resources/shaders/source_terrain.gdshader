shader_type spatial;
// SLI-007 source terrain surface: Torque-split triangles from
// torque_split_terrain.gd, textured from the eight recovered TER alpha planes
// and layer textures. Blend normalisation is a manual approximation, not
// Torque Blender parity.
render_mode blend_mix, depth_draw_opaque, cull_back, diffuse_burley, specular_schlick_ggx;

uniform sampler2D alpha_0123 : filter_linear, repeat_disable;
uniform sampler2D alpha_4567 : filter_linear, repeat_disable;
uniform sampler2D layer_0 : source_color, filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D layer_1 : source_color, filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D layer_2 : source_color, filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D layer_3 : source_color, filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D layer_4 : source_color, filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D layer_5 : source_color, filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D layer_6 : source_color, filter_linear_mipmap_anisotropic, repeat_enable;
uniform sampler2D layer_7 : source_color, filter_linear_mipmap_anisotropic, repeat_enable;
// Sampling (UNB-049, UNB-058): the original samples terrain textures trilinearly (OpenGL::textureTrilinear in every
// preset above 1) and adds anisotropy from preset 3 (OpenGL::textureAnisotropy). The anisotropic hint follows the
// viewport's anisotropic_filtering_level, which the client maps from that preset; at level 0 it is plain trilinear.
// Blender::addSourceTexture (0x08363fc0): one repeat per 8 squares = 64 m.
uniform float layer_tile_meters = 64.0;

varying vec3 world_position;

void vertex() {
	world_position = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
}

void fragment() {
	// Torque texture space uses source +y, which is Godot -Z.
	vec2 layer_uv = vec2(world_position.x, -world_position.z) / layer_tile_meters;
	vec4 a = texture(alpha_0123, UV);
	vec4 b = texture(alpha_4567, UV);
	vec3 color = a.r * texture(layer_0, layer_uv).rgb
		+ a.g * texture(layer_1, layer_uv).rgb
		+ a.b * texture(layer_2, layer_uv).rgb
		+ a.a * texture(layer_3, layer_uv).rgb
		+ b.r * texture(layer_4, layer_uv).rgb
		+ b.g * texture(layer_5, layer_uv).rgb
		+ b.b * texture(layer_6, layer_uv).rgb
		+ b.a * texture(layer_7, layer_uv).rgb;
	float weight = dot(a, vec4(1.0)) + dot(b, vec4(1.0));
	// zero_alpha_fallback_layer = 0 in the converted metadata.
	ALBEDO = weight > 0.5 / 255.0 ? color / weight : texture(layer_0, layer_uv).rgb;
	ROUGHNESS = 1.0;
	SPECULAR = 0.2;
}
