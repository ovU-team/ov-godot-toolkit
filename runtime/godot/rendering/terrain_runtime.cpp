#include "terrain_runtime.hpp"
#include "terrain_mesh.hpp"
#include "source_terrain_samples.hpp"
#include <native_core/content_names.hpp>
#include <initializer_list>
#include <string_view>
#include <godot_cpp/classes/camera3d.hpp>
#include <godot_cpp/classes/collision_shape3d.hpp>
#include <godot_cpp/classes/concave_polygon_shape3d.hpp>
#include <godot_cpp/classes/file_access.hpp>
#include <godot_cpp/classes/image.hpp>
#include <godot_cpp/classes/json.hpp>
#include <godot_cpp/classes/resource_loader.hpp>
#include <godot_cpp/classes/resource_saver.hpp>
#include <godot_cpp/classes/image_texture.hpp>
#include <godot_cpp/classes/shader_material.hpp>
#include <godot_cpp/classes/texture2d.hpp>
#include <godot_cpp/classes/os.hpp>
#include <godot_cpp/classes/scene_tree.hpp>
#include <godot_cpp/classes/shape3d.hpp>
#include <godot_cpp/classes/time.hpp>
#include <godot_cpp/classes/thread.hpp>
#include <godot_cpp/classes/texture2d.hpp>
#include <godot_cpp/classes/texture2d_array.hpp>
#include <godot_cpp/classes/viewport.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/utility_functions.hpp>
#include <cmath>
#include <limits>
#include <initializer_list>
#include <utility>

namespace godot {
namespace {
constexpr const char *SOURCE_SHADER = "res://addons/ov_toolkit/resources/shaders/source_terrain.gdshader";
constexpr const char *TERRAIN_EXTENSION = "res://addons/terrain_3d/terrain.gdextension";
constexpr const char *TRIANGULATION = "torque_level0_split45_when_x_xor_y_even";
Dictionary make_dict(std::initializer_list<std::pair<String, Variant>> pairs) { Dictionary d; for (const auto &p : pairs) d[p.first] = p.second; return d; }
void error(const String &s) { UtilityFunctions::push_error(s); }
Dictionary as_dict(const Variant &v) { return v.get_type() == Variant::DICTIONARY ? Dictionary(v) : Dictionary(); }
Array as_array(const Variant &v, const Array &fallback = Array()) { return v.get_type() == Variant::ARRAY ? Array(v) : fallback; }
String get_string(const Dictionary &d, const StringName &k) { return String(d.get(k, "")); }
Object *as_object(const Variant &v) { return v.get_type() == Variant::OBJECT ? v.operator Object *() : nullptr; }
}
Ref<OVSourceTerrainSamples> OVTerrainRuntime::get_source_samples() const { return source_samples; }
void OVTerrainRuntime::_bind_methods() {
    ClassDB::bind_method(D_METHOD("get_source_samples"), &OVTerrainRuntime::get_source_samples);
    ADD_PROPERTY(PropertyInfo(Variant::OBJECT, "_source_samples", PROPERTY_HINT_NONE, "", PROPERTY_USAGE_NONE), "", "get_source_samples");
    ClassDB::bind_method(D_METHOD("terrain3d_available"), &OVTerrainRuntime::terrain3d_available);
    ClassDB::bind_method(D_METHOD("get_surface_height", "world_position"), &OVTerrainRuntime::get_surface_height);
    ClassDB::bind_method(D_METHOD("load_now"), &OVTerrainRuntime::load_now);
    ClassDB::bind_method(D_METHOD("get_load_report"), &OVTerrainRuntime::get_load_report);
    ClassDB::bind_method(D_METHOD("get_terrain"), &OVTerrainRuntime::get_terrain);
    ClassDB::bind_method(D_METHOD("get_collision_adapter"), &OVTerrainRuntime::get_collision_adapter);
    ClassDB::bind_method(D_METHOD("get_source_surface"), &OVTerrainRuntime::get_source_surface);
    ClassDB::bind_method(D_METHOD("get_world_id"), &OVTerrainRuntime::get_world_id);
    ClassDB::bind_method(D_METHOD("set_world_id", "value"), &OVTerrainRuntime::set_world_id);
    ClassDB::bind_method(D_METHOD("get_terrain_resource_path"), &OVTerrainRuntime::get_terrain_resource_path);
    ClassDB::bind_method(D_METHOD("set_terrain_resource_path", "value"), &OVTerrainRuntime::set_terrain_resource_path);
    ClassDB::bind_method(D_METHOD("get_world_root_path"), &OVTerrainRuntime::get_world_root_path);
    ClassDB::bind_method(D_METHOD("set_world_root_path", "value"), &OVTerrainRuntime::set_world_root_path);
    ClassDB::bind_method(D_METHOD("get_render_surface"), &OVTerrainRuntime::get_render_surface);
    ClassDB::bind_method(D_METHOD("set_render_surface", "value"), &OVTerrainRuntime::set_render_surface);
    ClassDB::bind_method(D_METHOD("get_terrain3d_class_name"), &OVTerrainRuntime::get_terrain3d_class_name);
    ClassDB::bind_method(D_METHOD("set_terrain3d_class_name", "value"), &OVTerrainRuntime::set_terrain3d_class_name);
    ADD_PROPERTY(PropertyInfo(Variant::STRING, "world_id"), "set_world_id", "get_world_id");
    ADD_PROPERTY(PropertyInfo(Variant::STRING, "terrain_resource_path", PROPERTY_HINT_FILE, "*.json"), "set_terrain_resource_path", "get_terrain_resource_path");
    ADD_PROPERTY(PropertyInfo(Variant::STRING, "world_root_path", PROPERTY_HINT_DIR), "set_world_root_path", "get_world_root_path");
    ADD_PROPERTY(PropertyInfo(Variant::STRING, "render_surface", PROPERTY_HINT_ENUM, "source_mesh,terrain3d"), "set_render_surface", "get_render_surface");
    ADD_PROPERTY(PropertyInfo(Variant::STRING, "terrain3d_class_name"), "set_terrain3d_class_name", "get_terrain3d_class_name");
    ADD_PROPERTY(PropertyInfo(Variant::DICTIONARY, "load_report"), "", "get_load_report");
    ADD_PROPERTY(PropertyInfo(Variant::OBJECT, "terrain", PROPERTY_HINT_NODE_TYPE, "Node3D"), "", "get_terrain");
    ADD_PROPERTY(PropertyInfo(Variant::OBJECT, "collision_adapter", PROPERTY_HINT_NODE_TYPE, "StaticBody3D"), "", "get_collision_adapter");
    ADD_PROPERTY(PropertyInfo(Variant::OBJECT, "source_surface", PROPERTY_HINT_NODE_TYPE, "MeshInstance3D"), "", "get_source_surface");
    ADD_SIGNAL(MethodInfo("terrain_loaded", PropertyInfo(Variant::DICTIONARY, "report")));
}
void OVTerrainRuntime::_ready() { load_terrain(); }

bool OVTerrainRuntime::terrain3d_available() {
    if (!ClassDB::class_exists(terrain3d_class_name) && !OS::get_singleton()->has_feature("web") && ResourceLoader::get_singleton()->exists(TERRAIN_EXTENSION)) ResourceLoader::get_singleton()->load(TERRAIN_EXTENSION);
    return ClassDB::class_exists(terrain3d_class_name) && ClassDB::class_exists("Terrain3DAssets");
}
PackedByteArray OVTerrainRuntime::read_bytes(const String &path) {
    Ref<FileAccess> f = FileAccess::open(path, FileAccess::READ);
    return f.is_valid() ? f->get_buffer(f->get_length()) : PackedByteArray();
}
Node3D *OVTerrainRuntime::find_camera() const {
    // A camera in the current group wins; scenes made before the rename still have the retired group
    // (native_core/content_names.hpp).
    constexpr std::string_view current = "terrain_camera";
    for (const std::string_view group : {current, native_core::content_names::group_counterpart(current)}) {
        if (group.empty()) continue;
        const TypedArray<Node> nodes = get_tree()->get_nodes_in_group(String::utf8(group.data(), static_cast<int64_t>(group.size())));
        for (int64_t i=0;i<nodes.size();++i) if (Camera3D *cam = Object::cast_to<Camera3D>(nodes[i])) return cam;
    }
    Viewport *vp = get_viewport(); return vp ? vp->get_camera_3d() : nullptr;
}
Array OVTerrainRuntime::region_ranges(Object *data) {
    Array out; if (!data) return out;
    const Array locations = data->call("get_region_locations");
    for (int64_t i=0;i<locations.size();++i) {
        const Vector2i loc = locations[i]; Object *region = as_object(data->call("get_region",loc)); if (!region) continue;
        const Vector2 range = region->call("get_height_range");
        out.append(make_dict({{"location",Array::make(loc.x,loc.y)},{"range",Array::make(range.x,range.y)}}));
    }
    return out;
}
Ref<ShaderMaterial> OVTerrainRuntime::build_source_material(const Dictionary &metadata, const TypedArray<Texture2D> &textures, double uv_scale, String &status) {
    Ref<ShaderMaterial> material; material.instantiate();
    Ref<Resource> shader_res = ResourceLoader::get_singleton()->load(SOURCE_SHADER,"Shader");
    if (shader_res.is_valid()) material->set("shader",shader_res);
    // All layer textures share one Texture2DArray (up to 13 layers) so the material stays inside the 16-sampler limit of the Web and mobile targets.
    TypedArray<Image> images; int64_t layer_w = 0, layer_h = 0;
    for (int64_t i=0;i<textures.size();++i) {
        Ref<Texture2D> texture = textures[i]; Ref<Image> image = texture->get_image(); if (image.is_null()) { status="missing"; return material; }
        image = image->duplicate(); if (image->is_compressed()) image->decompress();
        image->convert(Image::FORMAT_RGBA8);
        if (i==0) { layer_w = image->get_width(); layer_h = image->get_height(); }
        else if (image->get_width()!=layer_w || image->get_height()!=layer_h) image->resize(layer_w, layer_h);
        image->generate_mipmaps(); images.push_back(image);
    }
    Ref<Texture2DArray> array; array.instantiate();
    if (array->create_from_images(images) != OK) { UtilityFunctions::push_warning("Terrain layer array could not be built; source surface left unlit by layers"); status="missing"; return material; }
    material->set_shader_parameter("layers",array);
    material->set_shader_parameter("layer_count",int(textures.size()));
    // TerrainBlock.detailTexture (every corpus mission names ground_hi.jpg): the source terrain shader draws the original's detail pass with it
    // (renderBlock 0x60f260). The converter saves it lossless with mipmaps; no texture, or one that does not load, leaves the ground as it is.
    const Dictionary detail=as_dict(metadata.get("detail_texture",Dictionary()));
    if(bool(detail.get("exists",false))){Ref<Texture2D> detail_texture=ResourceLoader::get_singleton()->load(terrain_resource_path.get_base_dir().path_join(get_string(detail,"resource_path")));
        if(detail_texture.is_valid()){material->set_shader_parameter("detail_texture",detail_texture);material->set_shader_parameter("detail_present",true);}
        else UtilityFunctions::push_warning("Terrain detail texture could not be loaded; the detail pass is skipped");}
    const Dictionary adapt = as_dict(metadata.get("origin_adaptation",Dictionary()));
    const Array grid_origin = as_array(adapt.get("source_grid_origin",Array::make(-1024.0,-1024.0)));
    material->set_shader_parameter("grid_origin",Vector2(grid_origin[0],grid_origin[1]));
    material->set_shader_parameter("grid_spacing",double(adapt.get("source_square_size",8.0)));
    const Dictionary alpha = as_dict(metadata.get("alpha_planes",Dictionary()));
    const PackedByteArray bytes = read_bytes(world_root_path.path_join(get_string(alpha,"path")));
    if (bytes.size()!=source_width*source_depth*textures.size()) { UtilityFunctions::push_warning("terrain layer maps unavailable; source surface uses layer 0 only"); status="missing"; return material; }
    // Blender::blend_c parity: per-square layer ids (at most four) and corner weights; the shader interpolates and combines them.
    const TypedArray<ImageTexture> packed = OVTerrainMesh::blend_textures(bytes,source_width,source_depth);
    if (packed.size()!=5) { status="missing"; return material; }
    material->set_shader_parameter("square_layers",packed[0]);
    material->set_shader_parameter("corner_00",packed[1]);
    material->set_shader_parameter("corner_10",packed[2]);
    material->set_shader_parameter("corner_01",packed[3]);
    material->set_shader_parameter("corner_11",packed[4]);
    status="loaded";
    return material;
}
bool OVTerrainRuntime::load_terrain3d(const Dictionary &metadata,const Ref<Image>&height,const Ref<Image>&control,const TypedArray<Texture2D>&textures,double uv_scale,int64_t region_size,bool show_native,Dictionary &report) {
    Ref<Resource> assets=ClassDB::instantiate("Terrain3DAssets"), material=ClassDB::instantiate("Terrain3DMaterial"); Object *instance=ClassDB::instantiate(terrain3d_class_name);
    if (assets.is_null()||!instance||material.is_null()) { report["diagnostics"]=Array::make(make_dict({{"level","warning"},{"code","terrain3d_instantiation_failed"},{"message","Terrain3D classes registered but resources could not be instantiated."}})); return false; }
    Array rows=as_array(metadata.get("materials",Array()));
    for(int64_t i=0;i<rows.size();++i){ Dictionary row=as_dict(rows[i]); Ref<Resource> asset=ClassDB::instantiate("Terrain3DTextureAsset"); if(asset.is_null()) continue;
        int64_t index=row.get("index",-1); asset->set("id",index); asset->set("name",row.get("name","Terrain layer")); asset->call("set_albedo_texture",textures[i]); asset->call("set_uv_scale",uv_scale); assets->call("set_texture",index,asset); }
    material->call("enable_shader_override",true); Ref<Resource> shader=ResourceLoader::get_singleton()->load("res://addons/terrain_3d/extras/shaders/lightweight.gdshader"); material->call("set_shader_override",shader);
    instance->set("name","Terrain3D"); instance->set("material",material); instance->call("set_free_editor_textures",false); instance->call("set_collision_mode",0);
    terrain=Object::cast_to<Node3D>(instance); if(!terrain) return false; add_child(terrain);
    const Dictionary adapt=as_dict(metadata.get("origin_adaptation",Dictionary())); instance->set("region_size",region_size); instance->set("vertex_spacing",adapt.get("source_square_size",8.0)); instance->set("assets",assets); instance->set("show_checkered",false); instance->set("show_control_texture",false);
    Node3D *camera=find_camera(); if(camera) instance->call("set_camera",camera);
    Array maps; maps.resize(3); maps[0]=height; maps[1]=control; Array pos=as_array(adapt.get("target_grid_origin",Array::make(-2048.0,0.0,-2048.0))); Vector3 import(pos[0],pos[1],pos[2]);
    Object *data=as_object(instance->get("data")); if(!data) return false; data->call("import_images",maps,import,0.0,1.0); data->call("calc_height_range",true); instance->set("visible",show_native);
    Array locations; Array source_locs=data->call("get_region_locations"); for(int64_t i=0;i<source_locs.size();++i){Vector2i v=source_locs[i];locations.append(Array::make(v.x,v.y));}
    Vector2 range=data->call("get_height_range"); Array diagnostics=Array::make(make_dict({{"level","warning"},{"code","native_collision_blocked"},{"message","Terrain3D native collision remains disabled; source-derived Torque-split ConcavePolygonShape3D adapter is active."}}));
    if(!show_native)diagnostics.append(make_dict({{"level","info"},{"code","terrain3d_render_hidden"},{"message","Terrain3D clipmap triangulation differs from Torque's per-square split; the source mesh is the visible surface and Terrain3D stays loaded for data queries."}}));
    Array source_range=as_array(metadata.get("source_height_range",Array())); if(source_range.size()==2&&(!Math::is_equal_approx(double(range.x),double(source_range[0]))||!Math::is_equal_approx(double(range.y),double(source_range[1]))) ) diagnostics.append(make_dict({{"level","failed_gate"},{"code","native_height_range_mismatch"},{"message","Pinned Terrain3D global range accumulator retains zero for all-positive source heights. Native global range and native collision remain blocked; region range and source adapter are checked separately."},{"source_range",source_range},{"native_range",Array::make(range.x,range.y)}}));
    report["terrain3d_version"]=terrain->call("get_version"); report["recorded_material_assets"]=assets->call("get_texture_count"); report["region_count"]=data->call("get_region_count"); report["height_map_count"]=Array(data->call("get_height_maps")).size(); report["control_map_count"]=Array(data->call("get_control_maps")).size(); report["import_origin"]=Array::make(import.x,import.y,import.z); report["region_size"]=instance->get("region_size"); report["region_locations"]=locations; report["camera_bound_before_import"]=camera!=nullptr; report["collision_mode"]=instance->call("get_collision_mode"); report["free_editor_textures"]=instance->call("get_free_editor_textures"); report["terrain3d_visible"]=terrain->is_visible(); report["region_ranges"]=region_ranges(data); report["height_range"]=Array::make(range.x,range.y); report["diagnostics"]=diagnostics; return true;
}
void OVTerrainRuntime::load_terrain() {
    if (!Thread::is_main_thread()) { error("terrain_resource_thread_invalid"); return; }
    if(terrain_resource_path.is_empty()||world_root_path.is_empty()){error("terrain scene is missing resource paths");return;}
    Ref<FileAccess> file=FileAccess::open(terrain_resource_path,FileAccess::READ); if(file.is_null()){error("Cannot open terrain resource: "+terrain_resource_path);return;}
    Dictionary metadata=as_dict(JSON::parse_string(file->get_as_text())); if(metadata.is_empty()){error("terrain metadata is malformed");return;}
    Dictionary height_meta=as_dict(metadata.get("height",Dictionary())),control_meta=as_dict(metadata.get("control_map",Dictionary())),adapt=as_dict(metadata.get("origin_adaptation",Dictionary()));
    int64_t w=control_meta.get("width",0),h=control_meta.get("height",0),region=adapt.get("region_size",0); if(w!=512||h!=512||region!=256){error("terrain runtime requires 512x512 source-adapted import data");return;}
    PackedByteArray hb=read_bytes(world_root_path.path_join(get_string(height_meta,"path"))),cb=read_bytes(world_root_path.path_join(get_string(control_meta,"path"))); if(hb.size()!=w*h*4||cb.size()!=w*h*4){error("terrain RF maps have unexpected byte lengths");return;}
    Ref<Image> hi=Image::create_from_data(w,h,false,Image::FORMAT_RF,hb),ci=Image::create_from_data(w,h,false,Image::FORMAT_RF,cb);
    Array rows=as_array(metadata.get("materials",Array())); if(rows.size()<1||rows.size()>13){error("terrain expects 1 to 13 recovered material assets");return;}
    double uv=as_dict(metadata.get("source_material_settings",Dictionary())).get("terrain_layer_uv_scale",0.03125); TypedArray<Texture2D> textures;
    for(int64_t i=0;i<rows.size();++i){Dictionary row=as_dict(rows[i]),tm=as_dict(row.get("texture",Dictionary())); String path=terrain_resource_path.get_base_dir().path_join(get_string(tm,"resource_path")); Ref<Resource> res=ResourceLoader::get_singleton()->load(path); Ref<Texture2D> tex=res; if(tex.is_null()){error("Cannot load recovered terrain Texture2D resource: "+path);return;} textures.push_back(tex);}
    bool has=terrain3d_available(); String surface=render_surface; Array diagnostics;
    if(!has){diagnostics.append(make_dict({{"level","warning"},{"code","terrain3d_unavailable"},{"message","Terrain3D GDExtension did not register ("+terrain3d_class_name+"); source mesh and Torque-split collider are active without native data queries."}})); if(render_surface=="terrain3d"){surface="source_mesh";diagnostics.append(make_dict({{"level","warning"},{"code","terrain3d_render_fallback"},{"message","render_surface terrain3d requested but Terrain3D is unavailable; showing the source mesh."}}));}}
    int64_t start=Time::get_singleton()->get_ticks_usec(); Array dims=as_array(metadata.get("source_dimensions",Array::make(256,256))); source_width=dims[0];source_depth=dims[1];source_spacing=adapt.get("source_square_size",8.0);Array go=as_array(adapt.get("source_grid_origin",Array::make(-1024.0,-1024.0)));Vector2 origin(go[0],go[1]);
    PackedFloat32Array source=OVTerrainMesh::source_heights(hi,source_width,source_depth); if(source.size()!=source_width*source_depth){error("terrain source height image does not cover converted terrain footprint");return;}
    // The original joins square 255 to sample 0 (index & 0xff): carry one wrapped edge row and column so all 256x256 squares exist.
    const int64_t grid_w=source_width+1,grid_d=source_depth+1; PackedFloat32Array heights; heights.resize(grid_w*grid_d);
    for(int64_t y=0;y<grid_d;++y)for(int64_t x=0;x<grid_w;++x)heights.set(y*grid_w+x,source[(y%source_depth)*source_width+(x%source_width)]);
    // Empty squares: low 16 bits of each entry are start x+(y<<8), high 16 bits the run length, walked linearly (unpackEmptySquares).
    PackedByteArray square_flags; square_flags.resize(source_width*source_depth); square_flags.fill(0);
    for(int64_t y=0;y<source_depth;++y)for(int64_t x=0;x<source_width;++x)if(((x^y)&1)==0)square_flags.set(y*source_width+x,uint8_t(OVSourceTerrainSamples::SPLIT45));
    int64_t empty_count=0; Array runs=as_array(as_dict(metadata.get("source_empty_squares",Dictionary())).get("decoded_runs",Array()));
    for(int64_t r=0;r<runs.size();++r){Dictionary run=as_dict(runs[r]);int64_t run_start=run.get("start_offset",0),count=run.get("count",0);for(int64_t k=0;k<count;++k){int64_t walk=(run_start+k)&0xFFFF,sx=walk&0xFF,sy=walk>>8;if(sx>=source_width||sy>=source_depth)continue;int64_t at=sy*source_width+sx;if(!(square_flags[at]&OVSourceTerrainSamples::EMPTY))++empty_count;square_flags.set(at,uint8_t(square_flags[at]|OVSourceTerrainSamples::EMPTY));}}
    const bool tiled=int64_t(as_dict(as_dict(metadata.get("source_material_settings",Dictionary())).get("source_values",Dictionary())).get("tile",0))!=0;
    source_samples.instantiate(); if(!source_samples->bind(heights,Vector2i(grid_w,grid_d),origin,source_spacing,square_flags,tiled)){error("terrain source sampler frame is invalid");return;}
    Dictionary built=OVTerrainMesh::build(heights,grid_w,grid_d,origin,source_spacing,square_flags,Vector2i(source_width,source_depth)); if(!built.has("mesh")||!built.has("faces")){error("terrain source mesh preparation failed");return;} double build_msec=double(Time::get_singleton()->get_ticks_usec()-start)/1000.0;
    Ref<ConcavePolygonShape3D> generic; generic.instantiate(); generic->set_backface_collision_enabled(false); generic->set_faces(built["faces"]);
    collision_adapter=memnew(StaticBody3D);collision_adapter->set_name("SourceTerrainCollisionAdapter");collision_adapter->set_meta("source_collision",true);collision_adapter->set_meta("triangulation",TRIANGULATION);CollisionShape3D *cs=memnew(CollisionShape3D);cs->set_name("SourceTorqueSplitShape");cs->set_shape(generic);collision_adapter->add_child(cs);
    if(tiled){const double period=double(source_width)*source_spacing;for(int dx=-1;dx<=1;++dx)for(int dy=-1;dy<=1;++dy){if(dx==0&&dy==0)continue;CollisionShape3D *copy=memnew(CollisionShape3D);copy->set_name("SourceTorqueSplitShapeTile_"+String::num_int64(dx)+"_"+String::num_int64(dy));copy->set_shape(generic);copy->set_position(Vector3(dx*period,0.0,-dy*period));collision_adapter->add_child(copy);}}
    add_child(collision_adapter);
    String alpha="not_loaded",surface_status="disabled";if(surface=="source_mesh"){Ref<ShaderMaterial> mat=build_source_material(metadata,textures,uv,alpha);source_surface=memnew(MeshInstance3D);source_surface->set_name("SourceTerrainSurface");source_surface->set_mesh(built["mesh"]);source_surface->set_material_override(mat);add_child(source_surface);surface_status="torque_split_mesh";
        // tile = 1: TerrainRender::renderBlock (Mac 0.7.3 0x233210) tests the block's tile flag at 0x233a29 and then draws every block copy
        // between the camera minus and plus the visible distance (0x233a60-0x233b21). One ring of copies around the home block is built here.
        if(tiled){const double period=double(source_width)*source_spacing;for(int dx=-1;dx<=1;++dx)for(int dy=-1;dy<=1;++dy){if(dx==0&&dy==0)continue;MeshInstance3D *copy=memnew(MeshInstance3D);copy->set_name("SourceTerrainSurfaceTile_"+String::num_int64(dx)+"_"+String::num_int64(dy));copy->set_mesh(built["mesh"]);copy->set_material_override(mat);copy->set_position(Vector3(dx*period,0.0,-dy*period));add_child(copy);}}}
    Dictionary native;if(has){if(!load_terrain3d(metadata,hi,ci,textures,uv,region,surface=="terrain3d",native))diagnostics.append(make_dict({{"level","warning"},{"code","terrain3d_import_failed"},{"message","Terrain3D could not import source terrain."}}));else diagnostics.append_array(as_array(native.get("diagnostics",Array())));}
    Array expected=as_array(adapt.get("expected_regions",Array::make(Array::make(-1,-1),Array::make(0,-1),Array::make(-1,0),Array::make(0,0))));
    load_report=make_dict({{"status","loaded"},{"world_id",world_id},{"terrain3d",has?"loaded":"unavailable"},{"terrain3d_version",native.get("terrain3d_version","")},{"recorded_material_assets",native.get("recorded_material_assets",0)},{"terrain_layer_uv_scale",uv},{"region_count",native.get("region_count",0)},{"height_map_count",native.get("height_map_count",0)},{"control_map_count",native.get("control_map_count",0)},{"control_dimensions",Array::make(ci->get_width(),ci->get_height())},{"import_origin",native.get("import_origin",Array())},{"vertex_spacing",source_spacing},{"region_size",native.get("region_size",region)},{"expected_region_coordinates",expected},{"region_locations",native.get("region_locations",Array())},{"camera_bound_before_import",native.get("camera_bound_before_import",false)},{"collision_mode",native.get("collision_mode",-1)},{"free_editor_textures",native.get("free_editor_textures",false)},{"collision_adapter",make_dict({{"status","source_heightmap"},{"shape","ConcavePolygonShape3D"},{"triangulation",TRIANGULATION},{"triangle_count",built["triangle_count"]},{"node_path",String(collision_adapter->get_path())},{"map_width",source_width},{"map_depth",source_depth},{"empty_squares",empty_count},{"vertex_spacing",source_spacing}})},{"render_surface",surface},{"requested_render_surface",render_surface},{"terrain3d_visible",native.get("terrain3d_visible",false)},{"source_surface",make_dict({{"status",surface_status},{"node_path",source_surface?String(source_surface->get_path()):String()},{"triangulation",TRIANGULATION},{"triangle_count",built["triangle_count"]},{"vertex_count",built["vertex_count"]},{"alpha_planes",alpha},{"layer_count",rows.size()},{"empty_squares",empty_count},{"material","source_blend_c_four_layers_wrapping_sum"},{"build_msec",build_msec}})},{"region_ranges",native.get("region_ranges",Array())},{"height_range",native.get("height_range",metadata.get("source_height_range",Array()))},{"diagnostics",diagnostics}});
    emit_signal("terrain_loaded",load_report);
}
double OVTerrainRuntime::get_surface_height(const Vector3 &p) const { return source_samples.is_valid()?source_samples->height_at(p.x,p.z):std::numeric_limits<double>::quiet_NaN(); }
} // namespace godot
