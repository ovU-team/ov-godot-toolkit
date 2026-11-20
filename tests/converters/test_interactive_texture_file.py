"""Interactive object datablock textureFile: the shape is retextured the way the 2015 client does."""
import json
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
try:
    from converters.content_names import WORLD
    from converters.packages import static_assets as assets
    from dtslib import (PRIM_INDEXED, PRIM_TRIANGLES, Detail, Material, Mesh, Node, Object, ObjectState,
                        Primitive, Quat16, Shape, write_shape_file)
    from dtslib.types import MAT_S_WRAP, MAT_T_WRAP, MAT_TRANSLUCENT
except ImportError as missing:  # dtslib is fetched separately (converters/fetch_dtslib.py)
    assets = None
    MISSING = str(missing)
else:
    MISSING = ""

ROCKS = "shapes/static/nature/rocks/"
REF = "~/data/live_assets/" + ROCKS
TRANSLUCENT_SLOT = 1


def png(rgb):
    """A 1x1 opaque PNG whose bytes differ per colour."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00" + bytes(rgb))) + chunk(b"IEND", b""))


def two_slot_shape():
    """Two triangles, one per material slot; slot 1 is translucent (flag that must survive a retexture)."""
    shape = Shape()
    shape.names = ["base", "detail2", "crystal"]
    shape.nodes = [Node(name_index=0, parent_index=-1)]
    shape.default_rotations = [Quat16.identity()]
    shape.default_translations = [(0.0, 0.0, 0.0)]
    mesh = Mesh()
    mesh.verts = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (0, 1, 1)]
    mesh.verts = [tuple(float(c) for c in v) for v in mesh.verts]
    mesh.tverts = [(0.0, 0.0), (1.0, 0.0), (0.0, 1.0)] * 2
    mesh.norms = [(0.0, 0.0, 1.0)] * 6
    mesh.primitives = [Primitive(0, 3, 0 | PRIM_TRIANGLES | PRIM_INDEXED), Primitive(3, 3, 1 | PRIM_TRIANGLES | PRIM_INDEXED)]
    mesh.indices = [0, 1, 2, 3, 4, 5]
    mesh.verts_per_frame = 6
    mesh.bounds = (0.0, 0.0, 0.0, 1.0, 1.0, 1.0)
    mesh.center = (0.5, 0.5, 0.5)
    mesh.radius_int = 1
    shape.meshes = [mesh]
    shape.objects = [Object(name_index=2, num_meshes=1, start_mesh_index=0, node_index=0)]
    shape.object_states = [ObjectState(1.0, 0, 0)]
    shape.details = [Detail(name_index=1, sub_shape_num=0, object_detail_num=0, size=2.0)]
    shape.sub_shape_first_node = [0]; shape.sub_shape_first_object = [0]; shape.sub_shape_first_decal = [0]
    shape.sub_shape_num_nodes = [1]; shape.sub_shape_num_objects = [1]; shape.sub_shape_num_decals = [0]
    shape.materials = [Material(name="crystal_green"), Material(name="crystal_glow", flags=MAT_S_WRAP | MAT_T_WRAP | MAT_TRANSLUCENT)]
    shape.smallest_visible_size = 2.0
    shape.radius = 1.0; shape.tube_radius = 1.0
    shape.center = (0.5, 0.5, 0.5)
    shape.bounds = (0.0, 0.0, 0.0, 1.0, 1.0, 1.0)
    return shape


def datablock(name, texture=None):
    line = f'   textureFile = "{texture}";\n' if texture else ""
    return (f'datablock ClientEditInteractiveObjectData({name}) {{\n   canSaveDynamicFields = "1";\n'
            f'   shapeFile = "{REF}crystal_green02.dts";\n{line}}};\n')


def placement(name, x):
    return (f'   new ClientEditInteractiveObject() {{\n      canSaveDynamicFields = "1";\n      position = "{x} 0 0";\n'
            f'      rotation = "1 0 0 0";\n      scale = "1 1 1";\n      dataBlock = "{name}";\n   }};\n')


def static_placement(texture, x):
    line = f'      textureFile = "{texture}";\n' if texture else ""
    return (f'   new ClientEditTSStatic() {{\n      canSaveDynamicFields = "1";\n      position = "{x} 0 0";\n'
            f'      rotation = "1 0 0 0";\n      scale = "1 1 1";\n      shapeName = "{REF}crystal_green02.dts";\n{line}   }};\n')


@unittest.skipIf(assets is None, MISSING)
class TestInteractiveTextureFile(unittest.TestCase):
    def compile(self, blocks, placements, statics=()):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name) / "onverse"
        rocks = root / "data/live_assets" / ROCKS
        rocks.mkdir(parents=True)
        write_shape_file(two_slot_shape(), rocks / "crystal_green02.dts")
        self.pngs = {}
        for name, colour in (("crystal_green", (0, 200, 0)), ("crystal_glow", (255, 255, 255)),
                             ("crystal_blue", (0, 0, 200)), ("crystal_white", (250, 250, 250))):
            (rocks / (name + ".png")).write_bytes(png(colour))
            self.pngs[name] = assets.sha(rocks / (name + ".png"))
        (root / "server/datablocks").mkdir(parents=True)
        (root / "server/datablocks/interactiveObjects.builder.cs").write_text("".join(blocks), encoding="utf-8")
        mission = root / "Hub.builder.mis"
        mission.write_text("//--- OBJECT WRITE BEGIN ---\nnew SimGroup(LocationGroup) {\n   canSaveDynamicFields = \"1\";\n"
                           + "".join(placement(n, i) for i, n in enumerate(placements))
                           + "".join(static_placement(tex, 10 + i) for i, tex in enumerate(statics))
                           + "};\n//--- OBJECT WRITE END ---\n", encoding="utf-8")
        self.project = Path(temporary.name)
        (self.project / "project.godot").write_text("", encoding="utf-8")
        result = assets.compile_world(mission, self.project / "generated" / WORLD)
        doc = json.loads(Path(result["records"]).read_text())
        manifest = json.loads(Path(result["manifest"]).read_text())
        self.world_dir = Path(result["records"]).parent
        self.records = doc["records"]
        records = [r for r in doc["records"] if r["class"] == "ClientEditInteractiveObject"]
        return records, manifest

    def texture_hashes(self, materials):
        return [m["texture"]["sha256"] if m["texture"] else None for m in materials]

    def drawn_hashes(self, record):
        override = record["renderable"].get("texture_override")
        return self.texture_hashes((override or record["renderable"])["materials"])

    def test_textureFile_replaces_every_material_slot_and_keeps_flags(self):
        """Protects: a datablock's textureFile becomes the texture of every material slot of the drawn
        variant of the placed shape, and each slot keeps its material flags.
        Truth: DB_5945 in the original interactiveObjects datablocks (shapeFile crystal_green02.dts,
        textureFile crystal_blue.png); InteractiveObjectData::onNewDataBlock 0x51cbe0 -> 0x62c2a0 retextures
        all slots of the shape instance. The translucent flag on slot 1 is set in the synthetic shape."""
        records, _ = self.compile([datablock("DB_5945", REF + "crystal_blue.png")], ["DB_5945"])
        placed = records[0]
        self.assertEqual(placed["disposition"], "converted_candidate")
        self.assertEqual(self.drawn_hashes(placed), [self.pngs["crystal_blue"]] * 2)
        flags = [m["raw_flags"] for m in placed["renderable"]["texture_override"]["materials"]]
        self.assertEqual(flags[0], MAT_S_WRAP | MAT_T_WRAP)
        self.assertEqual(flags[TRANSLUCENT_SLOT], MAT_S_WRAP | MAT_T_WRAP | MAT_TRANSLUCENT)
        scene = (self.world_dir / next(p.name for p in self.world_dir.glob("*.tscn"))).read_text()
        self.assertIn(placed["renderable"]["texture_override"]["mesh"]["obj"], scene)

    def test_datablock_without_textureFile_is_unchanged(self):
        """Protects: a datablock with no textureFile keeps the shape's own textures and has no override.
        Truth: the synthetic shape's materials crystal_green and crystal_glow; the original only retextures
        when textureFile (+0x274) is set."""
        records, _ = self.compile([datablock("DB_PLAIN")], ["DB_PLAIN"])
        placed = records[0]
        self.assertEqual(self.drawn_hashes(placed), [self.pngs["crystal_green"], self.pngs["crystal_glow"]])
        self.assertNotIn("texture_override", placed["renderable"])
        self.assertEqual(placed["renderable"]["asset_hash"], placed["renderable"]["collision"]["source"]["sha256"])

    def test_identity_stays_the_shapes_and_variants_are_shared_per_pair(self):
        """Protects: asset_id, asset_hash and the shape's metadata stay those of the shape under any textureFile;
        only the drawn variant is keyed by the (shape, texture) pair, shared by equal pairs.
        Truth: the pairs here are blue/white/blue/none by hand (2 distinct variants, 4 placements, 1 shape);
        catalog.py and static_shape_collision.cpp read asset_id and source.sha256 of the shape."""
        blocks = [datablock("DB_A", REF + "crystal_blue.png"), datablock("DB_B", REF + "crystal_white.png"),
                  datablock("DB_C", REF + "crystal_blue.png"), datablock("DB_D")]
        records, manifest = self.compile(blocks, ["DB_A", "DB_B", "DB_C", "DB_D"])
        a, b, c, d = records
        self.assertEqual({r["asset_id"] for r in records}, {REF + "crystal_green02.dts"})
        self.assertEqual(len({r["renderable"]["asset_hash"] for r in records}), 1)
        self.assertEqual(manifest["renderable_asset_count"], 1)
        keys = [r["renderable"].get("texture_override", {}).get("asset_key") for r in records]
        self.assertEqual(keys[0], keys[2])
        self.assertNotEqual(keys[0], keys[1])
        self.assertIsNone(keys[3])
        self.assertEqual(len({r["renderable"]["texture_override"]["mesh"]["obj"] for r in (a, b, c)}), 2)
        self.assertEqual(self.drawn_hashes(b), [self.pngs["crystal_white"]] * 2)
        self.assertEqual(self.drawn_hashes(d), [self.pngs["crystal_green"], self.pngs["crystal_glow"]])

    def test_catalog_and_streaming_still_find_a_retextured_placements_metadata(self):
        """Protects: the shape's assets/<sha>.json stays the unretextured metadata, so catalog lookup by
        asset_id and the world asset table find a retextured placement.
        Truth: catalog.index_asset_meta keys assets/ by source.sha256 and catalog.py matches
        source.reference to asset_id; the static collision loader wants metadata basename == source.sha256."""
        from converters.packages import catalog, streaming
        records, manifest = self.compile([datablock("DB_5945", REF + "crystal_blue.png")], ["DB_5945"])
        placed = records[0]
        meta = catalog.index_asset_meta(self.world_dir / "assets")
        sha = placed["renderable"]["asset_hash"]
        self.assertEqual(list(meta), [sha])
        self.assertTrue((self.world_dir / "assets" / (sha + ".json")).is_file())
        self.assertEqual(meta[sha]["source"]["reference"], placed["asset_id"])
        self.assertEqual(self.texture_hashes(meta[sha]["materials"]), [self.pngs["crystal_green"], self.pngs["crystal_glow"]])
        table = streaming._world_asset_meta("Hub", self.records, manifest)
        self.assertEqual(list(table), [placed["asset_id"]])

    def test_packaged_world_holds_everything_the_scene_references_for_a_retextured_placement(self):
        """Protects: the packaged source closure of a world with a retextured placement contains every file
        the world scene references, directly or through its materials, including the variant mesh and its texture.
        Truth: the scene's own res:// resource paths and its materials' ext_resource paths; nothing at run time
        reads variants/<key>.json (the scene, catalog and static collision read assets/ and renderables/ only),
        so that converter metadata stays outside PACKAGED_WORLD_ASSET_DIRS."""
        import re
        from converters.packages import streaming
        records, _ = self.compile([datablock("DB_5945", REF + "crystal_blue.png")], ["DB_5945"])
        variant = records[0]["renderable"]["texture_override"]
        placement = json.loads((self.world_dir / "placement_manifest.json").read_text())
        packaged = {p.resolve() for p in streaming._package_sources("Hub", self.project, {"artifact_hashes": {}})}
        scene = self.world_dir / placement["world_scene"]
        def references(file):
            for target in re.findall(r'path="([^"]+)"', file.read_text()):
                yield (self.project / target[6:]) if target.startswith("res://") else (file.parent / target)
        needed, pending = set(), [scene]
        while pending:
            for target in references(pending.pop()):
                target = target.resolve()
                if target not in needed:
                    needed.add(target)
                    if target.suffix == ".tres": pending.append(target)
        self.assertIn((self.world_dir / variant["mesh"]["obj"]).resolve(), needed)
        self.assertTrue(any(p.suffix == ".png" and self.pngs["crystal_blue"] == assets.sha(p) for p in needed))
        self.assertEqual(sorted(str(p) for p in needed - packaged), [])
        self.assertTrue((self.world_dir / "variants").is_dir())
        self.assertFalse(any("variants" in p.parts for p in packaged))

    def test_tsstatic_textureFile_retextures_like_the_datablock_field(self):
        """Protects: a TSStatic's own textureFile retextures its shape the same way.
        Truth: TSStatic::onAdd 0x4c18d0 reads textureFile (+0x280) at 0x4c1c12 and calls 0x62c2a0, the same
        routine as the interactive datablock; a TSStatic without the field is untouched."""
        self.compile([], [], statics=[REF + "crystal_white.png", None])
        statics = [r for r in self.records if r["class"] == "ClientEditTSStatic"]
        self.assertEqual(self.drawn_hashes(statics[0]), [self.pngs["crystal_white"]] * 2)
        self.assertEqual(self.drawn_hashes(statics[1]), [self.pngs["crystal_green"], self.pngs["crystal_glow"]])
        self.assertEqual(statics[0]["renderable"]["asset_hash"], statics[1]["renderable"]["asset_hash"])

    def test_missing_textureFile_keeps_own_textures_and_warns(self):
        """Protects: a textureFile no file satisfies keeps the shape's own textures and says so by name.
        Truth: the original loader (0x66adb0 -> 0x66aad0) returns null, 0x62c2a0 then assigns nothing and the
        client logs "Could not locate texture"."""
        records, _ = self.compile([datablock("DB_GONE", REF + "crystal_missing.png")], ["DB_GONE"])
        placed = records[0]
        self.assertEqual(self.drawn_hashes(placed), [self.pngs["crystal_green"], self.pngs["crystal_glow"]])
        self.assertNotIn("texture_override", placed["renderable"])
        warning = next(d for d in placed["diagnostics"] if d["code"] == "could_not_locate_texture")
        self.assertEqual(warning["texture_file"], REF + "crystal_missing.png")

    def test_textureFile_resolves_by_the_walk_up_rule_in_the_loader_order(self):
        """Protects: textureFile resolves as TextureManager does: name as given, then .jpg .png .gif .bmp
        appended, then the immediate parent directory dropped, case-insensitively.
        Truth: loader 0x66adb0 -> 0x66aad0 as recovered in review of the original: a/b/c/f.png -> a/b/f.png."""
        mod = "onverse"
        base = Path("/x")
        index = assets.TorqueTextureIndex(None)
        index.mod = mod
        for resource, name in (("onverse/data/live_assets/shapes/static/nature/rocks/crystal_blue.png", "walked.png"),
                               ("onverse/data/live_assets/shapes/flag.jpg", "flag.jpg"),
                               ("onverse/data/live_assets/shapes/flag.png", "flag_png.png")):
            index[resource] = [base / name]
        walked = assets.resolve_torque_resource(index, "~/data/live_assets/shapes/static/nature/rocks/sub/Crystal_Blue.png")
        self.assertEqual((walked["status"], walked["path"].name), ("resolved", "walked.png"))
        self.assertEqual(walked["resource_path"].lower(), "onverse/data/live_assets/shapes/static/nature/rocks/crystal_blue.png")
        # extension order: .jpg is tried before .png, and only after the name as given fails.
        order = assets.resolve_torque_resource(index, "~/data/live_assets/shapes/flag")
        self.assertEqual(order["path"].name, "flag.jpg")
        # two levels up is reached by repeating the drop, three directories deep.
        deep = assets.resolve_torque_resource(index, "~/data/live_assets/shapes/placed/art/flag.png")
        self.assertEqual((deep["status"], deep["path"].name), ("resolved", "flag_png.png"))
        gone = assets.resolve_torque_resource(index, "~/data/live_assets/shapes/placed/art/none.png")
        self.assertEqual(gone["status"], "texture_missing")


if __name__ == "__main__":
    unittest.main()
