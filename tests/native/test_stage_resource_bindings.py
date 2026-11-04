"""Tests for explicitly pinned native script and scene staging."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

MODULE_PATH = Path(__file__).resolve().parents[2] / "tools/native/stage_resource_bindings.py"
SPEC = importlib.util.spec_from_file_location("stage_resource_bindings", MODULE_PATH)
assert SPEC and SPEC.loader
stage_module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(stage_module)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class NativeResourceStagingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        self.output = self.root / "stage"
        self.profile_path = self.root / "profile.json"
        self.uv_path = "scripts/source_liquids/dts_uv_animation.gd"
        self.terrain_path = "scripts/sli007_terrain_runtime.gd"
        self.uv_scene = "generated/sli008/Hub2012/Hub2012.tscn"
        self.terrain_scene = "generated/sli007/Hub2012/terrain-world.tscn"
        self.uv_script_bytes = (
            b"extends MeshInstance3D\n\nfunc _ready():\n"
            b'\tget_parent().set_meta("legacy_mutation", true)\n'
        )
        self.terrain_script_bytes = b"extends Node3D\n\nfunc _ready():\n\tpass\n"
        self.scene_bytes = (
            b'[gd_scene format=3]\n'
            b'[ext_resource type="Script" path="res://scripts/source_liquids/dts_uv_animation.gd" id="uv"]\n'
            b'[ext_resource type="Script" path="res://scripts/unrelated.gd" id="other"]\n'
            b'[node name="Root" type="Node3D"]\n'
            b'[node name="UV1" type="MeshInstance3D" parent="."]\n'
            b'script = ExtResource("uv")\n'
            b'[node name="Unrelated" type="MeshInstance3D" parent="."]\n'
            b'script = ExtResource("other")\n'
            b'[node name="UV2" type="MeshInstance3D" parent="."]\n'
            b'script = ExtResource("uv")\n'
        )
        self.terrain_scene_bytes = (
            b'[gd_scene format=3]\n'
            b'[ext_resource type="Script" path="res://scripts/sli007_terrain_runtime.gd" id="terrain"]\n'
            b'[node name="TerrainWorld" type="Node3D"]\n'
            b'script = ExtResource("terrain")\n'
            b'[node name="Child" type="Node3D" parent="."]\n'
        )
        self._write(self.uv_path, self.uv_script_bytes)
        self._write(self.terrain_path, self.terrain_script_bytes)
        self._write(self.uv_scene, self.scene_bytes)
        self._write(self.terrain_scene, self.terrain_scene_bytes)
        self.profile = {
            "schema": stage_module.PROFILE_SCHEMA,
            "bindings": [
                {
                    "script_path": self.uv_path,
                    "script_sha256": digest(self.uv_script_bytes),
                    "expected_extends": "MeshInstance3D",
                    "native_class": "OVUVAnimation",
                    "scenes": [{
                        "scene_path": self.uv_scene,
                        "scene_sha256": digest(self.scene_bytes),
                        "expected_node_class": "MeshInstance3D",
                        "native_node_class": "OVUVAnimation",
                        "expected_node_count": 2,
                    }],
                },
                {
                    "script_path": self.terrain_path,
                    "script_sha256": digest(self.terrain_script_bytes),
                    "expected_extends": "Node3D",
                    "native_class": "OVTerrainRuntime",
                    "scenes": [{
                        "scene_path": self.terrain_scene,
                        "scene_sha256": digest(self.terrain_scene_bytes),
                        "expected_node_class": "Node3D",
                        "native_node_class": "OVTerrainRuntime",
                        "expected_node_count": 1,
                    }],
                },
            ],
        }
        self._save_profile()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _write(self, relative: str, data: bytes) -> None:
        path = self.source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def _save_profile(self) -> None:
        self.profile_path.write_text(json.dumps(self.profile), encoding="utf-8")

    def _stage(self) -> dict:
        return stage_module.stage(self.source, self.output, self.profile_path)

    def _assert_refused_without_output(self) -> None:
        with self.assertRaises((ValueError, OSError)):
            self._stage()
        self.assertFalse(self.output.exists())

    def test_stages_only_pinned_bindings_and_records_exact_changes(self) -> None:
        source_before = {
            self.uv_path: (self.source / self.uv_path).read_bytes(),
            self.terrain_path: (self.source / self.terrain_path).read_bytes(),
            self.uv_scene: (self.source / self.uv_scene).read_bytes(),
            self.terrain_scene: (self.source / self.terrain_scene).read_bytes(),
        }
        result = self._stage()
        staged_scene = (self.output / self.uv_scene).read_bytes()
        expected_scene = self.scene_bytes.replace(
            b'name="UV1" type="MeshInstance3D"', b'name="UV1" type="OVUVAnimation"', 1,
        ).replace(
            b'name="UV2" type="MeshInstance3D"', b'name="UV2" type="OVUVAnimation"', 1,
        )
        self.assertEqual(staged_scene, expected_scene)
        uv_binding = (self.output / self.uv_path).read_bytes()
        terrain_binding = (self.output / self.terrain_path).read_bytes()
        self.assertEqual(uv_binding, b"extends OVUVAnimation\n")
        self.assertEqual(terrain_binding, b"extends OVTerrainRuntime\n")
        self.assertNotIn(b"func _ready", uv_binding)
        self.assertNotIn(b"legacy_mutation", uv_binding)
        self.assertEqual((self.output / self.terrain_scene).read_bytes(), self.terrain_scene_bytes.replace(
            b'type="Node3D"]\nscript = ExtResource("terrain")',
            b'type="OVTerrainRuntime"]\nscript = ExtResource("terrain")', 1,
        ))
        self.assertIn(b'[node name="Unrelated" type="MeshInstance3D" parent="."]', staged_scene)
        self.assertEqual({p.relative_to(self.output).as_posix() for p in self.output.rglob("*") if p.is_file()}, {
            self.uv_path, self.terrain_path, self.uv_scene, self.terrain_scene, stage_module.RECEIPT_NAME,
        })
        receipt = json.loads((self.output / stage_module.RECEIPT_NAME).read_text(encoding="utf-8"))
        self.assertEqual(receipt["schema"], stage_module.RECEIPT_SCHEMA)
        self.assertEqual(receipt["files"][self.uv_scene]["changed_node_count"], 2)
        self.assertEqual(receipt["files"][self.terrain_scene]["changed_node_count"], 1)
        self.assertEqual(receipt["files"][self.uv_scene]["source_sha256"], digest(self.scene_bytes))
        self.assertEqual(receipt["files"][self.uv_scene]["staged_sha256"], digest(expected_scene))
        self.assertEqual(receipt["files"][self.uv_path]["source_sha256"], digest(self.uv_script_bytes))
        self.assertEqual(receipt["files"][self.uv_path]["staged_sha256"], digest(uv_binding))
        self.assertEqual(receipt["files"][self.uv_path]["transform"]["operation"],
                         "replace_script_with_native_binding")
        self.assertEqual(result["receipt"], receipt)
        for relative, original in source_before.items():
            self.assertEqual((self.source / relative).read_bytes(), original)

    def test_bad_hash_fails_before_publish(self) -> None:
        self.profile["bindings"][0]["script_sha256"] = "0" * 64
        self._save_profile()
        self._assert_refused_without_output()

    def test_extends_declaration_mismatch_fails_before_publish(self) -> None:
        self.profile["bindings"][0]["expected_extends"] = "Node3D"
        self._save_profile()
        self._assert_refused_without_output()

    def test_scene_node_declaration_mismatch_fails_before_publish(self) -> None:
        changed = self.scene_bytes.replace(b'type="MeshInstance3D" parent="."', b'type="Node3D" parent="."', 1)
        self._write(self.uv_scene, changed)
        self.profile["bindings"][0]["scenes"][0]["scene_sha256"] = digest(changed)
        self._save_profile()
        self._assert_refused_without_output()

    def test_node_count_mismatch_fails_before_publish(self) -> None:
        self.profile["bindings"][0]["scenes"][0]["expected_node_count"] = 3
        self._save_profile()
        self._assert_refused_without_output()

    def test_unselected_target_scene_node_is_not_rewritten(self) -> None:
        changed = self.scene_bytes + b'[node name="Unselected" type="MeshInstance3D" parent="."]\n'
        self._write(self.uv_scene, changed)
        self.profile["bindings"][0]["scenes"][0]["scene_sha256"] = digest(changed)
        self._save_profile()
        self._stage()
        staged = (self.output / self.uv_scene).read_bytes()
        self.assertIn(b'[node name="Unselected" type="MeshInstance3D" parent="."]', staged)

    def test_traversal_path_fails_before_publish(self) -> None:
        self.profile["bindings"][0]["script_path"] = "../outside.gd"
        self._save_profile()
        self._assert_refused_without_output()

    def test_missing_selected_file_fails_before_publish(self) -> None:
        (self.source / self.terrain_scene).unlink()
        self._assert_refused_without_output()

    def test_symlinked_selected_file_fails_before_publish(self) -> None:
        original = self.source / self.uv_path
        target = self.root / "external.gd"
        target.write_bytes(self.uv_script_bytes)
        original.unlink()
        original.symlink_to(target)
        self._assert_refused_without_output()

    def test_output_cannot_overlap_source_tree(self) -> None:
        nested_output = self.source / "stage"
        with self.assertRaisesRegex(ValueError, "separate from source_root"):
            stage_module.stage(self.source, nested_output, self.profile_path)
        self.assertFalse(nested_output.exists())


if __name__ == "__main__":
    unittest.main()
