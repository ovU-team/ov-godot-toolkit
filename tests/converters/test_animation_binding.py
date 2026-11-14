"""Regenerated UV placements must load with their consumer's script base."""
from pathlib import Path
import tempfile
import unittest

try:
    from converters.packages.static_assets import _scene_for, _uv_animation_node_class
except ImportError as missing:  # dtslib is fetched separately (converters/fetch_dtslib.py)
    _scene_for = _uv_animation_node_class = None
    MISSING = f"needs dtslib: {missing}"
else:
    MISSING = ""


@unittest.skipIf(_scene_for is None, MISSING)
class AnimationBindingTests(unittest.TestCase):
    def test_regenerated_animated_nodes_match_native_and_legacy_consumers(self):
        """Protects: the UV-animated node the converter writes for a world scene under the current world folder (generated/world/<World>) is bound by the native class and the legacy script alike.
        Truth: the real consumers named in the test (OVUVAnimation and scripts/source_liquids/dts_uv_animation.gd) read the generated scene; the folder name is the approved UNB-209 map entry for the retired generated/sli008."""
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            binding = root / "scripts/source_liquids/dts_uv_animation.gd"
            binding.parent.mkdir(parents=True)
            animation = {
                "frame_meshes": [{"path": "renderables/water/frame.obj"}],
                "duration_seconds": 2.5,
                "sequence_flags": 16,
            }
            def record(oid, animated):
                mesh = {"obj": "renderables/water/mesh.obj", "uv_animation": animation if animated else None}
                return {"object_id": oid, "source_hash": "source", "source_span": {"sha256": "span"},
                        "transform": {"position": [1, 2, 3], "rotation": [0, 1, 0, 0], "scale": [1, 1, 1]},
                        "bounds": None, "renderable": {"mesh": mesh}}
            for base in ("OVUVAnimation", "MeshInstance3D"):
                with self.subTest(base=base):
                    binding.write_text("# prepared consumer\n\nextends " + base + "\n")
                    scene = root / "world.tscn"
                    count = _scene_for("Hub2012", [record("water", True), record("rock", False)],
                                       scene, Path("generated/world/Hub2012"), _uv_animation_node_class(root))
                    text = scene.read_text()
                    self.assertEqual(count, 2)
                    self.assertIn(f'[node name="Static_water" type="{base}"', text)
                    self.assertIn('[node name="Static_rock" type="MeshInstance3D"', text)
                    self.assertIn('path="res://scripts/source_liquids/dts_uv_animation.gd"', text)
                    self.assertEqual(text.count('script = ExtResource('), 1)
                    self.assertIn('animation_frames = Array[Mesh]([ExtResource(', text)
                    self.assertIn('animation_duration = 2.5', text)
                    self.assertIn('animation_cyclic = true', text)

    def test_missing_consumer_binding_keeps_legacy_export(self):
        self.assertEqual(_uv_animation_node_class(None), "MeshInstance3D")
        with tempfile.TemporaryDirectory() as temporary:
            self.assertEqual(_uv_animation_node_class(Path(temporary)), "MeshInstance3D")

    def test_incompatible_binding_is_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            binding = root / "scripts/source_liquids/dts_uv_animation.gd"
            binding.parent.mkdir(parents=True)
            binding.write_text("extends Node3D\n")
            with self.assertRaisesRegex(ValueError, "UV animation binding"):
                _uv_animation_node_class(root)
