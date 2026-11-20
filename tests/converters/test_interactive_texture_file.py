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


@unittest.skipIf(assets is None, MISSING)
class TestInteractiveTextureFile(unittest.TestCase):
    def compile(self, blocks, placements):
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
                           + "};\n//--- OBJECT WRITE END ---\n", encoding="utf-8")
        result = assets.compile_world(mission, Path(temporary.name) / "out")
        doc = json.loads(Path(result["records"]).read_text())
        manifest = json.loads(Path(result["manifest"]).read_text())
        records = [r for r in doc["records"] if r["class"] == "ClientEditInteractiveObject"]
        return records, manifest

    def texture_hashes(self, record):
        return [m["texture"]["sha256"] if m["texture"] else None for m in record["renderable"]["materials"]]

    def test_textureFile_replaces_every_material_slot_and_keeps_flags(self):
        """Protects: a datablock's textureFile becomes the texture of every material slot of the placed
        shape, and each slot keeps its material flags.
        Truth: DB_5945 in the original interactiveObjects datablocks (shapeFile crystal_green02.dts,
        textureFile crystal_blue.png); InteractiveObjectData::onNewDataBlock 0x51cbe0 -> 0x62c2a0 retextures
        all slots of the shape instance. The translucent flag on slot 1 is set in the synthetic shape."""
        records, _ = self.compile([datablock("DB_5945", REF + "crystal_blue.png")], ["DB_5945"])
        placed = records[0]
        self.assertEqual(placed["disposition"], "converted_candidate")
        self.assertEqual(self.texture_hashes(placed), [self.pngs["crystal_blue"]] * 2)
        flags = [m["raw_flags"] for m in placed["renderable"]["materials"]]
        self.assertEqual(flags[0], MAT_S_WRAP | MAT_T_WRAP)
        self.assertEqual(flags[TRANSLUCENT_SLOT], MAT_S_WRAP | MAT_T_WRAP | MAT_TRANSLUCENT)

    def test_datablock_without_textureFile_is_unchanged(self):
        """Protects: a datablock with no textureFile keeps the shape's own textures and its plain asset id and hash.
        Truth: the synthetic shape's materials crystal_green and crystal_glow; the original only retextures
        when textureFile (+0x274) is set."""
        records, _ = self.compile([datablock("DB_PLAIN")], ["DB_PLAIN"])
        placed = records[0]
        self.assertEqual(self.texture_hashes(placed), [self.pngs["crystal_green"], self.pngs["crystal_glow"]])
        self.assertEqual(placed["asset_id"], REF + "crystal_green02.dts")
        self.assertEqual(placed["renderable"]["asset_hash"], placed["renderable"]["collision"]["source"]["sha256"])

    def test_meshes_are_shared_per_shape_and_texture_pair(self):
        """Protects: one exported mesh per (shape, texture) pair: two placements with the same pair share
        it, a different textureFile on the same shape gets its own, and asset ids differ with the pair.
        Truth: the original keeps one texture per datablock instance; the pairs here are blue/blue/white/none
        by hand (3 distinct pairs, 4 placements)."""
        blocks = [datablock("DB_A", REF + "crystal_blue.png"), datablock("DB_B", REF + "crystal_white.png"),
                  datablock("DB_C", REF + "crystal_blue.png"), datablock("DB_D")]
        records, manifest = self.compile(blocks, ["DB_A", "DB_B", "DB_C", "DB_D"])
        a, b, c, d = records
        self.assertEqual(a["renderable"]["asset_hash"], c["renderable"]["asset_hash"])
        self.assertEqual(a["asset_id"], c["asset_id"])
        self.assertEqual(len({r["renderable"]["asset_hash"] for r in records}), 3)
        self.assertEqual(len({r["asset_id"] for r in records}), 3)
        self.assertEqual(len({r["renderable"]["mesh"]["obj"] for r in records}), 3)
        self.assertEqual(manifest["renderable_asset_count"], 3)
        self.assertEqual(self.texture_hashes(b), [self.pngs["crystal_white"]] * 2)

    def test_unresolvable_textureFile_keeps_own_textures_with_a_named_warning(self):
        """Protects: a textureFile naming no file keeps the shape's own textures and says so by name.
        Truth: no such file exists in the synthetic archive; the original loader's missing-file behaviour
        (0x66adb0) is not recovered, so this is a kept deviation, not original behaviour."""
        records, _ = self.compile([datablock("DB_GONE", REF + "crystal_missing.png")], ["DB_GONE"])
        placed = records[0]
        self.assertEqual(self.texture_hashes(placed), [self.pngs["crystal_green"], self.pngs["crystal_glow"]])
        warning = next(d for d in placed["diagnostics"] if d["code"] == "interactive_texture_file_unresolved")
        self.assertEqual(warning["texture_file"], REF + "crystal_missing.png")


if __name__ == "__main__":
    unittest.main()
