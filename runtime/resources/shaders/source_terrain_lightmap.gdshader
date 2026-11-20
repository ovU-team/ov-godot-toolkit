shader_type spatial;
// Source terrain surface the client attaches with the world's lightmap page (UNB-057, UNB-207 terrain): the same unlit ground and page as source_terrain.gdshader.
// Terrain is unlit in the original (GL lighting off, 0x646260 before 0x60f260; no specular anywhere in the terrain renderer): see
// source_terrain_unlit.gdshaderinc for the rule and its addresses.
render_mode blend_mix, depth_draw_opaque, cull_back, unshaded;

#include "res://addons/ov_toolkit/resources/shaders/source_terrain_unlit.gdshaderinc"
