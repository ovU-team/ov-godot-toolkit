import hashlib
import json
import math
import os
import sys
import struct
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from converters.terrain.terrain_materials import (  # noqa: E402
    artifact_set_hash, convert_world, decode_empty_squares, decode_ter_v5,
    parse_world_records, read_control_map, resolve_asset_reference, _float_height_map_bytes,
    _source_to_import_col, _source_to_import_row, encode_terrain3d_controls,
)
from tests.converters.env_compat import env_value  # noqa: E402


def fixture_root():
    candidates = [Path(env_value("OVU_TERRAIN_FIXTURES"))] if env_value("OVU_TERRAIN_FIXTURES") else []
    for candidate in candidates:
        if (candidate / "server/data/Hub2012.builder.mis").is_file():
            return candidate
    raise unittest.SkipTest("terrain fixtures unavailable; set OVU_TERRAIN_FIXTURES")


class TestTerrainMaterials(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = fixture_root()
        selected_project = env_value("OVU_CONSUMER_PROJECT_ROOT")
        cls.project_root = Path(selected_project).resolve() if selected_project else None
        cls.mis = cls.fixture / "server/data"
        cls.terrain = cls.fixture / "data/live_assets/engine/terrain"

    def test_fingerprints_and_frozen_records(self):
        """Protects: terrain records carry the current format ID ovu.world-records.v2 and the recovered missions keep their source hashes.
        Truth: the SHA-256 of each recovered mission file is a literal in the test, and the format ID is the approved UNB-209 map entry for the retired sli007.world-records.v1; needs the terrain fixtures."""
        expected = {
            "Hub2012.builder.mis": "494d5733ee023a9e5b6e12dbd4323c68b1bd2f2a4cc38e289527d40644dd8fec",
            "Volcano_Island.builder.mis": "cf50d3eee5411c8cca00f49f0616d46808ef173d3c3f60f213f909aeed0674d4",
        }
        for name, digest in expected.items():
            path = self.mis / name
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)
            doc = parse_world_records(path)
            self.assertEqual(doc["schema"], "ovu.world-records.v2")
            self.assertGreater(doc["stats"]["objects"], 100)
            schema = json.loads((Path(__file__).resolve().parents[2] / "converters/terrain/schemas/world_object_record.schema.json").read_text())
            required = schema["required"]
            for record in doc["records"]:
                self.assertTrue(set(required).issubset(record))
                self.assertIn(record["disposition"], schema["properties"]["disposition"]["enum"])
                self.assertIn(record["collision_profile"], schema["properties"]["collision_profile"]["enum"])
                self.assertTrue(record["bounds"] is None or isinstance(record["bounds"], dict))
                for field, count in (("position", 3), ("rotation", 4), ("scale", 3)):
                    self.assertEqual(len(record["transform"][field]), count)
                    self.assertTrue(all(isinstance(value, (int, float)) for value in record["transform"][field]))
                self.assertIn("start_line", record["source_span"])
                self.assertIn("end_line", record["source_span"])
                self.assertRegex(record["source_span"]["sha256"], r"^[a-f0-9]{64}$")
            for record in doc["records"]:
                self.assertRegex(record["object_id"], r"^[a-f0-9]{20,64}$")
                self.assertEqual(record["source_hash"], digest)
                self.assertEqual(record["assignments"], record["ordered_assignments"])

    def test_terrain_v5_layer_and_control_accounting(self):
        # Protects: layer count follows the number of named layers (11 and 12 here), not a fixed 8.
        # Truth: Win 2015 TER reader 0x6055c6-0x60574a; the files' name tables hold 11 and 12 non-empty names.
        for name, layers in (("tempNewBuilder_ter_10017.ter", 11), ("tempNewBuilder_ter_10020.ter", 12)):
            ter = decode_ter_v5(self.terrain / name)
            self.assertEqual((ter["size"], len(ter["materials"])), (256, layers))
            self.assertEqual(len(ter["samples"]), 256 * 256)
            self.assertEqual(len(ter["base_material_map"]), 256 * 256)
            self.assertEqual(len(ter["alpha_maps"]), layers * 256 * 256)
            self.assertEqual(ter["control_map_dimensions"], [256, 256])

    def test_two_fresh_runs_for_both_worlds_and_control_readback(self):
        """Protects: terrain conversion is repeatable for both worlds and exports each
        terrain texture as the unmodified source file with a mipmapped Godot import.
        Truth: the recovered mission and terrain files, and the bytes and SHA-256 of
        each source texture they reference."""
        if self.project_root is None:
            self.skipTest("set OVU_CONSUMER_PROJECT_ROOT to the prepared Godot consumer")
        expected_empty = {"Hub2012.builder.mis": (23, 29), "Volcano_Island.builder.mis": (24, 26)}
        expected_grass_witness = {
            "Hub2012.builder.mis": (111, 1, 0x29400000),
            "Volcano_Island.builder.mis": (117, 59, 0x39c00000),
        }
        expected_spawn_height = {
            "Hub2012.builder.mis": (1026.0, 1.655),
            "Volcano_Island.builder.mis": (1035.0, 3.655),
        }
        for name in ("Hub2012.builder.mis", "Volcano_Island.builder.mis"):
            with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
                a = convert_world(self.mis / name, Path(first), archive_root=self.fixture, project_root=self.project_root)
                b = convert_world(self.mis / name, Path(second), archive_root=self.fixture, project_root=self.project_root)
                self.assertEqual(a["artifact_set_sha256"], b["artifact_set_sha256"])
                doc = json.loads(Path(a["records"]).read_text())
                terrain = next(r for r in doc["records"] if r["class"] == "ClientEditTerrainBlock")
                info = terrain["terrain"]["control_map"]
                readback = read_control_map(Path(a["world_dir"]) / info["path"], info["width"], info["height"])
                self.assertEqual(readback["sha256"], info["sha256"])
                self.assertEqual((readback["width"], readback["height"]), (512, 512))
                self.assertEqual(len(readback["values"]), 512 * 512)
                self.assertEqual(terrain["terrain"]["origin_adaptation"]["region_size"], 256)
                self.assertEqual(terrain["terrain"]["origin_adaptation"]["source_grid_origin"], [-1024.0, -1024.0])
                self.assertEqual(terrain["terrain"]["origin_adaptation"]["target_grid_origin"], [-2048.0, 0.0, -2048.0])
                self.assertEqual(terrain["terrain"]["origin_adaptation"]["expected_regions"], [[-1, -1], [0, -1], [-1, 0], [0, 0]])
                self.assertEqual(terrain["terrain"]["height_resource"]["width"], 512)
                self.assertEqual(terrain["terrain"]["height_resource"]["height"], 512)
                gx, gy, gword = expected_grass_witness[name]
                canvas_idx = _source_to_import_row(gy) * 512 + _source_to_import_col(gx)
                self.assertEqual(readback["values"][canvas_idx], gword)
                empty_meta = terrain["terrain"]["empty_squares"]
                exp_entries, exp_squares = expected_empty[name]
                self.assertEqual(empty_meta["count"], exp_entries)
                self.assertEqual(len(empty_meta["decoded_runs"]), exp_entries)
                self.assertEqual(empty_meta["expanded_square_count"], exp_squares)
                for run in empty_meta["decoded_runs"]:
                    self.assertEqual(run["start_offset"], run["entry"] & 0xFFFF)
                    self.assertEqual(run["x"], run["start_offset"] & 0xFF)
                    self.assertEqual(run["y"], (run["start_offset"] >> 8) & 0xFF)
                    self.assertEqual(run["count"], run["entry"] >> 16)
                spawn_rec = next(r for r in doc["records"] if r["properties"].get("PoiURLName") == "spawn_main")
                sx, sy, sz = spawn_rec["source_transform"]["position"]
                tx = int((sx - (-1024.0)) // 8.0)
                ty = int((sy - (-1024.0)) // 8.0)
                h_bytes = (Path(a["world_dir"]) / terrain["terrain"]["height_resource"]["path"]).read_bytes()
                h_val = struct.unpack_from("<f", h_bytes, (_source_to_import_row(ty) * 512 + _source_to_import_col(tx)) * 4)[0]
                exp_h, exp_res = expected_spawn_height[name]
                self.assertAlmostEqual(h_val, exp_h, places=3)
                self.assertAlmostEqual(sz - h_val, exp_res, places=3)
                resource = json.loads((Path(a["world_dir"]) / terrain["terrain"]["resource"]).read_text())
                settings = resource["source_material_settings"]
                self.assertEqual(settings["source_values"]["bumpScale"], 10)
                self.assertEqual(settings["source_values"]["bumpOffset"], 10)
                self.assertEqual(settings["source_values"]["zeroBumpScale"], 5)
                self.assertAlmostEqual(settings["terrain_layer_uv_scale"], 0.03125)
                self.assertEqual(settings["terrain_layer_uv_scale_mapping"]["status"], "binary_verified")
                self.assertAlmostEqual(settings["terrain_layer_uv_scale_mapping"]["uv_scale"], 0.03125)
                self.assertEqual(settings["terrain_layer_uv_scale_mapping"]["squares_per_tile"], 8)
                self.assertEqual(settings["bump_scale_mapping"]["status"], "unresolved")
                texture_refs = [item["texture"] for item in resource["materials"]]
                texture_refs += [resource.get("detail_texture"), resource.get("bump_texture")]
                for texture_ref in texture_refs:
                    if texture_ref and texture_ref.get("exists"):
                        self.assertTrue(texture_ref["import_mipmaps"])
                        texture = Path(a["world_dir"]) / "terrain" / terrain["object_id"] / texture_ref["resource_path"]
                        source_texture = resolve_asset_reference(texture_ref["source_reference"], self.fixture)
                        self.assertIsNotNone(source_texture)
                        self.assertEqual(texture.read_bytes(), source_texture.read_bytes())
                        self.assertEqual(texture_ref["source_sha256"], hashlib.sha256(source_texture.read_bytes()).hexdigest())
                        self.assertEqual(hashlib.sha256(texture.read_bytes()).hexdigest(), texture_ref["sha256"])
                        sidecar = Path(a["world_dir"]) / "terrain" / terrain["object_id"] / texture_ref["import_sidecar"]
                        self.assertIn("mipmaps/generate=true\n", sidecar.read_text())
                        self.assertIn('importer="texture"\n', sidecar.read_text())
                        self.assertIn('type="CompressedTexture2D"\n', sidecar.read_text())
                        self.assertIn(texture.name, sidecar.read_text())
                self.assertEqual(artifact_set_hash(a["world_dir"]), a["artifact_set_sha256"])
                self.assertTrue((Path(a["world_dir"]) / "terrain-world.tscn").is_file())
                # The emitted scene must reference the exported scripts/ runtime,
                # never tools/ (excluded from client exports).
                scene_text = (Path(a["world_dir"]) / "terrain-world.tscn").read_text()
                self.assertIn('path="res://world/rendering/terrain_runtime.gd"', scene_text)
                self.assertNotIn("res://tools/", scene_text)
                # Protects: the script extends OVTerrainRuntime, so the root node must be that class; a Node3D root
                # made the client stop with terrain_source_samples_unavailable (UNB-204, HubDay).
                # Truth: the client's terrain runtime script, line 1 (`extends OVTerrainRuntime`), and the Hub2012 scene that loads online.
                self.assertIn('[node name="TerrainWorld" type="OVTerrainRuntime"]', scene_text)
                manifest = json.loads(Path(a["manifest"]).read_text())
                self.assertEqual(manifest["capabilities"]["control_map"], "terrain3d_uint32_bitcast_rf_readback")

    def test_detail_texture_is_carried_unchanged_with_mipmaps(self):
        """Protects: the mission's detailTexture (ground_hi.jpg in every corpus mission) reaches the converted terrain resource as the
        original file's bytes, 512 x 512, with an import sidecar that keeps the stored bytes (lossless) and generates mipmaps,
        which is what the terrain detail pass samples.
        Truth: the mission text names ~/data/live_assets/textures/terrain/details/ground_hi.jpg; the file's own JPEG header
        (start-of-frame marker) gives 512 x 512 with 3 components; TerrainBlock.detailTexture at +0x33c, loaded mipmapped by the 2015 client."""
        for name in ("Hub2012.builder.mis", "Volcano_Island.builder.mis"):
            mission_text = (self.mis / name).read_text(errors="replace")
            self.assertIn("detailTexture = \"~/data/live_assets/textures/terrain/details/ground_hi.jpg\"", mission_text)
            with tempfile.TemporaryDirectory() as out, tempfile.TemporaryDirectory() as consumer:
                (Path(consumer) / "project.godot").write_text("config_version=5\n")
                (Path(consumer) / "world/rendering").mkdir(parents=True)
                (Path(consumer) / "world/rendering/terrain_runtime.gd").write_text("extends OVTerrainRuntime\n")
                a = convert_world(self.mis / name, Path(out), archive_root=self.fixture, project_root=Path(consumer))
                doc = json.loads(Path(a["records"]).read_text())
                terrain = next(r for r in doc["records"] if r["class"] == "ClientEditTerrainBlock")
                resource = json.loads((Path(a["world_dir"]) / terrain["terrain"]["resource"]).read_text())
                detail = resource["detail_texture"]
                self.assertTrue(detail["exists"])
                self.assertEqual(detail["source_reference"], "~/data/live_assets/textures/terrain/details/ground_hi.jpg")
                terrain_dir = Path(a["world_dir"]) / "terrain" / terrain["object_id"]
                converted = (terrain_dir / detail["resource_path"]).read_bytes()
                self.assertEqual(converted, (self.fixture / "data/live_assets/textures/terrain/details/ground_hi.jpg").read_bytes())
                position = 2
                while converted[position] != 0xFF or converted[position + 1] not in (0xC0, 0xC1, 0xC2):
                    position += 2 + struct.unpack(">H", converted[position + 2:position + 4])[0]
                height, width, components = struct.unpack(">HHB", converted[position + 5:position + 10])
                self.assertEqual((width, height, components), (512, 512, 3))
                sidecar = (terrain_dir / detail["import_sidecar"]).read_text()
                self.assertIn("mipmaps/generate=true\n", sidecar)
                self.assertIn("compress/mode=0\n", sidecar)

    def test_source_footprint_row_inversion_and_explicit_padding_holes(self):
        # A ramp exposes row order and edge replication without relying on
        # either recovered world's particular terrain shape.
        samples = [y * 256 + x for y in range(256) for x in range(256)]
        first, layout = _float_height_map_bytes(samples, 256)
        second, _ = _float_height_map_bytes(samples, 256)
        self.assertEqual(first, second)
        self.assertEqual((layout["width"], layout["height"]), (512, 512))
        self.assertEqual(layout["padding_row_count"], 256)
        self.assertEqual(layout["padding_pixel_count"], 512 * 512 - 256 * 256)
        self.assertEqual(_source_to_import_col(0), 128)
        self.assertEqual(_source_to_import_col(255), 383)
        self.assertEqual(_source_to_import_row(0), 384)
        self.assertEqual(_source_to_import_row(128), 256)
        self.assertEqual(_source_to_import_row(255), 129)
        self.assertEqual(-2048.0 + _source_to_import_col(0) * 8.0, -1024.0)
        self.assertEqual(-2048.0 + _source_to_import_row(0) * 8.0, 1024.0)
        self.assertEqual(-2048.0 + _source_to_import_row(128) * 8.0, 0.0)
        self.assertEqual(struct.unpack_from("<f", first, (_source_to_import_row(0) * 512 + _source_to_import_col(255)) * 4)[0], 255.0 / 32.0)
        # Out-of-footprint padding pixels are explicit Terrain3D holes.
        base = bytes(256 * 256)
        alpha = bytes([255]) * (8 * 256 * 256)
        controls_a, encoding = encode_terrain3d_controls(base, alpha)
        controls_b, _ = encode_terrain3d_controls(base, alpha)
        self.assertEqual(controls_a, controls_b)
        self.assertEqual(encoding["padding_hole_pixels"], 512 * 512 - 256 * 256)
        self.assertEqual(struct.unpack_from("<f", first, 0)[0], 0.0)
        self.assertEqual(struct.unpack_from("<I", controls_a, 0)[0] & (1 << 2), 1 << 2)
        self.assertEqual(struct.unpack_from("<I", controls_a, (385 * 512) * 4)[0] & (1 << 2), 1 << 2)
        self.assertEqual(struct.unpack_from("<I", controls_a, (256 * 512 + 127) * 4)[0] & (1 << 2), 1 << 2)
        self.assertEqual(struct.unpack_from("<I", controls_a, (256 * 512 + 128) * 4)[0] & (1 << 2), 0)
        self.assertEqual(len(controls_a), 512 * 512 * 4)

    def test_missing_texture_and_malformed_input_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "broken.builder.mis"
            source.write_text('new SimGroup(Broken) { position = "0 0 0";', encoding="utf-8")
            self.assertTrue(any(d.get("code") == "unbalanced_braces" for d in parse_world_records(source)["diagnostics"]))
            with self.assertRaises(ValueError):
                convert_world(source, Path(tmp) / "output")

    def test_malformed_transform_is_preserved_and_invalidated(self):
        from converters.terrain.terrain_materials import _canonical_transform
        canonical, original, diagnostics = _canonical_transform({
            "position": [1, 2], "rotation": [0, 0, 0, 1], "scale": [1, 1, 1],
        })
        self.assertEqual(original["position"], [1, 2])
        self.assertFalse(original["valid"])
        self.assertEqual(canonical["position"], [0.0, 0.0, 0.0])
        self.assertTrue(any(d["code"] == "missing_or_malformed_position" for d in diagnostics))

    def test_canonical_transform_follows_world_interface_policy(self):
        from converters.terrain.terrain_materials import _canonical_transform
        canonical, original, diagnostics = _canonical_transform({
            "position": [2, 3, 5], "rotation": [0, 2, 0, 1.25], "scale": [7, 11, 13],
        })
        self.assertEqual(canonical["position"], [2.0, 5.0, -3.0])
        self.assertEqual(canonical["scale"], [7.0, 13.0, 11.0])
        self.assertEqual(canonical["rotation"][:3], [0.0, 0.0, -1.0])
        self.assertAlmostEqual(canonical["rotation"][3], -0.02181661564992912)
        self.assertEqual(original["rotation"], [0, 2, 0, 1.25])
        self.assertTrue(original["valid"])
        self.assertEqual(diagnostics, [])

    def test_canonical_rotation_equals_conjugated_torque_matrix(self):
        """Godot basis must equal M*R_torque*M^T for the recovered Torque path.

        R_torque follows onverse.bin exactly: TypeMatrixRotation (0x8316bc0)
        scales degrees by 0.017453294, AngAxisF->QuatF (0x8313df0) uses
        +sin(t/2)*axis and cos(t/2), and m_quatF_set_matrixF (0x8310820)
        writes row-major column-vector entries with m[1]=xy+wz, m[4]=xy-wz.
        """
        from converters.terrain.terrain_materials import _canonical_transform

        def torque_matrix(ax, ay, az, deg):
            n = math.sqrt(ax * ax + ay * ay + az * az)
            ax, ay, az = ax / n, ay / n, az / n
            half = deg * 0.017453294 * 0.5
            s = math.sin(half)
            x, y, z, w = ax * s, ay * s, az * s, math.cos(half)
            xs, ys, zs = 2 * x, 2 * y, 2 * z
            wx, wy, wz = w * xs, w * ys, w * zs
            xx, xy, xz = x * xs, x * ys, x * zs
            yy, yz, zz = y * ys, y * zs, z * zs
            return [[1 - (yy + zz), xy + wz, xz - wy],
                    [xy - wz, 1 - (xx + zz), yz + wx],
                    [xz + wy, yz - wx, 1 - (xx + yy)]]

        def godot_basis(axis, angle):
            x, y, z = axis
            c, s = math.cos(angle), math.sin(angle)
            t = 1 - c
            return [[c + x * x * t, x * y * t - z * s, x * z * t + y * s],
                    [y * x * t + z * s, c + y * y * t, y * z * t - x * s],
                    [z * x * t - y * s, z * y * t + x * s, c + z * z * t]]

        m = [[1, 0, 0], [0, 0, 1], [0, -1, 0]]
        mul = lambda a, b: [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
        mt = [list(row) for row in zip(*m)]
        for rotation in ([0, 0, 1, 90], [0, 0, 1, 179.47362], [0, 0, 1, 45.836609], [1, 0, 0, 30],
                         [0, 1, 0, -60], [0.3, -0.5, 0.8, 37], [-1, 2, 0.5, 250]):
            canonical, _, diagnostics = _canonical_transform({"position": [0, 0, 0], "rotation": rotation, "scale": [1, 1, 1]})
            self.assertEqual(diagnostics, [])
            expected = mul(mul(m, torque_matrix(*rotation)), mt)
            actual = godot_basis(canonical["rotation"][:3], canonical["rotation"][3])
            for i in range(3):
                for j in range(3):
                    self.assertAlmostEqual(actual[i][j], expected[i][j], places=6, msg=str(rotation))
        # A positive Torque yaw about +Z turns Torque +X toward Torque -Y.
        r = torque_matrix(0, 0, 1, 90)
        self.assertAlmostEqual(r[1][0], -1.0, places=6)

    def test_missing_terrain_texture_fails_closed(self):
        from converters.terrain.terrain_materials import _terrain_resource
        doc = parse_world_records(self.mis / "Volcano_Island.builder.mis")
        record = next(r for r in doc["records"] if r["class"] == "ClientEditTerrainBlock")
        terrain_path = self.terrain / "tempNewBuilder_ter_10020.ter"
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "required recovered terrain textures are missing"):
                _terrain_resource(record, terrain_path, Path(tmp) / "empty_fixture", Path(tmp) / "out")


if __name__ == "__main__":
    unittest.main()
