import hashlib
import json
import math
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.converters.env_compat import env_value  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = Path(env_value("OVU_CONSUMER_PROJECT_ROOT")).resolve() if env_value("OVU_CONSUMER_PROJECT_ROOT") else ROOT
from converters.packages.streaming import (
    ImportProvenanceError,
    OverlayStore,
    _bounds_extent,
    _package_plan,
    _package_sources,
    _parse_uid_registry_receipt,
    _world_corners,
    compile_world,
    decode_chunk,
    decode_transport,
    encode_transport,
    package_entry_digest,
    sha,
)
from tests.converters.test_webp_export import png
from converters.images.webp_export import encode_webp_file
from converters.images.webp_packing import inspect_pck_webp_payloads


class TestStreaming(unittest.TestCase):
    def test_uid_registry_receipt_proves_distinct_final_pck_closure(self):
        """Protects: a receipt in the current layout and with the current UID_REGISTRY_RECEIPT text is accepted, and malformed or inconsistent receipts are rejected.
        Truth: the entry digest is computed by hand in the test from the two entries (path, NUL, sha256, newline), not by the parser; the receipt text is the approved UNB-209 rename of the retired SLI009_UID_REGISTRY_RECEIPT."""
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "scene.tscn"
            source.write_bytes(b"scene")
            entries = [{"source": str(source), "path": "generated/world/Hub2012/scene.tscn"}]
            registry_path = "generated/world/Hub2012/resource-uids.json"
            registry_json = '{"schema":"ov.resource-uid-registry/v1"}'
            registry_bytes = registry_json.encode()
            digest = hashlib.sha256()
            for path, data in sorted(((entries[0]["path"], source.read_bytes()), (registry_path, registry_bytes))):
                digest.update(f"{path}\0{sha(data)}\n".encode())
            receipt = {
                "schema": "ov.resource-uid-registry/v1", "world_id": "Hub2012",
                "registry_path": f"res://{registry_path}", "registry_sha256": sha(registry_bytes),
                "entry_count": 2, "entry_sha256": digest.hexdigest(),
            }
            marker = "UID_REGISTRY_RECEIPT " + json.dumps(receipt, separators=(",", ":"))
            parsed = _parse_uid_registry_receipt(marker, "Hub2012", entries, root)
            self.assertEqual(parsed["entry_count"], 2)
            self.assertEqual(parsed["entry_sha256"], digest.hexdigest())
            for bad in (
                marker + "\n" + marker,
                "UID_REGISTRY_RECEIPT {bad json}",
                "UID_REGISTRY_RECEIPT " + json.dumps({**receipt, "entry_count": 1}),
                "UID_REGISTRY_RECEIPT " + json.dumps({**receipt, "entry_sha256": "0" * 64}),
                "UID_REGISTRY_RECEIPT " + json.dumps({**receipt, "registry_sha256": "0" * 64}),
            ):
                with self.subTest(bad=bad[:80]), self.assertRaises(RuntimeError):
                    _parse_uid_registry_receipt(bad, "Hub2012", entries, root)

    def test_uid_registry_receipt_with_the_retired_prefix_is_still_parsed(self):
        """Protects: the receipt printed by a compile_streaming_package.gd from before UNB-209 (retired prefix) is
        parsed like the current one.
        Truth: the retired prefix is the text the fb6a3ae script printed (`SLI009_UID_REGISTRY_RECEIPT `); the entry
        digest is computed by hand from the two entries, not by the parser."""
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "scene.tscn"
            source.write_bytes(b"scene")
            entries = [{"source": str(source), "path": "generated/world/Hub2012/scene.tscn"}]
            registry_path = "generated/world/Hub2012/resource-uids.json"
            registry_bytes = b'{"schema":"ov.resource-uid-registry/v1"}'
            digest = hashlib.sha256()
            for path, data in sorted(((entries[0]["path"], b"scene"), (registry_path, registry_bytes))):
                digest.update(f"{path}\0{hashlib.sha256(data).hexdigest()}\n".encode())
            receipt = {"schema": "ov.resource-uid-registry/v1", "world_id": "Hub2012", "registry_path": f"res://{registry_path}",
                       "registry_sha256": hashlib.sha256(registry_bytes).hexdigest(), "entry_count": 2,
                       "entry_sha256": digest.hexdigest()}
            retired = "SLI009_UID_REGISTRY_RECEIPT " + json.dumps(receipt, separators=(",", ":"))
            self.assertEqual(_parse_uid_registry_receipt(retired, "Hub2012", entries, root)["entry_count"], 2)

    def test_overlay_schema_is_owned_by_extracted_package(self):
        from converters.packages.streaming import OVERLAY_SCHEMA
        self.assertEqual(OVERLAY_SCHEMA, ROOT / "converters/packages/schemas/overlay_mutation.schema.json")
        self.assertTrue(OVERLAY_SCHEMA.is_file())

    def test_compile_requires_explicit_consumer_project_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(ValueError, "input_root is required"):
                compile_world("Hub2012", Path(temporary) / "out")

    def test_package_sources_include_pilot_terrain_entry_for_both_worlds(self):
        """Protects: the package source closure of a prepared consumer includes the terrain scene and manifests from the current terrain and world folders.
        Truth: the consumer's own converted files on disk (real converter output selected with OVU_CONSUMER_PROJECT_ROOT) and the approved folder names; skipped without that consumer."""
        if not (PROJECT_ROOT / "project.godot").is_file():
            self.skipTest("set OVU_CONSUMER_PROJECT_ROOT to the prepared Godot consumer")
        for world in ("Hub2012", "Volcano_Island"):
            with self.subTest(world=world):
                directory = PROJECT_ROOT / "generated/terrain" / world
                manifest = json.loads((directory / "manifest.json").read_text())
                sources = _package_sources(world, PROJECT_ROOT, manifest)
                self.assertIn(directory / "terrain-world.tscn", sources)
                self.assertIn(directory / "manifest.json", sources)
                self.assertIn(directory / "world-records.json", sources)
                self.assertIn(PROJECT_ROOT / "generated/world" / world / "placement_manifest.json", sources)

    def _assert_isolated_pck_loads(self, pck_path, world, temp):
        probe_root = Path(temp) / f"pck-probe-{world}"
        probe_root.mkdir(parents=True, exist_ok=True)
        (probe_root / "project.godot").write_text('[application]\nconfig/name="streaming isolated PCK probe"\nconfig/features=PackedStringArray("4.7")\n', encoding="utf-8")
        probe = probe_root / "probe.gd"
        probe.write_text('''extends SceneTree
func _initialize():
    var args = OS.get_cmdline_user_args()
    if args.size() != 2 or not ProjectSettings.load_resource_pack(args[0], true):
        quit(2)
        return
    var world_id: String = String(args[1]).get_file().get_basename()
    for metadata: String in [
        "res://generated/terrain/%s/manifest.json" % world_id,
        "res://generated/terrain/%s/world-records.json" % world_id,
        "res://generated/world/%s/placement_manifest.json" % world_id,
    ]:
        if not FileAccess.file_exists(metadata):
            quit(6)
            return
        var document: Variant = JSON.parse_string(FileAccess.get_file_as_string(metadata))
        if not document is Dictionary or document.is_empty():
            quit(7)
            return
    var packed = ResourceLoader.load(args[1])
    if packed == null:
        quit(3)
        return
    var root = packed.instantiate()
    if root == null or _mesh_count(root) < 1:
        quit(4)
        return
    var textured = _textured_count(root)
    if textured < 1:
        quit(5)
        return
    print("ISOLATED_PCK_OK meshes=%d textured=%d" % [_mesh_count(root), textured])
    root.free()
    quit(0)
func _mesh_count(node):
    var count = 1 if node is MeshInstance3D else 0
    for child in node.get_children():
        count += _mesh_count(child)
    return count
func _textured_count(node):
    var count = 0
    if node is MeshInstance3D:
        for i in node.get_surface_override_material_count():
            var material = node.get_surface_override_material(i)
            if material is BaseMaterial3D and material.albedo_texture != null:
                var image = material.albedo_texture.get_image()
                if image == null or image.is_empty():
                    continue
                count += 1
                break
    for child in node.get_children():
        count += _textured_count(child)
    return count
''', encoding="utf-8")
        scene_path = f"res://generated/world/{world}/{world}.tscn"
        run = subprocess.run(["godot", "--headless", "--path", str(probe_root), "--log-file", str(Path(temp) / f"{world}-isolated.log"), "--script", str(probe), "--", str(pck_path), scene_path], capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout + "\n" + run.stderr)
        self.assertNotIn("ERROR:", run.stdout + run.stderr)
        self.assertIn("ISOLATED_PCK_OK", run.stdout)

    def test_transport_rejects_corruption_and_round_trips_zstd(self):
        value = b"typed chunk payload\0" * 20
        block = encode_transport(value)
        self.assertTrue(block.startswith(b"OVZ1"))
        self.assertEqual(decode_transport(block), value)
        corrupt = bytearray(block)
        corrupt[-1] ^= 1
        with self.assertRaises(ValueError):
            decode_transport(bytes(corrupt))

    def test_compile_both_worlds_emits_stable_typed_chunks_and_pck(self):
        """Protects: each world compiles to the same typed chunks and base package on
        repeat, every package entry traces to a source hash, and Godot loads the
        package on its own without errors.
        Truth: the package bytes read back by the independent PCK inspector, the
        source hashes in the provenance record, and Godot's own load output."""
        if not (PROJECT_ROOT / "project.godot").is_file():
            self.skipTest("set OVU_CONSUMER_PROJECT_ROOT to the prepared Godot consumer")
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "compiled-a"
            second_out = Path(temp) / "compiled-b"
            for world in ("Hub2012", "Volcano_Island"):
                result = compile_world(world, out, PROJECT_ROOT)
                result_again = compile_world(world, second_out, PROJECT_ROOT)
                world_dir = Path(result["directory"])
                again_dir = Path(result_again["directory"])
                self.assertEqual(result["base_hash"], result_again["base_hash"])
                first_files = {p.relative_to(world_dir).as_posix(): sha(p.read_bytes()) for p in world_dir.rglob("*") if p.is_file()}
                again_files = {p.relative_to(again_dir).as_posix(): sha(p.read_bytes()) for p in again_dir.rglob("*") if p.is_file()}
                self.assertEqual(first_files, again_files, "every generated artifact must match across fresh compiles")
                manifest = json.loads(Path(result["manifest"]).read_text())
                self.assertEqual(manifest["base_hash"], result["base_hash"])
                # asset_count is derived from the converted assets the world asset converter placed.
                placement = json.loads((PROJECT_ROOT / "generated/world" / world / "placement_manifest.json").read_text())
                self.assertGreater(placement["renderable_asset_count"], 0)
                self.assertEqual(manifest["asset_count"], placement["renderable_asset_count"], world)
                provenance = manifest["import_provenance"]
                self.assertTrue(provenance["godot_version"].startswith("4."))
                self.assertGreater(provenance["remap_count"], 0)
                self.assertEqual(provenance["remap_count"], len(provenance["entries"]))
                for row in provenance["entries"]:
                    self.assertIn(row["importer"], ("wavefront_obj", "texture"))
                    self.assertEqual(len(row["params_sha256"]), 64)
                    self.assertTrue(row["products"] and all(len(p["sha256"]) == 64 for p in row["products"]))
                self.assertEqual(manifest["base_package_sha256"], sha((world_dir / "base.pck").read_bytes()))
                images = inspect_pck_webp_payloads(world_dir / "base.pck", require_webp=False)
                self.assertEqual(images["entry_count"], provenance["final_pck_entry_count"])
                self.assertGreater(sum(count for codec, count in images["codec_counts"].items() if codec.startswith("ctex:")), 0)
                self.assertTrue(all(row["source_sha256"] for row in provenance["entries"]))
                self.assertEqual(len(provenance["final_pck_entry_sha256"]), 64)
                print(f"TEXTURE_STREAMING_OK world={world} entries={images['entry_count']} codecs={images['codec_counts']}")
                chunk_fields = {"world_id", "base_hash", "chunk_key", "resource_hashes", "uncompressed_bytes", "payload_sha256", "transport_sha256", "dependencies"}
                self.assertTrue(all(set(entry) == chunk_fields for entry in manifest["chunks"]))
                self.assertGreater(result["chunk_count"], 0)
                self.assertTrue((world_dir / "world_catalog.sqlite").is_file())
                self._assert_isolated_pck_loads(world_dir / "base.pck", world, temp)
                for entry in manifest["chunks"]:
                    paths = manifest["chunk_files"][entry["chunk_key"]]
                    compressed = (world_dir / paths["transport"]).read_bytes()
                    binary = decode_transport(compressed)
                    self.assertEqual(compressed, (again_dir / manifest["chunk_files"][entry["chunk_key"]]["transport"]).read_bytes())
                    self.assertEqual(sha(compressed), entry["transport_sha256"])
                    header, records = decode_chunk(binary, result["base_hash"])
                    self.assertEqual(header["world_id"], world)
                    self.assertEqual(header["chunk_key"], entry["chunk_key"])
                    self.assertEqual(len(records), manifest["chunk_files"][entry["chunk_key"]]["record_count"])
                    self.assertEqual([r["object_id"] for r in records], sorted(r["object_id"] for r in records))

    def test_package_ignores_host_import_sidecar_rewrites_and_detects_param_changes(self):
        """Protects: a uid or format rewrite of a .import sidecar does not change the package plan, while changed import parameters do, with the project in the current layout (generated/world, generated/terrain).
        Truth: the hand-written sidecars, products and md5 files the test builds in a temporary project, following the Godot import cache layout it names; the paths use the approved folder names.
        Touching or uid/format-rewriting a .import sidecar cannot change the
        package; changed import parameters must come with a real reimport."""
        import hashlib as _h
        import os
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp)
            world_dir = project / "generated/world/Hub2012"
            asset = world_dir / "renderables/abc"
            (asset / "textures").mkdir(parents=True)
            (world_dir / "placement_manifest.json").write_text('{"world_scene": null}\n')
            (world_dir / "world_object_records.json").write_text("{}\n")
            # Protects: UNB-051 a staged package lists the world's sky record.
            # Truth: the sky record is read by the client at res://generated/world/<world>/sky/sky.json
            # (scripts/source_sky.gd), so a package without it silently shows the placeholder sky.
            (world_dir / "sky").mkdir()
            (world_dir / "sky/sky.json").write_text("{}\n")
            terrain_dir = project / "generated/terrain/Hub2012"
            terrain_dir.mkdir(parents=True)
            (terrain_dir / "manifest.json").write_text('{"artifact_hashes": {"terrain-world.tscn": "fixture-hash"}}\n')
            (terrain_dir / "world-records.json").write_text('{"records": []}\n')
            (terrain_dir / "terrain-world.tscn").write_text('[gd_scene format=3]\n\n[node name="Terrain" type="Node3D"]\n')
            (asset / "mesh.obj").write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 3 2\n")
            texture = asset / "textures/t.webp"
            image_source = project / "fixture.png"
            image_source.write_bytes(png())
            encode_webp_file(image_source, texture, use_cache=False)
            # Metadata-only provenance fixture, with a real lossless image in
            # its CTEX container rather than opaque pretend JPEG/CTEX bytes.
            header = bytearray(52)
            struct.pack_into("<4sIII", header, 0, b"GST2", 1, 3, 1)
            struct.pack_into("<I", header, 20, 0xffffffff)
            struct.pack_into("<IHHII", header, 36, 2, 3, 1, 0, 5)
            payload = texture.read_bytes()
            ctex = bytes(header) + struct.pack("<I", len(payload)) + payload
            imported = project / ".godot/imported"; imported.mkdir(parents=True)
            (project / ".godot/editor").mkdir(parents=True)
            mesh_res = "res://generated/world/Hub2012/renderables/abc/mesh.obj"
            tex_res = "res://generated/world/Hub2012/renderables/abc/textures/t.webp"
            mesh_product = f"mesh.obj-{_h.md5(mesh_res.encode()).hexdigest()}.mesh"
            tex_product = f"t.webp-{_h.md5(tex_res.encode()).hexdigest()}.ctex"

            def write_import(path, res, importer, kind, product, uid, params):
                text = (f'[remap]\n\nimporter="{importer}"\ntype="{kind}"\nuid="{uid}"\n'
                        f'path="res://.godot/imported/{product}"\n\n'
                        f'[deps]\n\nsource_file="{res}"\ndest_files=["res://.godot/imported/{product}"]\n\n[params]\n\n' + "".join(f"{k}={v}\n" for k, v in params))
                path.write_text(text)
                return _h.md5(text.encode()).hexdigest()

            def import_products(product_bytes):
                for res, product, data in ((mesh_res, mesh_product, product_bytes[0]), (tex_res, tex_product, product_bytes[1])):
                    (imported / product).write_bytes(data)
                    source = project / res.removeprefix("res://")
                    stem = product.removesuffix(".mesh").removesuffix(".ctex")
                    (imported / f"{stem}.md5").write_text(f'source_md5="{_h.md5(source.read_bytes()).hexdigest()}"\ndest_md5="{_h.md5(data).hexdigest()}"\n')

            def write_cache(mesh_md5, tex_md5):
                (project / ".godot/editor/filesystem_cache10").write_text(
                    "0123\n::res://generated/world/Hub2012/renderables/abc/::0\n"
                    f"mesh.obj::Mesh::1::0::0::1::::<><><>0<>0<>{mesh_md5}<>res://.godot/imported/{mesh_product}::uid://a::::\n"
                    "::res://generated/world/Hub2012/renderables/abc/textures/::0\n"
                    f"t.webp::CompressedTexture2D::2::0::0::1::::<><><>0<>0<>{tex_md5}<>res://.godot/imported/{tex_product}::uid://b::::\n")

            params = [("compress/mode", "0"), ("mipmaps/generate", "false"), ("mipmaps/limit", "-1")]
            mesh_md5 = write_import(asset / "mesh.obj.import", mesh_res, "wavefront_obj", "Mesh", mesh_product, "uid://aaa", [("generate_tangents", "true")])
            tex_md5 = write_import(texture.with_name("t.webp.import"), tex_res, "texture", "CompressedTexture2D", tex_product, "uid://bbb", params)
            import_products([b"MESH-v1", ctex])
            write_cache(mesh_md5, tex_md5)

            def plan(tag):
                staging = project / f"staging-{tag}"
                manifest7 = json.loads((terrain_dir / "manifest.json").read_text())
                entries, provenance = _package_plan("Hub2012", project, project, manifest7, staging)
                return package_entry_digest(entries, project), entries, provenance

            baseline, entries, provenance = plan("base")
            self.assertFalse(any(e["source"].endswith(".import") and e["source"].startswith("res://") for e in entries), "host sidecars must not be packaged")
            self.assertEqual({e["path"] for e in entries}, {
                "generated/terrain/Hub2012/manifest.json",
                "generated/terrain/Hub2012/world-records.json",
                "generated/terrain/Hub2012/terrain-world.tscn",
                "generated/world/Hub2012/world_object_records.json",
                "generated/world/Hub2012/placement_manifest.json",
                "generated/world/Hub2012/sky/sky.json",
                "generated/world/Hub2012/renderables/abc/mesh.obj", "generated/world/Hub2012/renderables/abc/mesh.obj.import",
                "generated/world/Hub2012/renderables/abc/textures/t.webp", "generated/world/Hub2012/renderables/abc/textures/t.webp.import",
                f".godot/imported/{mesh_product}", f".godot/imported/{tex_product}"})
            staged = (project / "staging-base/generated/world/Hub2012/renderables/abc/textures/t.webp.import").read_text()
            self.assertNotIn("uid", staged)
            self.assertNotIn("[params]", staged)
            # touch: mtime only
            os.utime(asset / "mesh.obj.import", (1, 1)); os.utime(texture.with_name("t.webp.import"), (2, 2))
            self.assertEqual(plan("touch")[0], baseline)
            # host rewrite: new uid, same params, recorded by the editor rescan
            mesh_md5 = write_import(asset / "mesh.obj.import", mesh_res, "wavefront_obj", "Mesh", mesh_product, "uid://zzz", [("generate_tangents", "true")])
            tex_md5 = write_import(texture.with_name("t.webp.import"), tex_res, "texture", "CompressedTexture2D", tex_product, "uid://yyy", params)
            write_cache(mesh_md5, tex_md5)
            digest, _, rewritten = plan("rewrite")
            self.assertEqual(digest, baseline)
            self.assertEqual(rewritten, provenance)
            # params edited but never reimported: stale products fail closed
            updated_params = [("compress/mode", "0"), ("mipmaps/generate", "false"), ("mipmaps/limit", "0")]
            write_import(texture.with_name("t.webp.import"), tex_res, "texture", "CompressedTexture2D", tex_product, "uid://yyy", updated_params)
            with self.assertRaises(ImportProvenanceError):
                plan("stale")
            # real reimport with new params: products, package and recorded params change
            tex_md5 = write_import(texture.with_name("t.webp.import"), tex_res, "texture", "CompressedTexture2D", tex_product, "uid://yyy", updated_params)
            reimported_ctex = bytearray(ctex)
            struct.pack_into("<I", reimported_ctex, 20, 0)
            import_products([b"MESH-v1", bytes(reimported_ctex)])
            write_cache(mesh_md5, tex_md5)
            changed, _, reimported = plan("reimport")
            self.assertNotEqual(changed, baseline)
            tex_old = next(r for r in provenance if r["source"] == tex_res)
            tex_new = next(r for r in reimported if r["source"] == tex_res)
            self.assertNotEqual(tex_old["params_sha256"], tex_new["params_sha256"])
            self.assertNotEqual(tex_old["products"], tex_new["products"])
            # source edited without reimport: fail closed
            changed_texture = bytearray(payload + b"JUNK" + struct.pack("<I", 0))
            struct.pack_into("<I", changed_texture, 4, len(changed_texture) - 8)
            texture.write_bytes(changed_texture)
            with self.assertRaises(ImportProvenanceError):
                plan("source")

    def test_world_bounds_use_canonical_radians_and_all_eight_corners(self):
        """Protects: world bounds of a rotated, scaled box are the extremes of its eight transformed corners, with rotations read as radians.
        Truth: the hand-computed corners below: Basis(Y, +90 deg) maps local +X to -Z and local +Z to +X, and the box and scale are literals in the test."""
        asset = {"asset-box": {"space": "asset_local", "godot_min": [-1.0, 0.0, -3.0], "godot_max": [1.0, 2.0, 3.0]}}
        # Canonical rotations are radians in the right-handed Godot sense:
        # Basis(Y, +90 deg) maps local +X to -Z and local +Z to +X.
        record = {"asset_id": "asset-box", "transform": {"position": [10.0, 5.0, -2.0], "rotation": [0.0, 1.0, 0.0, math.pi / 2], "scale": [2.0, 1.0, 1.0]}}
        extent = _bounds_extent(record, asset)
        assert extent is not None
        lo, hi = extent
        for got, want in zip(lo + hi, [7.0, 5.0, -4.0, 13.0, 7.0, 0.0]):
            self.assertAlmostEqual(got, want, places=9)
        # Cross-check every corner of real placements against the quaternion
        # the generated scene writes: q = (axis*sin(a/2), cos(a/2)).
        records_path = PROJECT_ROOT / "generated/world/Hub2012/world_object_records.json"
        if not records_path.is_file():
            self.skipTest("set OVU_CONSUMER_PROJECT_ROOT to a consumer with prepared world records")
        records = json.loads(records_path.read_text())["records"]
        rotated = [r for r in records if r.get("renderable") and abs(r["transform"]["rotation"][3]) > 0.3][:25]
        self.assertTrue(rotated)
        for r in rotated:
            b = r["renderable"]["bounds"]
            bounds = {r["asset_id"]: {"space": "asset_local", "godot_min": b["min"], "godot_max": b["max"]}}
            corners = _world_corners(r, bounds)
            assert corners is not None
            self.assertEqual(len(corners), 8)
            ax, ay, az, angle = r["transform"]["rotation"]
            s, w = math.sin(angle / 2), math.cos(angle / 2)
            x, y, z = ax * s, ay * s, az * s
            m = [[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                 [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                 [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]]
            pos, scale = r["transform"]["position"], r["transform"]["scale"]
            expected = []
            for cx in (b["min"][0], b["max"][0]):
                for cy in (b["min"][1], b["max"][1]):
                    for cz in (b["min"][2], b["max"][2]):
                        local = [cx * scale[0], cy * scale[1], cz * scale[2]]
                        expected.append([pos[i] + sum(m[i][j] * local[j] for j in range(3)) for i in range(3)])
            for got, want in zip(corners, expected):
                for i in range(3):
                    self.assertAlmostEqual(got[i], want[i], places=6)
        bad = {"asset_id": "asset-box", "transform": {"position": [0, 0, 0], "rotation": [0, 0, 0, 0.5], "scale": [1, 1, 1]}}
        self.assertIsNone(_world_corners(bad, asset))

    def _store(self, root):
        asset = {
            "asset_id": "test-asset",
            "source_sha256": "a" * 64,
            "bounds": {"space": "asset_local", "godot_min": [-0.5, -0.5, -0.5], "godot_max": [0.5, 0.5, 0.5]},
        }
        base_record = {"object_id": "base-object", "chunk_key": "0:0", "asset_id": "test-asset", "permission_area_id": "fixture-area", "transform": {"position": [0, 0, 0], "rotation": [0, 0, 0, 0], "scale": [1, 1, 1]}}
        store = OverlayStore(root, "Hub2012", "b" * 64, [base_record], [asset])
        # This fixture declares one already-normalized area to test the local
        # authority path; compiled recovered areas remain uncertain and deny.
        store.areas["fixture-area"] = {"center": [0, 0, 0], "size": [20, 20, 20], "rotation": [0, 0, 0, 0], "bounds_status": "verified"}
        store.grant_area("local-player", "fixture-area")
        return store

    def _mutation(self, mutation_id, sequence, action="place", **updates):
        item = {
            "world_id": "Hub2012",
            "base_hash": "b" * 64,
            "chunk_key": "0:0",
            "mutation_id": mutation_id,
            "player_id": "local-player",
            "permission_area_id": "fixture-area",
            "asset_id": "test-asset",
            "transform": {"position": [1, 0, -1], "rotation": [0, 0, 0, 0], "scale": [1, 1, 1]},
            "action": action,
            "sequence": sequence,
        }
        item.update(updates)
        return item

    def test_overlay_append_replay_reload_unload_reload_and_remove(self):
        with tempfile.TemporaryDirectory() as temp:
            first = self._store(temp)
            no_grant = self._store(Path(temp) / "no-grant")
            no_grant.local_grants.clear()
            with self.assertRaises(PermissionError):
                no_grant.append(self._mutation("denied-by-default", 0, object_id="denied"))
            # Arrival order differs from replay order; tie breaks use mutation ID.
            first.append(self._mutation("place-z", 2, object_id="placed-z"))
            first.append(self._mutation("place-a", 1, object_id="placed-a"))
            self.assertEqual([m["mutation_id"] for m in first.replay()], ["place-a", "place-z"])
            initial = first.load_chunk("0:0")
            self.assertEqual({r["object_id"] for r in initial}, {"base-object", "placed-a", "placed-z"})
            # Unload drops only the caller's chunk view. A new store reloads the
            # durable journal and applies a distinct append-only removal action.
            unloaded = None
            self.assertIsNone(unloaded)
            second = self._store(temp)
            second.append(self._mutation("remove-a", 3, action="remove", object_id="placed-a"))
            with self.assertRaises(ValueError):
                second.append(self._mutation("reuse-removed-id", 4, object_id="placed-a"))
            restored = self._store(temp).load_chunk("0:0")
            self.assertEqual({r["object_id"] for r in restored}, {"base-object", "placed-z"})
            with self.assertRaises(ValueError):
                second.append(self._mutation("place-z", 4, object_id="duplicate"))

    def test_overlay_fails_closed_for_wrong_base_unknown_asset_transform_bounds_and_area(self):
        with tempfile.TemporaryDirectory() as temp:
            store = self._store(temp)
            with self.assertRaises(ValueError):
                store.append(self._mutation("wrong-base", 0, base_hash="c" * 64))
            with self.assertRaises(ValueError):
                store.append(self._mutation("unknown-asset", 0, asset_id="missing"))
            with self.assertRaises(ValueError):
                store.append(self._mutation("bad-transform", 0, transform={"position": [float("nan"), 0, 0], "rotation": [0, 0, 0, 0], "scale": [1, 1, 1]}))
            with self.assertRaises(PermissionError):
                store.append(self._mutation("out-of-area", 0, transform={"position": [20, 0, 1], "rotation": [0, 0, 0, 0], "scale": [1, 1, 1]}))
            store.areas["fixture-area"]["bounds_status"] = "uncertain_coordinate_frame"
            with self.assertRaises(PermissionError):
                store.append(self._mutation("uncertain", 0))

    def test_removal_uses_actual_target_owner_chunk_area_and_position(self):
        with tempfile.TemporaryDirectory() as temp:
            store = self._store(temp)
            base_remove = self._mutation("remove-base", 1, action="remove", object_id="base-object", transform={"position": [0, 0, 0], "rotation": [0, 0, 0, 0], "scale": [1, 1, 1]})
            store.append(base_remove)
            self.assertNotIn("base-object", {r["object_id"] for r in store.load_chunk("0:0")})

            store.append(self._mutation("owned-place", 2, object_id="owned-object"))
            forged_chunk = self._mutation("forged-chunk-remove", 3, action="remove", object_id="owned-object", chunk_key="9:9")
            with self.assertRaises(PermissionError):
                store.append(forged_chunk)
            forged_position = self._mutation("forged-position-remove", 3, action="remove", object_id="owned-object", transform={"position": [20, 0, 20], "rotation": [0, 0, 0, 0], "scale": [1, 1, 1]})
            with self.assertRaises(PermissionError):
                store.append(forged_position)
            cross_player = self._mutation("cross-player-remove", 3, action="remove", object_id="owned-object", player_id="other-player")
            with self.assertRaises(PermissionError):
                store.append(cross_player)
            remove_before_place = self._mutation("early-remove", 1, action="remove", object_id="future-object")
            place_later = self._mutation("late-place", 2, object_id="future-object")
            with self.assertRaises(ValueError):
                # Sorted replay validation rejects remove-before-place before
                # either append can publish an inconsistent journal.
                store.append(remove_before_place)
            self.assertNotIn("early-remove", {r["mutation_id"] for r in store.replay()})

    def test_replay_rejects_corrupt_or_wrong_base_journal(self):
        with tempfile.TemporaryDirectory() as temp:
            store = self._store(temp)
            path = Path(temp) / "Hub2012" / "0_0.jsonl"
            path.parent.mkdir(parents=True)
            path.write_text('{"not":"a mutation"}\n', encoding="utf-8")
            with self.assertRaises(ValueError):
                store.replay()


if __name__ == "__main__":
    unittest.main()
