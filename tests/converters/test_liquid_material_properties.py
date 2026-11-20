"""Water block properties carried onto the liquid material (original simple water path)."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from converters.terrain.liquids import convert_water_block  # noqa: E402

LIVE = "~/data/live_assets/"


def _record(**extra):
    props = {"surfaceTexture": LIVE + "water/river.jpg", "surfaceOpacity": 0.35, "FlowRate": 0, "FlowAngle": 0, "tile": 1}
    props.update(extra)
    return {"object_id": "1", "properties": props, "source_span": None,
            "source_transform": {"position": [0.0, 0.0, 0.0], "scale": [64.0, 64.0, 8.0]}}


class TestLiquidMaterialProperties(unittest.TestCase):
    def _convert(self, record, square_size=None, with_env=True):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "archive"
            textures = archive / "data/live_assets/water"
            textures.mkdir(parents=True)
            (textures / "river.jpg").write_bytes(b"surface")
            if with_env:
                (textures / "over.png").write_bytes(b"over")
                (textures / "under.png").write_bytes(b"under")
            project = root / "project"
            (project / "scripts/source_liquids").mkdir(parents=True)
            (project / "scripts/source_liquids/water_block.gdshader").write_text("shader_type spatial;")
            result = convert_water_block(record, archive, project / "generated/world", project, square_size)
            material = (project / "generated/world" / result["material_resource"]).read_text()
            env_files = sorted(p.read_bytes() for p in (project / "generated/world/liquids").rglob("*.png"))
            return result, material, env_files

    def test_hubday_river_values_reach_the_material(self):
        """Protects: a river block carries envMapIntensity, SurfaceParallax, UseDepthMask and the terrain squareSize.
        Truth: HubDay river blocks in the original mission hold envMapIntensity 0.2, SurfaceParallax 0.3,
        UseDepthMask 0, opacity 0.35; HubDay terrain squareSize is 8 (6 x 8 = 48 repeat, 0x5f7b76)."""
        record = _record(envMapIntensity=0.2, SurfaceParallax=0.3, UseDepthMask=0,
                         envMapOverTexture=LIVE + "water/over.png", envMapUnderTexture=LIVE + "water/under.png")
        result, material, env_files = self._convert(record, 8.0)
        for line in ("shader_parameter/surface_opacity = 0.35\n", "shader_parameter/env_map_intensity = 0.2\n",
                     "shader_parameter/surface_parallax = 0.3\n", "shader_parameter/use_depth_mask = false\n",
                     "shader_parameter/square_size = 8\n"):
            self.assertIn(line, material)
        self.assertIn("shader_parameter/env_map_over_texture = ExtResource(", material)
        self.assertIn("shader_parameter/env_map_under_texture = ExtResource(", material)
        self.assertEqual(env_files, [b"over", b"under"])
        unresolved = result["diagnostics"][-1]["unresolved_source_fields"]
        for name in ("UseDepthMask", "SurfaceParallax", "envMapOverTexture", "envMapUnderTexture"):
            self.assertNotIn(name, unresolved)

    def test_volcano_lava_has_no_env_pass(self):
        """Protects: lava (opacity 1, envMapIntensity 0) carries intensity 0, not a default.
        Truth: Volcano_Island lava block holds surfaceOpacity 1, envMapIntensity 0."""
        _, material, _ = self._convert(_record(surfaceOpacity=1, envMapIntensity=0, UseDepthMask=0), 8.0, with_env=False)
        self.assertIn("shader_parameter/env_map_intensity = 0\n", material)
        self.assertIn("shader_parameter/surface_opacity = 1\n", material)

    def test_unusable_env_texture_is_reported_not_fatal(self):
        """Protects: a missing env texture drops that parameter with a warning and the block still converts.
        Truth: hand-derived; over.png is absent from the archive."""
        result, material, _ = self._convert(_record(envMapOverTexture=LIVE + "water/over.png"), with_env=False)
        self.assertNotIn("env_map_over_texture", material)
        self.assertIn("env_map_texture_not_carried", [d["code"] for d in result["diagnostics"]])

    def test_opacity_clamp_is_kept(self):
        """Protects: surfaceOpacity 2 still clamps to 1 with a warning.
        Truth: Ancient_Cultures.builder.mis holds surfaceOpacity = "2"."""
        result, material, _ = self._convert(_record(surfaceOpacity=2))
        self.assertIn("shader_parameter/surface_opacity = 1\n", material)
        self.assertIn("surface_opacity_clamped", [d["code"] for d in result["diagnostics"]])

    def test_shader_follows_use_depth_mask(self):
        """Protects: UseDepthMask 0 points the material at the classic shader, 1 at the depth-mask shader,
        and a missing field at the depth-mask shader (the original's default is not established).
        Truth: HubDay river blocks and Volcano_Island lava hold UseDepthMask 0 in the original mission;
        the oceans hold 1 (85 of 207 blocks use 0)."""
        for extra, expected in (({"UseDepthMask": 0}, "water_block.gdshader"),
                                ({"UseDepthMask": 1}, "water_block_depth_mask.gdshader"),
                                ({}, "water_block_depth_mask.gdshader")):
            _, material, _ = self._convert(_record(**extra), with_env=False)
            self.assertIn('path="res://scripts/source_liquids/' + expected + '"', material)

    def test_streaming_package_ships_both_liquid_shaders(self):
        """Protects: a world with a liquid packages both shaders, so either material resolves in the pack.
        Truth: the client ships water_block.gdshader and water_block_depth_mask.gdshader (hand-derived)."""
        import json
        from converters.packages import streaming
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            asset_dir = root / f"generated/{streaming.WORLD}/w"
            asset_dir.mkdir(parents=True)
            (asset_dir / "world_object_records.json").write_text(json.dumps({"records": [{"liquid_renderable": {"schema": "x"}}]}))
            (asset_dir / "placement_manifest.json").write_text("{}")
            names = {p.name for p in streaming._package_sources("w", root, {})}
        self.assertTrue({"water_block.gdshader", "water_block_depth_mask.gdshader"} <= names)


if __name__ == "__main__":
    unittest.main()
