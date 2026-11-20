// Terrain sun relight with the static casters' object shadows against an original .lm terrain page.
//
// Protects: that the object-shadow pass of SceneLighting::TerrainProxy::light (Windows 0x65b550: square marking 0x65ac20,
//           addStatic 0x653160, shadow volume tree 0x5da7e0 / 0x5da150, lit fraction in lightVector 0x657c80) moves the
//           relight towards the cache; prints the exact fraction of values and lexels before and after.
// Truth:    the page bytes of the ovNow cache (tools/lighting/dump_terrain_reference.py), the mission's sun, the .ter heights,
//           and the casters with their collision meshes (tools/lighting/export_shadow_scene.py).
//
// Usage: terrain_object_shadow_compare TER SCENE.txt REF.bgr|none AZ EL COLOR(3) AMBIENT(3) SQUARE [MASK.bin]
// Interiors: the scene's IFILE / ICASTER lines feed 0x657380 (terrain_interior_shadow) before the statics, as 0x65b550 orders them.
//   An interior marks squares with 0x65a9f0 over the lists its InteriorProxy holds; nothing read fills them, so they are empty and
//   every square is marked (see mark_interior_proxy_squares). OV_INTERIOR=off leaves interiors out.
// Replicators: a REPL line of the scene (tools/lighting/export_shadow_scene.py) is one fxShapeReplicator; fxShapeReplicator::CreateShapes (0x4d1c60, create_replicated_shapes)
//   places its shapes with the terrain, water blocks (fluid::IsFluidAtXY), interiors (their first detail level's tree), and statics (mission TSStatics and shapes placed before, disabled when OV_REPL_STATICS=off) as the surfaces a segment can hit, and each becomes a caster like a mission's TSStatic. OV_REPL = off (none),
//   interactive (only replicators with Interactions = 1), client (only those with 0) or all (default).
// Terrain tiling: the scene's TILE line is the mission's terrain `tile` field (default 1); the sloped shadow ray wraps outside the block when it is 1 and is refused outside the block when it is 0 (0x601e50).
// Environment: OV_LEVEL (default 1), OV_EMPTY (empty-square mask), OV_SPLITS = $pref::sceneLighting::terrainAllowLexelSplits (0 or 1),
//   OV_DUMP = file for our page. MASK.bin: 512*512 bytes, 1 = lexel within reach of an interior (report only).
//   OV_LIGHT_MASK = file from tools/lighting/dump_light_mask.py (bit 0 = within the radius of a static point light), report only.
#include "los_pose.hpp"
#include "replicator_order.hpp"
#include "replicator_seed.hpp"
#include "native_core/interior_ray.hpp"
#include "native_core/shadow_volume_bsp.hpp"
#include "native_core/shape_replicator.hpp"
#include "native_core/terrain_interior_shadow.hpp"
#include "native_core/terrain_los_hull.hpp"
#include "native_core/terrain_point_lights.hpp"
#include "native_core/terrain_relight.hpp"
#include "native_core/terrain_shadow_squares.hpp"

#include <algorithm>
#include <array>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <map>
#include <sstream>
#include <string>
#include <vector>

using namespace native_core;

static std::vector<std::uint8_t> slurp(const char *path) {
    std::ifstream f(path, std::ios::binary);
    return {std::istreambuf_iterator<char>(f), {}};
}

struct Caster {
    int shape;
    float v[21];
};

struct Totals {
    long values = 0, lexels = 0;
};

static Totals compare(const std::vector<std::uint8_t> &page, const std::vector<std::uint8_t> &ref) {
    Totals t;
    for (int i = 0; i < 512 * 512; ++i) {
        const int equal = (page[i * 3] == ref[i * 3]) + (page[i * 3 + 1] == ref[i * 3 + 1]) + (page[i * 3 + 2] == ref[i * 3 + 2]);
        t.values += equal;
        t.lexels += equal == 3;
    }
    return t;
}

int main(int argc, char **argv) {
    if (argc < 13) { std::fprintf(stderr, "usage: see source\n"); return 2; }
    const auto ter = slurp(argv[1]);
    // REF "none": generate only, no reference page (every comparison figure is then against zeros and meaningless).
    const auto ref = std::string(argv[3]) == "none" ? std::vector<std::uint8_t>(512 * 512 * 3, 0) : slurp(argv[3]);
    if (ter.size() < 1 + 131072 || ref.size() != 512 * 512 * 3) { std::fprintf(stderr, "bad input sizes\n"); return 2; }
    std::vector<std::uint16_t> heights(65536);
    for (int i = 0; i < 65536; ++i) heights[i] = static_cast<std::uint16_t>(ter[1 + i * 2] | (ter[2 + i * 2] << 8));
    TerrainRelightInput in;
    in.heights = heights.data();
    in.sun.azimuth_degrees = std::atof(argv[4]);
    in.sun.elevation_degrees = std::atof(argv[5]);
    for (int c = 0; c < 3; ++c) { in.sun.color[c] = static_cast<float>(std::atof(argv[6 + c])); in.sun.ambient[c] = static_cast<float>(std::atof(argv[9 + c])); }
    in.square_size = std::atof(argv[12]);
    if (const char *level = std::getenv("OV_LEVEL")) in.generate_level = static_cast<unsigned>(std::atoi(level));
    std::vector<std::uint8_t> empty;
    if (const char *path = std::getenv("OV_EMPTY")) { empty = slurp(path); if (empty.size() == 65536) in.empty_squares = empty.data(); }
    std::vector<std::uint8_t> mask(512 * 512, 0), light_mask(512 * 512, 0);
    if (argc > 13) mask = slurp(argv[13]);
    if (const char *path = std::getenv("OV_LIGHT_MASK")) { light_mask = slurp(path); if (light_mask.size() != 512 * 512) light_mask.assign(512 * 512, 0); }
    const bool splits = std::getenv("OV_SPLITS") && std::atoi(std::getenv("OV_SPLITS")) != 0;

    // Scene: shapes (object-space collision triangles) and casters.
    std::map<int, std::vector<float>> shapes;
    std::vector<Caster> casters, interior_casters;
    struct SceneLight { float v[17] = {}; };
    std::vector<WaterBlockSurface> water_blocks;
    std::vector<std::array<float, 2>> water_shore;  // ShoreDepth, tile of each WATER line
    std::vector<WaterFootprint> water_footprints;
    bool terrain_tile = true;  // the TILE line; TerrainBlock's constructor stores 1 (0x60685a)
    struct Replicator { int shape; std::int32_t seed{}; std::vector<float> v; };  // 33 settings numbers (seed kept exact), 12 rows, 6 bounds (see replicator_line in export_shadow_scene.py)
    std::vector<Replicator> replicators;
    std::map<int, std::vector<LosHull>> los_shapes;
    std::map<int, std::map<int, LosAnimation>> los_anims;  // shape id -> mesh index -> its "root" sequence (LANIM lines)
    std::string world;                                     // the WORLD line: seeds the phases of animated meshes
    std::vector<SceneLight> scene_lights;
    std::map<int, std::vector<InteriorShadowSurface>> interior_files;
    std::map<int, InteriorBsp> interior_bsps;
    {
        std::ifstream f(argv[2]);
        std::string line;
        while (std::getline(f, line)) {
            std::istringstream is(line);
            std::string word;
            is >> word;
            if (word == "SHAPE") {
                int id, count;
                is >> id >> count;
                auto &tri = shapes[id];
                tri.reserve(static_cast<std::size_t>(count) * 9);
                for (int i = 0; i < count && std::getline(f, line); ++i) {
                    std::istringstream ts(line);
                    float v;
                    while (ts >> v) tri.push_back(v);
                }
            } else if (word == "IFILE") {
                int id, count;
                is >> id >> count;
                auto &surfaces = interior_files[id];
                for (int i = 0; i < count && std::getline(f, line); ++i) {
                    std::istringstream ss(line);
                    std::size_t n;
                    ss >> n;
                    InteriorShadowSurface s;
                    s.winding.resize(n);
                    for (ShadowPoint &p : s.winding) ss >> p.x >> p.y >> p.z;
                    ss >> s.fan_mask >> s.outward.normal[0] >> s.outward.normal[1] >> s.outward.normal[2] >> s.outward.distance;
                    surfaces.push_back(std::move(s));
                }
            } else if (word == "LSHAPE") {
                int id, meshes;
                is >> id >> meshes;
                auto &list = los_shapes[id];
                for (int m = 0; m < meshes && std::getline(f, line); ++m) {
                    std::istringstream ms(line);
                    std::string tag;
                    int count;
                    ms >> tag >> count;
                    std::vector<float> tri;
                    for (int i = 0; i < count && std::getline(f, line); ++i) {
                        std::istringstream ts(line);
                        float v;
                        while (ts >> v) tri.push_back(v);
                    }
                    list.push_back(build_los_hull(tri));
                }
            } else if (word == "WORLD") {
                is >> world;
            } else if (word == "LANIM") {
                int id = 0, mesh = 0;
                LosAnimation a = read_los_animation(is, f, id, mesh);
                los_anims[id][mesh] = std::move(a);
            } else if (word == "LIGHT") {
                SceneLight l;
                for (float &v : l.v) { if (!(is >> v)) break; }
                scene_lights.push_back(l);
            } else if (word == "ICASTER") {
                Caster c;
                is >> c.shape;
                for (float &v : c.v) is >> v;
                interior_casters.push_back(c);
            } else if (word == "IBSPFILE") {
                int id;
                is >> id;
                InteriorBsp &bsp = interior_bsps[id];
                std::string header;
                if (std::getline(f, header)) {
                    std::istringstream hs(header);
                    std::string tag;
                    std::size_t nodes = 0, planes = 0;
                    hs >> tag >> bsp.version >> nodes >> planes;
                    for (std::size_t i = 0; i < nodes && std::getline(f, line); ++i) {
                        std::istringstream ns(line);
                        std::uint32_t w, fr, bk;
                        ns >> w >> fr >> bk;
                        bsp.plane_word.push_back(w); bsp.front.push_back(fr); bsp.back.push_back(bk);
                    }
                    for (std::size_t i = 0; i < planes && std::getline(f, line); ++i) {
                        std::istringstream ps(line);
                        float v;
                        for (int k = 0; k < 4 && (ps >> v); ++k) bsp.planes.push_back(v);
                    }
                }
            } else if (word == "TILE") {
                int t = 1;
                is >> t;
                terrain_tile = t != 0;
            } else if (word == "WATER") {
                WaterBlockSurface w;
                float shore = 0.0f, tile = 0.0f;
                is >> w.position[0] >> w.position[1] >> w.position[2] >> w.scale[0] >> w.scale[1] >> w.scale[2] >> shore >> tile;
                water_blocks.push_back(w);
                water_shore.push_back({shore, tile});
            } else if (word == "REPL") {
                Replicator r;
                is >> r.shape;
                std::string tok;
                bool first = true;
                while (is >> tok) {
                    if (first) {
                        r.seed = parse_replicator_seed(tok);
                        first = false;
                    }
                    r.v.push_back(std::stof(tok));
                }
                if (r.v.size() == 33 + 12 + 6) replicators.push_back(std::move(r));
            } else if (word == "CASTER") {
                Caster c;
                is >> c.shape;
                for (float &v : c.v) is >> v;
                casters.push_back(c);
            }
        }
    }

    // Replicated shapes: vertical segments hit terrain (0x4), water blocks (0x10), interiors (0x8), and statics + earlier replicated shapes (0x1) per CreateShapes (0x4d1c60). CreateShapes passes mask 0x1d (0xd on retry) to 0x5ed340; the meaning of its bits as terrain, water, interior and static is not confirmed.
    long replicated = 0, replicator_failed = 0;
    {
        const char *mode = std::getenv("OV_REPL");
        const std::string repl_mode = mode ? mode : "all";
        TerrainSurface terrain;
        terrain.heights = heights.data();
        terrain.empty_squares = in.empty_squares;
        terrain.square_size = static_cast<float>(in.square_size);
        terrain.origin_x = terrain.origin_y = -128.0f * static_cast<float>(static_cast<int>(in.square_size));
        terrain.tile = terrain_tile;
        // Statics: Container::castRay (0x5ed340, type mask 0x1d reaches every TSStatic through the static bit) takes the segment into each object's space (inverse
        // transform, divided by the scale) and asks TSStatic::castRay (0x4c0d90), the nearest line-of-sight hull entry (TSMesh::castRay 0x6202b0); the nearest object wins.
        struct Aabb { float lo[3], hi[3]; };
        const auto box_of = [](const Caster &c) {
            Aabb b;
            for (int k = 0; k < 3; ++k) { b.lo[k] = 1e30f; b.hi[k] = -1e30f; }
            for (int corner = 0; corner < 8; ++corner) {
                float o[3];
                for (int k = 0; k < 3; ++k) o[k] = ((corner >> k) & 1 ? c.v[18 + k] : c.v[15 + k]) * c.v[12 + k];
                for (int r = 0; r < 3; ++r) {
                    const float w = c.v[r * 4] * o[0] + c.v[r * 4 + 1] * o[1] + c.v[r * 4 + 2] * o[2] + c.v[r * 4 + 3];
                    b.lo[r] = std::min(b.lo[r], w);
                    b.hi[r] = std::max(b.hi[r], w);
                }
            }
            return b;
        };
        std::vector<Aabb> ray_boxes, interior_boxes;
        for (const Caster &c : casters) ray_boxes.push_back(box_of(c));
        for (const Caster &c : interior_casters) interior_boxes.push_back(box_of(c));
        // Phase of each caster's "root" sequence (los_phase): mission statics by their index in the scene, replicated shapes when created.
        // OV_LOS_POSE=off poses every line-of-sight mesh at its rest pose (the behaviour before the animated pose, a diagnostic).
        std::vector<double> phases;
        for (std::size_t ci = 0; ci < casters.size(); ++ci) phases.push_back(los_phase(world, 0, static_cast<int>(ci), 0));
        const bool pose_los = !(std::getenv("OV_LOS_POSE") && std::string(std::getenv("OV_LOS_POSE")) == "off");
        const auto cast_statics = [&](const float start[3], const float end[3], double &best_t, ReplicatorRayHit &hit) {
            bool found = false;
            for (std::size_t ci = 0; ci < casters.size(); ++ci) {
                const Aabb &b = ray_boxes[ci];
                if (start[0] < b.lo[0] - 0.01f || start[0] > b.hi[0] + 0.01f || start[1] < b.lo[1] - 0.01f || start[1] > b.hi[1] + 0.01f) continue;
                const auto lit = los_shapes.find(casters[ci].shape);
                if (lit == los_shapes.end() || lit->second.empty()) continue;
                const float *v = casters[ci].v;
                const auto local = [&](const float p[3]) {
                    const float q[3] = {p[0] - v[3], p[1] - v[7], p[2] - v[11]};
                    ShadowPoint r;
                    r.x = (v[0] * q[0] + v[4] * q[1] + v[8] * q[2]) / v[12];
                    r.y = (v[1] * q[0] + v[5] * q[1] + v[9] * q[2]) / v[13];
                    r.z = (v[2] * q[0] + v[6] * q[1] + v[10] * q[2]) / v[14];
                    return r;
                };
                const ShadowPoint ls = local(start), le = local(end);
                // TSShapeInstance::castRay (0x617260) and TSStatic::castRay (0x4c0d90) copy each hit that passes a fixed limit (1.0 and 1e8) and never lower that limit, so the
                // LAST mesh that is hit wins within an object, not the nearest; the container then keeps the nearest object (0x5ed340).
                bool got = false;
                LosHullHit h;
                const LosHull *last = nullptr;
                const auto anims = pose_los ? los_anims.find(casters[ci].shape) : los_anims.end();
                for (std::size_t mi = 0; mi < lit->second.size(); ++mi) {
                    const LosHull &hull = lit->second[mi];
                    const LosAnimation *anim = nullptr;
                    if (anims != los_anims.end()) {
                        const auto ait = anims->second.find(static_cast<int>(mi));
                        if (ait != anims->second.end()) anim = &ait->second;
                    }
                    LosHullHit one;
                    if (los_hull_cast_posed(hull, anim, phases[ci], ls, le, one) && one.t <= 1.0) { h = one; got = true; last = &hull; }
                }
                if (got && h.t < best_t) {
                    const LosHull &hull = *last;
                    best_t = h.t;
                    found = true;
                    if (std::getenv("OV_REPL_DEBUG")) std::printf("static hit: caster %zu shape %d at (%.2f %.2f %.2f) scale %.2f, segment x %.2f y %.2f, t %.5f z %.2f, hull planes %zu\n", ci, casters[ci].shape, v[3], v[7], v[11], v[12], start[0], start[1], h.t, 2000.0 - 4000.0 * h.t, hull.normals.size());
                    // The normal into world space as 0x5ae4d0 does it: the rotation applied to the normal divided by the scale, then normalised.
                    const double n[3] = {h.normal.x / v[12], h.normal.y / v[13], h.normal.z / v[14]};
                    double w[3];
                    for (int r = 0; r < 3; ++r) w[r] = v[r * 4] * n[0] + v[r * 4 + 1] * n[1] + v[r * 4 + 2] * n[2];
                    const double length = std::sqrt(w[0] * w[0] + w[1] * w[1] + w[2] * w[2]);
                    for (int r = 0; r < 3; ++r) hit.normal[r] = static_cast<float>(length > 0.0 ? w[r] / length : 0.0);
                    hit.type_mask = replicator_hit_static_shape | 0x1;
                }
            }
            return found;
        };
        // Water: each WATER line of the scene is a WaterBlock; WaterBlockSurface is its WaterBlock::castRay and the footprint test of 0x5fa230 is used: the default OV_WATER mode (footprint) builds water_footprints below, and only rect and ceil change or skip it.
        // OV_WATER = off leaves water out (to see its effect).
        const std::string water_mode = std::getenv("OV_WATER") ? std::getenv("OV_WATER") : "footprint";  // footprint, rect (the whole rectangle), ceil, off
        water_footprints.resize(water_blocks.size());
        for (std::size_t wi = 0; wi < water_blocks.size(); ++wi) {
            water_footprints[wi].build(heights.data(), water_blocks[wi].position, water_blocks[wi].scale, water_shore[wi][0], static_cast<float>(in.square_size), water_mode == "ceil");
            water_footprints[wi].tile = water_shore[wi][1] != 0.0f;
            if (water_mode == "footprint" || water_mode == "ceil") water_blocks[wi].footprint = &water_footprints[wi];
            if (std::getenv("OV_REPL_DEBUG")) {
                std::size_t wet = 0;
                for (std::uint8_t b : water_footprints[wi].water) wet += b;
                std::printf("water block %zu: origin square (%d, %d), %d x %d blocks of %d squares, %zu hold water\n", wi, water_footprints[wi].origin_x, water_footprints[wi].origin_y, water_footprints[wi].blocks_x, water_footprints[wi].blocks_y, water_footprints[wi].small_blocks ? 4 : 8, wet);
            }
        }
        const std::string interior_mode = std::getenv("OV_REPL_INTERIOR") ? std::getenv("OV_REPL_INTERIOR") : "on";  // on, off, or noflip (a diagnostic of the plane-flip reading)
        const char *statics_env = std::getenv("OV_REPL_STATICS");
        const bool use_repl_statics = !(statics_env && (std::string(statics_env) == "off" || std::string(statics_env) == "0"));
        long casts = 0, static_nearest = 0, interior_nearest = 0;
        const ReplicatorRayCast cast = [&](const float start[3], const float end[3], std::uint32_t mask, ReplicatorRayHit &hit) {
            double best_t = 2.0;
            bool found = false;
            ++casts;
            float z, n[3];
            if ((mask & replicator_hit_terrain) && terrain.at(start[0], start[1], z, n) && z <= start[2] && z >= end[2]) {
                best_t = (static_cast<double>(start[2]) - z) / (static_cast<double>(start[2]) - end[2]);
                hit.type_mask = replicator_hit_terrain;
                hit.point[0] = start[0]; hit.point[1] = start[1]; hit.point[2] = z;
                for (int k = 0; k < 3; ++k) hit.normal[k] = n[k];
                found = true;
            }
            if ((mask & replicator_hit_water) && water_mode != "off") {
                for (const WaterBlockSurface &w : water_blocks) {
                    double t;
                    float surface;
                    if (!w.cross(start, end, t, surface) || !(t < best_t)) continue;
                    best_t = t;
                    hit.type_mask = replicator_hit_water;
                    hit.point[0] = start[0]; hit.point[1] = start[1]; hit.point[2] = surface;
                    hit.normal[0] = hit.normal[1] = 0.0f; hit.normal[2] = 1.0f;
                    found = true;
                }
            }
            // Interiors (type 0x8): InteriorInstance::castRay (0x58f4d0) takes the segment into the instance's space and walks the first detail level's tree.
            if ((mask & 0x8) && interior_mode != "off") {
                for (std::size_t ii = 0; ii < interior_casters.size(); ++ii) {
                    const Aabb &b = interior_boxes[ii];
                    if (start[0] < b.lo[0] - 0.01f || start[0] > b.hi[0] + 0.01f || start[1] < b.lo[1] - 0.01f || start[1] > b.hi[1] + 0.01f) continue;
                    const auto bit = interior_bsps.find(interior_casters[ii].shape);
                    if (bit == interior_bsps.end()) continue;
                    const float *v = interior_casters[ii].v;
                    const auto local = [&](const float p[3], float out[3]) {
                        const float q[3] = {p[0] - v[3], p[1] - v[7], p[2] - v[11]};
                        out[0] = (v[0] * q[0] + v[4] * q[1] + v[8] * q[2]) / v[12];
                        out[1] = (v[1] * q[0] + v[5] * q[1] + v[9] * q[2]) / v[13];
                        out[2] = (v[2] * q[0] + v[6] * q[1] + v[10] * q[2]) / v[14];
                    };
                    float ls[3], le[3];
                    local(start, ls);
                    local(end, le);
                    InteriorRayHit h;
                    if (!interior_cast(bit->second, ls, le, h, interior_mode != "noflip") || !(h.t < best_t)) continue;
                    best_t = h.t;
                    const double n[3] = {h.normal[0] / v[12], h.normal[1] / v[13], h.normal[2] / v[14]};
                    double w[3];
                    for (int r = 0; r < 3; ++r) w[r] = v[r * 4] * n[0] + v[r * 4 + 1] * n[1] + v[r * 4 + 2] * n[2];
                    const double length = std::sqrt(w[0] * w[0] + w[1] * w[1] + w[2] * w[2]);
                    for (int r = 0; r < 3; ++r) hit.normal[r] = static_cast<float>(length > 0.0 ? w[r] / length : 0.0);
                    hit.type_mask = replicator_hit_interior;
                    hit.point[0] = start[0]; hit.point[1] = start[1];
                    hit.point[2] = static_cast<float>(start[2] + h.t * (static_cast<double>(end[2]) - start[2]));
                    found = true;
                    if (std::getenv("OV_REPL_DEBUG")) std::printf("interior hit: instance %zu at z %.2f (box z %.1f..%.1f) t %.5f normal (%.2f %.2f %.2f)\n", ii, hit.point[2], b.lo[2], b.hi[2], h.t, hit.normal[0], hit.normal[1], hit.normal[2]);
                }
            }
            if ((mask & 0x1) && use_repl_statics && cast_statics(start, end, best_t, hit)) {
                hit.point[0] = start[0]; hit.point[1] = start[1];
                hit.point[2] = static_cast<float>(start[2] + best_t * (static_cast<double>(end[2]) - start[2]));
                found = true;
                ++static_nearest;
            }
            return found;
        };
        const char *only_env = std::getenv("OV_REPL_ONLY");  // a diagnostic: only the replicator with this index (0 based, in the scene's order)
        int repl_index = 0;
        // Creation order: the client's replicator set order from the server's ghost-always send order (see replication_order: activateGhosting 0x5e7c30 / 0x5e6010 queue the objects last to first, arrival order 0x5e7e70 -> 0x4d2460),
        // walked first to last by StartClientReplication (0x4d2550). RenewShapes (0x4d2420) runs on all client replicators regardless of Interactions (unconfirmed: that server-side shapes clear ScopeAlways).
        // OV_REPL_ORDER unset or "ghost" is that order; "file", "reverse", "server_first" and "list:i,j,k" are diagnostics.
        std::vector<bool> server_side;
        for (const Replicator &r : replicators) server_side.push_back(r.v[32] != 0.0f);
        const std::vector<int> order = replication_order(replicators.size(), std::getenv("OV_REPL_ORDER"), server_side);
        for (const int oi : order) {
            const Replicator &r = replicators[oi];
            repl_index = oi;
            if (only_env && std::atoi(only_env) != repl_index) continue;
            if (const char *skip = std::getenv("OV_REPL_SKIP")) { if (std::atoi(skip) == repl_index) continue; }  // a diagnostic: leave this replicator out
            if (repl_mode == "off") break;
            const bool interactive = r.v[32] != 0.0f;
            if ((repl_mode == "interactive" && !interactive) || (repl_mode == "client" && interactive)) continue;
            ReplicatorSettings s;
            const float *v = r.v.data();
            s.seed = r.seed; s.shape_count = static_cast<std::uint32_t>(v[1]); s.shape_retries = static_cast<std::uint32_t>(v[2]);
            for (int k = 0; k < 2; ++k) { s.inner_radius[k] = static_cast<std::int32_t>(v[3 + k]); s.outer_radius[k] = static_cast<std::int32_t>(v[5 + k]); }
            s.allow_terrain = v[7] != 0; s.allow_interiors = v[8] != 0; s.allow_statics = v[9] != 0; s.allow_water = v[10] != 0;
            s.allow_water_surface = v[11] != 0; s.align_to_terrain = v[12] != 0; s.terrain_slope = static_cast<std::int32_t>(v[13]);
            for (int k = 0; k < 3; ++k) {
                s.terrain_alignment[k] = v[14 + k]; s.scale_min[k] = v[18 + k]; s.scale_max[k] = v[21 + k];
                s.rotate_min[k] = v[24 + k]; s.rotate_max[k] = v[27 + k];
            }
            s.fix_shape_aspect = v[17] != 0; s.offset_z = static_cast<std::int32_t>(v[30]); s.hide_replications = v[31] != 0;
            for (int row = 0; row < 3; ++row) for (int k = 0; k < 4; ++k) s.transform[row][k] = v[33 + row * 4 + k];
            // Each shape is in the container (0x68ab90) once created, so the next cast can hit it.
            if (const char *sk = std::getenv("OV_REPL_SKIPDRAWS")) s.skip_draws = static_cast<std::uint32_t>(std::atoi(sk));  // a diagnostic
            int placed_index = 0;
            const auto made = create_replicated_shapes(s, cast, [&](const ReplicatedShape &shape) {
                Caster c;
                phases.push_back(los_phase(world, 1, repl_index, placed_index));
                if (std::getenv("OV_LOS_PHASES") && los_anims.count(r.shape)) std::printf("los phase: replicator %d shape %d scene shape %d phase %.6f\n", repl_index, placed_index, r.shape, phases.back());
                ++placed_index;
                c.shape = r.shape;
                for (int row = 0; row < 3; ++row) for (int k = 0; k < 4; ++k) c.v[row * 4 + k] = shape.transform[row][k];
                for (int k = 0; k < 3; ++k) { c.v[12 + k] = shape.scale[k]; c.v[15 + k] = v[45 + k]; c.v[18 + k] = v[48 + k]; }
                casters.push_back(c);
                ray_boxes.push_back(std::getenv("OV_REPL_SELF") ? Aabb{{1e30f, 1e30f, 1e30f}, {-1e30f, -1e30f, -1e30f}} : box_of(c));  // OV_REPL_SELF set: placed shapes are not hit (a diagnostic)
                ++replicated;
            });
            replicator_failed += static_cast<long>(s.shape_count) - static_cast<long>(made.size());
        }
        std::printf("replicators %zu (%s): %ld shapes placed, %ld not placed; %ld casts, %ld ended on a static\n", replicators.size(), repl_mode.c_str(), replicated, replicator_failed, casts, static_nearest);
        (void)interior_nearest;
        if (!water_blocks.empty() && water_mode != "off") std::printf("water: %zu blocks, footprint mode %s\n", water_blocks.size(), water_mode.c_str());
    }

    float light[3];
    terrain_light_vector(in.sun, light);
    const int square = static_cast<int>(in.square_size);
    const float origin = -128.0f * static_cast<float>(square);

    std::vector<std::uint8_t> before(512 * 512 * 3), after(512 * 512 * 3), shadowed(512 * 512);
    relight_terrain_page(in, before.data(), shadowed.data());

    const auto t0 = std::chrono::steady_clock::now();
    TerrainHeightBounds bounds;
    bounds.build(heights.data());
    std::vector<std::uint8_t> marked(shadow_square_bitmap_bytes, 0);
    ShadowVolumeBsp bsp;
    long marking = 0, polys = 0, interior_marking = 0, interior_polys = 0;
    const char *interior_mode = std::getenv("OV_INTERIOR");
    const bool use_interiors = !(interior_mode && std::string(interior_mode) == "off");
    for (const Caster &c : interior_casters) {
        if (!use_interiors) break;
        StaticShadowCaster box;
        for (int r = 0; r < 3; ++r) for (int k = 0; k < 4; ++k) box.transform[r][k] = c.v[r * 4 + k];
        for (int k = 0; k < 3; ++k) box.scale[k] = c.v[12 + k];
        if (!mark_interior_proxy_squares(bounds, origin, origin, square, {}, {}, marked.data())) continue;
        ++interior_marking;
        const auto it = interior_files.find(c.shape);
        if (it == interior_files.end()) continue;
        for (const InteriorShadowSurface &surface : it->second) {  // 0x657380
            ShadowPoly poly;
            if (!interior_shadow_poly(surface, box.transform, box.scale, light, poly)) continue;
            bsp.build_poly_volume(poly, light);
            bsp.insert_poly(std::move(poly));
            ++interior_polys;
        }
    }
    for (const Caster &c : casters) {
        StaticShadowCaster box;
        for (int r = 0; r < 3; ++r) for (int k = 0; k < 4; ++k) box.transform[r][k] = c.v[r * 4 + k];
        for (int k = 0; k < 3; ++k) { box.scale[k] = c.v[12 + k]; box.box_minimum[k] = c.v[15 + k]; box.box_maximum[k] = c.v[18 + k]; }
        std::vector<ShadowPlane> planes;
        if (!static_shadow_planes(box, light, planes)) continue;
        if (!mark_shadowed_squares(bounds, origin, origin, square, planes, marked.data())) continue;  // 0x65ac20 returned false
        ++marking;
        const auto it = shapes.find(c.shape);
        if (it == shapes.end()) continue;
        const std::vector<float> &tri = it->second;
        for (std::size_t t = 0; t + 9 <= tri.size(); t += 9) {  // addStatic 0x653160
            ShadowPoint w[3];
            for (int k = 0; k < 3; ++k) {
                const float x = tri[t + k * 3] * box.scale[0], y = tri[t + k * 3 + 1] * box.scale[1], z = tri[t + k * 3 + 2] * box.scale[2];
                const auto row = [&](int r) { return static_cast<float>(static_cast<double>(box.transform[r][0]) * x + static_cast<double>(box.transform[r][1]) * y + static_cast<double>(box.transform[r][2]) * z + box.transform[r][3]); };
                w[k] = {row(0), row(1), row(2)};
            }
            const ShadowPlane facing = plane_from_points(w[0], w[1], w[2]);
            const double dot = static_cast<double>(light[2]) * facing.normal[2] + static_cast<double>(light[1]) * facing.normal[1] + static_cast<double>(light[0]) * facing.normal[0];
            if (!(static_cast<float>(dot) < 0.01f)) continue;
            ShadowPoly poly;
            poly.vertices = {w[0], w[1], w[2]};
            poly.plane = {{-facing.normal[0], -facing.normal[1], -facing.normal[2]}, -facing.distance};
            bsp.build_poly_volume(poly, light);
            bsp.insert_poly(std::move(poly));
            ++polys;
        }
    }
    const double build_seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();

    TerrainObjectShadow object;
    object.marked_squares = marked.data();
    object.volumes = &bsp;
    object.origin_x = object.origin_y = origin;
    object.allow_lexel_splits = splits;
    in.object_shadow = &object;
    const auto t1 = std::chrono::steady_clock::now();
    std::vector<float> raw_values;
    if (std::getenv("OV_DUMP_RAW")) { raw_values.assign(512 * 512 * 3, 0.0f); in.raw_values = raw_values.data(); }
    relight_terrain_page(in, after.data(), shadowed.data());
    in.raw_values = nullptr;
    if (const char *dump = std::getenv("OV_DUMP_RAW")) std::ofstream(dump, std::ios::binary).write(reinterpret_cast<const char *>(raw_values.data()), static_cast<std::streamsize>(raw_values.size() * sizeof(float)));
    const double relight_seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - t1).count();
    if (const char *dump = std::getenv("OV_DUMP")) std::ofstream(dump, std::ios::binary).write(reinterpret_cast<const char *>(after.data()), static_cast<std::streamsize>(after.size()));
    if (const char *dump = std::getenv("OV_DUMP_SHADOWED")) std::ofstream(dump, std::ios::binary).write(reinterpret_cast<const char *>(shadowed.data()), static_cast<std::streamsize>(shadowed.size()));  // self-shadowed samples per lexel

    const Totals b = compare(before, ref), a = compare(after, ref);
    // Point lights (0x648ea0 over every light, 0x6481f0 filter once, added at 0x657ab0). The registered colour is Colour * Brightness (rgb) and the
    // radius is Radius (fxLight::AnimateLight 0x4ce200 with no animation). A light restricted to its zone for diffuse light adds nothing to the
    // terrain when it lies in an inside zone of an interior and its object does not also overlap the outside (0x648ea0 head, using Interior::scanZones 0x588b40, which is not ported: the zone check is assumed, see the call below);
    // castsShadows rays test statics' LOS hulls (0x4c0d90 / 0x6202b0), terrain (0x603230), and interiors (0x588a10).
    std::vector<std::uint8_t> with_lights(512 * 512 * 3);
    Totals lit;
    bool lights_applied = false;
    double light_seconds = 0.0;
    int casting = 0, skipped_by_zone = 0;
    long ray_calls = 0, ray_hits = 0;
    for (const SceneLight &l : scene_lights) casting += l.v[12] != 0.0f;
    if (!scene_lights.empty() && !(std::getenv("OV_LIGHTS") && std::string(std::getenv("OV_LIGHTS")) == "off")) {
        const auto t2 = std::chrono::steady_clock::now();
        // Container::castRay (0x5ed340) with type mask 0x40000000 (assumed to be the statics): each caster takes the segment into object space
        // (inverse transform, divided by the scale) and asks TSStatic::castRay (0x4c0d90) -> every line-of-sight mesh hull (0x6202b0).
        struct Box { float lo[3], hi[3]; };
        std::vector<Box> world_box(casters.size());
        for (std::size_t ci = 0; ci < casters.size(); ++ci) {
            const Caster &c = casters[ci];
            Box &b = world_box[ci];
            for (int k = 0; k < 3; ++k) { b.lo[k] = 1e30f; b.hi[k] = -1e30f; }
            for (int corner = 0; corner < 8; ++corner) {
                float o[3];
                for (int k = 0; k < 3; ++k) o[k] = ((corner >> k) & 1 ? c.v[18 + k] : c.v[15 + k]) * c.v[12 + k];
                for (int r = 0; r < 3; ++r) {
                    const float w = c.v[r * 4] * o[0] + c.v[r * 4 + 1] * o[1] + c.v[r * 4 + 2] * o[2] + c.v[r * 4 + 3];
                    b.lo[r] = std::min(b.lo[r], w);
                    b.hi[r] = std::max(b.hi[r], w);
                }
            }
        }
        TerrainSurface light_terrain;
        light_terrain.heights = heights.data();
        light_terrain.empty_squares = in.empty_squares;
        light_terrain.square_size = static_cast<float>(in.square_size);
        light_terrain.origin_x = light_terrain.origin_y = -128.0f * static_cast<float>(static_cast<int>(in.square_size));
        light_terrain.tile = terrain_tile;
        std::vector<Box> interior_world_box(interior_casters.size());
        for (std::size_t ci = 0; ci < interior_casters.size(); ++ci) {
            const Caster &c = interior_casters[ci];
            Box &b = interior_world_box[ci];
            for (int k = 0; k < 3; ++k) { b.lo[k] = 1e30f; b.hi[k] = -1e30f; }
            for (int corner = 0; corner < 8; ++corner) {
                float o[3];
                for (int k = 0; k < 3; ++k) o[k] = ((corner >> k) & 1 ? c.v[18 + k] : c.v[15 + k]) * c.v[12 + k];
                for (int r = 0; r < 3; ++r) {
                    const float w = c.v[r * 4] * o[0] + c.v[r * 4 + 1] * o[1] + c.v[r * 4 + 2] * o[2] + c.v[r * 4 + 3];
                    b.lo[r] = std::min(b.lo[r], w);
                    b.hi[r] = std::max(b.hi[r], w);
                }
            }
        }
        const ShadowRayTest ray_test = [&](const ShadowPoint &s, const ShadowPoint &e) {
            const float lo[3] = {std::min(s.x, e.x) - 0.01f, std::min(s.y, e.y) - 0.01f, std::min(s.z, e.z) - 0.01f};
            const float hi[3] = {std::max(s.x, e.x) + 0.01f, std::max(s.y, e.y) + 0.01f, std::max(s.z, e.z) + 0.01f};
            for (std::size_t ci = 0; ci < casters.size(); ++ci) {
                const Box &b = world_box[ci];
                if (b.hi[0] < lo[0] || b.lo[0] > hi[0] || b.hi[1] < lo[1] || b.lo[1] > hi[1] || b.hi[2] < lo[2] || b.lo[2] > hi[2]) continue;
                const auto found = los_shapes.find(casters[ci].shape);
                if (found == los_shapes.end() || found->second.empty()) continue;
                const float *v = casters[ci].v;
                const auto local = [&](const ShadowPoint &p) {
                    const float q[3] = {p.x - v[3], p.y - v[7], p.z - v[11]};
                    ShadowPoint r;
                    r.x = (v[0] * q[0] + v[4] * q[1] + v[8] * q[2]) / v[12];
                    r.y = (v[1] * q[0] + v[5] * q[1] + v[9] * q[2]) / v[13];
                    r.z = (v[2] * q[0] + v[6] * q[1] + v[10] * q[2]) / v[14];
                    return r;
                };
                const ShadowPoint ls = local(s), le = local(e);
                for (const LosHull &hull : found->second)
                    if (los_hull_ray(hull, ls, le)) return true;
            }
            // TerrainBlock carries 0x40000000 too (0x60681f in its constructor): the ray meets the terrain as TerrainBlock::castRay (0x603230) answers it. OV_LIGHT_TERRAIN=off leaves it out.
            if (!(std::getenv("OV_LIGHT_TERRAIN") && std::string(std::getenv("OV_LIGHT_TERRAIN")) == "off")) {
                const float a[3] = {s.x, s.y, s.z}, b[3] = {e.x, e.y, e.z};
                if (light_terrain.segment_hits(a, b)) return true;
            }
            // InteriorInstances carry type bit 0x40000000 as well (their constructor 0x591e91), so the same Container::castRay reaches Interior::castRay (0x588a10).
            if (std::getenv("OV_LIGHT_INTERIORS") == nullptr || std::string(std::getenv("OV_LIGHT_INTERIORS")) != "off") {
                for (std::size_t ii = 0; ii < interior_casters.size(); ++ii) {
                    const Box &b = interior_world_box[ii];
                    if (b.hi[0] < lo[0] || b.lo[0] > hi[0] || b.hi[1] < lo[1] || b.lo[1] > hi[1] || b.hi[2] < lo[2] || b.lo[2] > hi[2]) continue;
                    const auto bit = interior_bsps.find(interior_casters[ii].shape);
                    if (bit == interior_bsps.end()) continue;
                    const float *v = interior_casters[ii].v;
                    const auto local = [&](const ShadowPoint &p, float out[3]) {
                        const float q[3] = {p.x - v[3], p.y - v[7], p.z - v[11]};
                        out[0] = (v[0] * q[0] + v[4] * q[1] + v[8] * q[2]) / v[12];
                        out[1] = (v[1] * q[0] + v[5] * q[1] + v[9] * q[2]) / v[13];
                        out[2] = (v[2] * q[0] + v[6] * q[1] + v[10] * q[2]) / v[14];
                    };
                    float ls[3], le[3];
                    local(s, ls);
                    local(e, le);
                    InteriorRayHit h;
                    if (interior_cast(bit->second, ls, le, h)) return true;
                }
            }
            return false;
        };
        const ShadowRayTest counted = [&](const ShadowPoint &s, const ShadowPoint &e) { ++ray_calls; const bool hit = ray_test(s, e); ray_hits += hit; return hit; };
        TerrainLightMap map(512 * 512 * 4, 0.0f);
        int light_index = -1;
        for (const SceneLight &l : scene_lights) {
            ++light_index;
            if (const char *only = std::getenv("OV_LIGHT_ONLY")) { if (std::atoi(only) != light_index) continue; }  // a diagnostic: one light only
            // light zone: 0 outside, 1 when inside an interior zone; other zone: -1 (assumed, see above).
            const PointLightZoneRule rule = point_light_zone_rule(l.v[13] != 0.0f, l.v[14] != 0.0f, l.v[15] != 0.0f ? 1 : 0, l.v[16] == 0.0f ? 0 : -1);
            if (!rule.diffuse) { ++skipped_by_zone; continue; }
            TerrainPointLight light;
            light.position = {l.v[0] + (std::getenv("OV_LIGHT_DX") ? static_cast<float>(std::atof(std::getenv("OV_LIGHT_DX"))) : 0.0f), l.v[1] + (std::getenv("OV_LIGHT_DY") ? static_cast<float>(std::atof(std::getenv("OV_LIGHT_DY"))) : 0.0f), l.v[2] + (std::getenv("OV_LIGHT_DZ") ? static_cast<float>(std::atof(std::getenv("OV_LIGHT_DZ"))) : 0.0f)};  // OV_LIGHT_DZ: a diagnostic offset of every light's height
            for (int k = 0; k < 3; ++k) light.colour[k] = l.v[3 + k] * l.v[7] * (std::getenv("OV_LIGHT_SCALE") ? static_cast<float>(std::atof(std::getenv("OV_LIGHT_SCALE"))) : 1.0f);  // OV_LIGHT_SCALE: a diagnostic factor on every colour
            light.colour[3] = l.v[6];
            light.radius = l.v[8];
            light.local_ambient_amount = l.v[9];
            light.use_normals = l.v[10] != 0.0f;
            light.double_sided_ambient = l.v[11] != 0.0f;
            light.casts_shadows = l.v[12] != 0.0f;
            accumulate_point_light(light, heights.data(), in.empty_squares, square, origin, origin, counted, map);
        }
        filter_point_light_map(map);
        in.point_light_map = map.data();
        relight_terrain_page(in, with_lights.data(), shadowed.data());
        in.point_light_map = nullptr;
        lights_applied = true;
        light_seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - t2).count();
        lit = compare(with_lights, ref);
        if (const char *dump = std::getenv("OV_LIGHT_DUMP")) std::ofstream(dump, std::ios::binary).write(reinterpret_cast<const char *>(with_lights.data()), static_cast<std::streamsize>(with_lights.size()));
        std::printf("point lights %zu (%d skipped by zone, %d cast shadows): rays %ld, blocked %ld; values exact + lights %.6f; lexels exact %ld; %.3f s\n",
                    scene_lights.size(), skipped_by_zone, casting, ray_calls, ray_hits, lit.values / 786432.0, lit.lexels, light_seconds);
    }
    // OV_PAGE_OUT: the page the original's relight would save (sun, object shadows, and point lights when the scene has them),
    // 512 * 512 * 3 bytes in the cache's B, G, R order. converters/lighting/terrain_relight.py reads it.
    if (const char *out = std::getenv("OV_PAGE_OUT")) {
        const std::vector<std::uint8_t> &final_page = lights_applied ? with_lights : after;
        std::ofstream(out, std::ios::binary).write(reinterpret_cast<const char *>(final_page.data()), static_cast<std::streamsize>(final_page.size()));
        std::printf("relight page: build %.3f s, sun and object shadows %.3f s, point lights %.3f s\n", build_seconds, relight_seconds, light_seconds);
    }
    std::printf("casters %zu, marking squares %ld, volumes %zu (%ld triangles facing the sun), tree nodes %zu; splits %d\n", casters.size(), marking, bsp.volume_count(), polys, bsp.node_count(), splits ? 1 : 0);
    std::printf("interiors %zu instances, %ld marking, %ld surface polygons facing the sun\n", interior_casters.size(), interior_marking, interior_polys);
    std::printf("build %.3f s, relight %.3f s\n", build_seconds, relight_seconds);
    std::printf("values exact: before %.6f  after %.6f   lexels exact: before %ld  after %ld of 262144\n", b.values / 786432.0, a.values / 786432.0, b.lexels, a.lexels);
    const auto print_buckets = [&](const char *label, const std::vector<std::uint8_t> &page, const Totals &tot) {
        long buckets[5] = {};  // (unused), near terrain self-shadow, interior reach, light reach, other
        for (int row = 0; row < 512; ++row) for (int col = 0; col < 512; ++col) {
            const int i = row * 512 + col;
            if (page[i * 3] == ref[i * 3] && page[i * 3 + 1] == ref[i * 3 + 1] && page[i * 3 + 2] == ref[i * 3 + 2]) continue;
            bool near_self = false;
            for (int dr = -2; dr <= 2 && !near_self; ++dr) for (int dc = -2; dc <= 2; ++dc) {
                const int rr = row + dr, cc = col + dc;
                if (rr >= 0 && rr < 512 && cc >= 0 && cc < 512 && shadowed[rr * 512 + cc]) { near_self = true; break; }
            }
            const int bucket = near_self ? 1 : (light_mask[i] & 1) ? 3 : mask[i] == 1 ? 2 : 4;
            ++buckets[bucket];
        }
        std::printf("remaining differing lexels%s %ld: within 2 lexels of terrain self-shadow %ld, else within a static light's radius %ld, else interior reach %ld, else unclassified %ld\n",
                    label, 262144 - tot.lexels, buckets[1], buckets[3], buckets[2], buckets[4]);
    };
    print_buckets("", after, a);
    if (!scene_lights.empty() && !(std::getenv("OV_LIGHTS") && std::string(std::getenv("OV_LIGHTS")) == "off")) {
        print_buckets(" (+ lights)", with_lights, lit);
    }
    return 0;
}
