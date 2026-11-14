from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
try:
    from converters.shapes.avatar.convert_avatar import convert_avatar
    DTSLIB_ERROR = None
except ImportError as error:
    convert_avatar = None
    DTSLIB_ERROR = str(error)

SOURCE_ROOT = Path(os.environ["ONVERSE_SOURCE_ROOT"]) if os.environ.get("ONVERSE_SOURCE_ROOT") else Path("/__onverse_source_unconfigured__")
MALE = SOURCE_ROOT / "onverse/data/live_assets/shapes/avatar/body/male/male.dts"
SKIP_REASON = DTSLIB_ERROR or "set ONVERSE_SOURCE_ROOT to the read-only source corpus"
ACTIONS = ["back", "fall", "idle", "jump", "land", "root", "run", "standjump", "strafeleft", "straferight", "walk", "walkback", "walkleft", "walkright"]


def Color_html(r: float, g: float, b: float) -> str:
    return "%02x%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255), 255)


@unittest.skipUnless(convert_avatar is not None and MALE.is_file(), SKIP_REASON)
class AvatarConverterTests(unittest.TestCase):
    def test_deterministic_provenance_and_sequences(self) -> None:
        """Protects: the avatar package carries the current format ID ovu.avatar.v2, and two conversions of one DTS give byte-identical packages.
        Truth: the approved UNB-209 map entry for the retired sli010.avatar.v1; the byte equality of two runs over the recovered AvatarMale DTS in the read-only source archive."""
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            a = convert_avatar(MALE, first, SOURCE_ROOT)
            b = convert_avatar(MALE, second, SOURCE_ROOT)
            one = (Path(first) / "avatar.json").read_bytes()
            two = (Path(second) / "avatar.json").read_bytes()
            self.assertEqual(hashlib.sha256(one).hexdigest(), hashlib.sha256(two).hexdigest())
            package = json.loads(one)
            self.assertEqual(package["schema"], "ovu.avatar.v2")
            self.assertEqual(sorted(package["animations"]), ACTIONS)
            self.assertEqual(package["animations"]["idle"]["source"]["alias_of"], "root")
            self.assertEqual(package["animations"]["walk"]["source"]["span"], [245, 245])
            self.assertEqual(package["animations"]["walkback"]["source"]["span"], [246, 246])
            self.assertEqual(package["animations"]["back"]["source"]["span"], [11, 11])
            self.assertEqual(package["materials"][0]["source_name"], "skin.base.m")
            self.assertEqual(package["materials"][0]["disposition"], "recovered_default_skin")
            self.assertFalse(any("/Users/" in json.dumps(value) for value in package.values()))
            self.assertEqual(a["package_sha256"], b["package_sha256"])
            self.assertTrue((Path(first) / "skin.base.m.jpg").is_file())

    def test_default_hair_is_source_skinned_and_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as target:
            convert_avatar(MALE, target, SOURCE_ROOT)
            package = json.loads((Path(target) / "avatar.json").read_text())
            hair = package["default_hair"]
            self.assertEqual(hair["asset_id"], "male/hair/hair.base")
            self.assertEqual(hair["source"]["sha256"], hashlib.sha256((SOURCE_ROOT / hair["source"]["path"]).read_bytes()).hexdigest())
            head = next(b["index"] for b in package["rig"]["bones"] if b["name"] == "Bip01 Head")
            self.assertGreater(len(hair["meshes"][0]["vertices"]), 200)
            for mesh in hair["meshes"]:
                for influence in mesh["influences"]:
                    self.assertEqual([b for b,w in zip(influence["bones"], influence["weights"]) if w], [head])
                    self.assertAlmostEqual(sum(influence["weights"]), 1.0)
            self.assertTrue((Path(target) / "hair.base.png").is_file())
            # Hair must be baked into avatar bind space around the head mesh,
            # not left in the hair shape's initial-transform space.
            head = next(m for m in package["meshes"] if m["source_object_name"] == "1skin")
            hair_vertices = [v for m in hair["meshes"] for v in m["vertices"]]
            head_vertices = head["vertices"]
            for axis in range(3):
                hair_center = (min(v[axis] for v in hair_vertices) + max(v[axis] for v in hair_vertices)) / 2
                head_center = (min(v[axis] for v in head_vertices) + max(v[axis] for v in head_vertices)) / 2
                self.assertLess(abs(hair_center - head_center), 0.1, axis)
            self.assertGreater(max(v[1] for v in hair_vertices), max(v[1] for v in head_vertices))
            self.assertGreater(min(v[1] for v in hair_vertices), 1.4)

    def test_rig_bindings_and_real_pose_changes(self) -> None:
        with tempfile.TemporaryDirectory() as target:
            convert_avatar(MALE, target, SOURCE_ROOT)
            package = json.loads((Path(target) / "avatar.json").read_text())
            self.assertEqual(package["rig"]["source_node_count"], 52)
            for name in ACTIONS:
                animation = package["animations"][name]
                self.assertGreater(animation["keyframes"], 1)
                self.assertTrue(animation["changes_pose"])
                self.assertTrue(animation["rig"]["compatible"])
                # DSQ keys are 1/30 s apart: cyclic spans N keys, one-shots N - 1.
                self.assertAlmostEqual(animation["key_spacing_seconds"], 1.0 / 30.0, places=4)
            for mesh in package["meshes"]:
                self.assertEqual(len(mesh["influences"]), len(mesh["vertices"]))
                for influence in mesh["influences"]:
                    self.assertAlmostEqual(sum(influence["weights"]), 1.0, places=5)
                    self.assertLessEqual(sum(weight > 0.0 for weight in influence["weights"]), 8)
                for normal in mesh["normals"]:
                    self.assertTrue(all(math.isfinite(value) for value in normal))
                    self.assertGreater(sum(value * value for value in normal), 1e-16)

    def test_mesh_orientation_matches_godot_front_faces(self) -> None:
        with tempfile.TemporaryDirectory() as target:
            convert_avatar(MALE, target, SOURCE_ROOT)
            package = json.loads((Path(target) / "avatar.json").read_text())
            orientation = package["mesh_orientation"]
            # Godot primitives are clockwise from outside (negative signed volume).
            self.assertLess(orientation["signed_volume_m3"], -0.03)
            self.assertEqual(orientation["clockwise_faces_agreeing_with_source_normals"], orientation["triangles"])
            self.assertFalse([d for d in package["diagnostics"] if d["severity"] == "error"])

    def test_torque_action_animation_behavior_is_binary_verified(self) -> None:
        with tempfile.TemporaryDirectory() as target:
            convert_avatar(MALE, target, SOURCE_ROOT)
            behavior = json.loads((Path(target) / "avatar.json").read_text())["animation_behavior"]
            binary = behavior["evidence"]["binary"]
            self.assertEqual(binary["status"], "verified")
            self.assertEqual(binary["sha256"], hashlib.sha256((SOURCE_ROOT / "onverse.bin").read_bytes()).hexdigest())
            self.assertTrue(all(fact["verified"] for fact in binary["facts"]))
            names = [row["name"] for row in binary["action_table"]]
            self.assertEqual(names[:9], ["root", "run", "back", "strafeleft", "straferight", "walk", "walkback", "walkleft", "walkright"])
            self.assertEqual(names[14:], ["fall", "jump", "standjump", "land"])
            self.assertEqual(behavior["transition_seconds"], 0.25)
            self.assertEqual(behavior["jump_transition_seconds"], 0.15)
            self.assertEqual(behavior["new_animation_delay_ticks"], 4)
            self.assertEqual(behavior["contact_root_ticks"], 30)
            self.assertAlmostEqual(behavior["walk_ratio"], 0.6, places=6)
            self.assertAlmostEqual(behavior["falling_velocity"], -5.0)
            self.assertEqual(behavior["max_time_scale"], 1.5)
            self.assertEqual(behavior["max_speeds"], {"maxForwardSpeed": 6.0, "maxBackwardSpeed": 5.0, "maxSideSpeed": 6.0})
            self.assertEqual(behavior["land"]["min_impact_speed"], 8.0)
            actions = {row["name"]: row for row in behavior["actions"]}
            self.assertEqual(actions["run"]["direction_torque"], [0.0, 1.0, 0.0])
            self.assertEqual(actions["strafeleft"]["direction_torque"], [-1.0, 0.0, 0.0])
            self.assertEqual(actions["walk"]["velocity_scale_speed"], 1.0)
            self.assertEqual(actions["root"]["velocity_scale_speed"], 0.0)
            self.assertFalse(actions["swim_root"]["converted"])
            self.assertTrue(behavior["evidence"]["inferred"])
            self.assertEqual(behavior["walk_mode"]["status"], "source")

    def test_generated_runtime_uses_skinned_default_surface_and_separate_pose_tracks(self) -> None:
        with tempfile.TemporaryDirectory() as target:
            convert_avatar(MALE, target, SOURCE_ROOT)
            runtime = (Path(target) / "avatar_runtime.gd").read_text()
            self.assertIn("skeleton.reset_bone_poses()", runtime)
            self.assertIn('mesh_instance.skeleton = NodePath("../Skeleton3D")', runtime)
            self.assertIn("Animation.TYPE_ROTATION_3D", runtime)
            self.assertIn("Animation.TYPE_POSITION_3D", runtime)
            self.assertIn('vertices.append(Vector3(float(v[0]), float(v[1]), float(v[2])))', runtime)
            self.assertIn('normals.append(Vector3(float(n[0]), float(n[1]), float(n[2])).normalized())', runtime)
            self.assertIn('uvs.append(Vector2(float(uv[0]), float(uv[1])))', runtime)
            self.assertNotIn('PackedVector3Array(item["vertices"])', runtime)
            self.assertNotIn('PackedVector3Array(item["normals"])', runtime)
            self.assertNotIn('PackedVector2Array(item["uvs"])', runtime)
            self.assertNotIn("Animation.TYPE_METHOD", runtime)
            self.assertNotIn("set_bone_pose_rotation", runtime)

    @unittest.skipUnless(shutil.which("godot"), "godot is not on PATH; the generated material builder cannot be run")
    def test_skin_material_is_white_when_textured_and_tinted_only_without_texture(self) -> None:
        """Protects: the default avatar keeps the skin texture's own colours; a tint multiplied
        onto skin.base.m.jpg darkened it to orange-brown in game.
        Truth: the original swaps whole skin textures per tone (skin.<tone>.<m|f>.jpg beside
        skin.base.m.jpg; Player::updatePlayerSkins, win-2015 0x489a20, builds only texture-name
        globals and has no colour constant), so the texture's colour is the final colour; the
        no-texture fallback stays the recovered tint (0.78, 0.58, 0.43)."""
        probe = (
            "extends SceneTree\n"
            "func _initialize() -> void:\n"
            "\tvar script: GDScript = load('res://avatar/avatar_runtime.gd')\n"
            "\tvar node = script.new()\n"
            "\tvar skin = node._material({'source_name': 'skin.base.m', 'godot_texture': 'skin.base.m.jpg'})\n"
            "\tvar bare = node._material({'source_name': 'skin.base.m', 'godot_texture': 'missing.jpg'})\n"
            "\tvar hair = node._material({'source_name': 'hair.base', 'godot_texture': 'missing.jpg'})\n"
            "\tprint('PROBE skin_tex=%s skin=%s bare_tex=%s bare=%s hair=%s' % [skin.albedo_texture != null, skin.albedo_color.to_html(true), bare.albedo_texture != null, bare.albedo_color.to_html(true), hair.albedo_color.to_html(true)])\n"
            "\tquit(0)\n"
        )
        with tempfile.TemporaryDirectory() as project:
            convert_avatar(MALE, str(Path(project) / "avatar"), SOURCE_ROOT)
            (Path(project) / "project.godot").write_text("config_version=5\n")
            (Path(project) / "probe.gd").write_text(probe)
            done = subprocess.run(["godot", "--headless", "--path", project, "--script", "res://probe.gd"], capture_output=True, text=True, timeout=120)
            line = next((l for l in done.stdout.splitlines() if l.startswith("PROBE ")), "")
            self.assertTrue(line, done.stdout + done.stderr)
            fields = dict(item.split("=") for item in line.split()[1:])
            self.assertEqual(fields["skin_tex"], "true")
            self.assertEqual(fields["skin"], "ffffffff")
            self.assertEqual(fields["bare_tex"], "false")
            self.assertEqual(fields["bare"], Color_html(0.78, 0.58, 0.43))
            self.assertEqual(fields["hair"], "ffffffff")

    def test_malformed_dts_is_rejected_without_partial_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            malformed = Path(temp) / "bad.dts"
            malformed.write_bytes(b"DTS\x00")
            output = Path(temp) / "out"
            with self.assertRaises(Exception):
                convert_avatar(malformed, output, SOURCE_ROOT)
            self.assertFalse((output / "avatar.json").exists())


if __name__ == "__main__":
    unittest.main()
