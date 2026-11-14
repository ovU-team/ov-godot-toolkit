import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from converters.terrain.liquids import convert_water_block, water_block_render_transform
from tests.converters.env_compat import env_value  # noqa: E402

FIXTURE_ROOT=Path(env_value("OVU_ASSET_FIXTURES")) if env_value("OVU_ASSET_FIXTURES") else Path("/__asset_source_unselected__")
ARCHIVE=FIXTURE_ROOT/"onverse" if (FIXTURE_ROOT/"onverse/server/data").is_dir() else FIXTURE_ROOT
PROJECT_ROOT=Path(env_value("OVU_CONSUMER_PROJECT_ROOT")).resolve() if env_value("OVU_CONSUMER_PROJECT_ROOT") else None
SOURCE_TEST_READY=bool(env_value("OVU_ASSET_FIXTURES")) and PROJECT_ROOT is not None


class TestLiquids(unittest.TestCase):
    @unittest.skipUnless(SOURCE_TEST_READY, "set OVU_ASSET_FIXTURES and OVU_CONSUMER_PROJECT_ROOT")
    def test_source_lava_block_emits_provenance_material_and_approximation_diagnostic(self):
        """Protects: the Volcano Island lava block converts with its source properties,
        placement and an unmodified copy of its surface texture.
        Truth: the block's record in the recovered Volcano_Island.builder.mis and the
        bytes of the surface texture file it names."""
        source=ARCHIVE/"server/data/Volcano_Island.builder.mis"
        from converters.terrain.terrain_materials import parse_world_records
        record=next(r for r in parse_world_records(source)["records"] if r["class"]=="ClientEditWaterBlock")
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary); project=root/"project"; project.mkdir()
            (project/"scripts/source_liquids").mkdir(parents=True)
            (project/"project.godot").write_text('[application]\nconfig/name="world asset fixture"\n',encoding="utf-8")
            shader=PROJECT_ROOT/"scripts/source_liquids/water_block.gdshader"
            (project/"scripts/source_liquids/water_block.gdshader").write_bytes(shader.read_bytes())
            result=convert_water_block(record,ARCHIVE,project/"generated/world",project)
            self.assertEqual(result["source_texture"]["reference"],record["properties"]["surfaceTexture"])
            source_texture=ARCHIVE/"data/live_assets"/record["properties"]["surfaceTexture"].removeprefix("~/data/live_assets/")
            self.assertEqual(result["source_texture"]["sha256"],__import__("hashlib").sha256(source_texture.read_bytes()).hexdigest())
            texture=project/"generated/world"/result["source_texture"]["resource_path"]
            self.assertEqual(texture.read_bytes(),source_texture.read_bytes())
            self.assertEqual(result["source_texture"]["sha256"],__import__("hashlib").sha256(texture.read_bytes()).hexdigest())
            self.assertEqual(result["source_properties"]["liquidType"],"Lava")
            transform=result["plane"]["transform"]
            self.assertEqual(transform["grid_origin_source_xy"],[-56.0,-24.0])
            self.assertEqual(transform["grid_dimensions_source_xy"],[64.0,96.0])
            self.assertAlmostEqual(transform["surface_z_source"],1082.258651,places=5)
            self.assertEqual(transform["position"][0],-24.0)
            self.assertAlmostEqual(transform["position"][1],1082.258651,places=5)
            self.assertEqual(transform["position"][2],-24.0)
            self.assertEqual(transform["scale"],[64.0,1.0,96.0])
            self.assertEqual(transform["rotation"],[0.0,1.0,0.0,0.0])
            self.assertIn("dimension_mapping",result["plane"])
            self.assertTrue(any(d["code"]=="water_block_engine_semantics_unresolved" for d in result["diagnostics"]))
            material=(project/"generated/world"/result["material_resource"]).read_text()
            self.assertIn("surface_opacity",material)
            self.assertIn(result["source_texture"]["resource_path"].split("/")[-1],material)

    @staticmethod
    def _grid(position,scale):
        return water_block_render_transform({"source_transform":{"position":position,"scale":scale}})

    def test_negative_coordinates_snap_to_nearest_cell(self):
        t=self._grid([-61.0,-997.0,10.0],[40.0,40.0,2.0])
        # (-61+1024)/8+0.5=120.875 -> 120 -> -64; (-997+1024)/8+0.5=3.875 -> 3 -> -1000
        self.assertEqual(t["grid_origin_source_xy"],[-64.0,-1000.0])
        self.assertEqual(t["surface_z_source"],12.0)

    def test_origin_clamps_to_fluid_domain(self):
        t=self._grid([-5000.0,5000.0,0.0],[8.0,8.0,1.0])
        self.assertEqual(t["grid_origin_cells"],[0,255])

    def test_small_blocks_use_four_cell_minimum(self):
        t=self._grid([0.0,0.0,0.0],[1.0,9.0,1.0])
        self.assertEqual(t["grid_dimensions_source_xy"],[32.0,32.0])

    def test_128_cell_threshold_switches_to_eight_cell_multiples(self):
        at=self._grid([0.0,0.0,0.0],[127*8.0,1.0,1.0])
        self.assertEqual(at["grid_dimensions_cells"],[128,4])
        above=self._grid([0.0,0.0,0.0],[129*8.0,1.0,1.0])
        self.assertEqual(above["grid_dimensions_cells"],[136,8])

    def test_dimensions_cap_at_256_cells(self):
        t=self._grid([0.0,0.0,0.0],[4000.0,4000.0,1.0])
        self.assertEqual(t["grid_dimensions_cells"],[256,256])

    def test_invalid_grid_input_fails_closed(self):
        with self.assertRaises(ValueError):
            self._grid([0.0,0.0,0.0],[0.0,8.0,1.0])

    @unittest.skipUnless(SOURCE_TEST_READY, "set OVU_ASSET_FIXTURES and OVU_CONSUMER_PROJECT_ROOT")
    def test_source_volcano_world_emits_planes_and_waterfall_uv_animation(self):
        """Protects: the Volcano_Island scene puts its 12 liquid planes in the node group placed_liquid (the current name of the retired sli008_placed_liquid) and animates the waterfall.
        Truth: the recovered Volcano_Island mission in the read-only archive (twelve water blocks counted in the test) and the approved UNB-209 group name."""
        source=ARCHIVE/"server/data/Volcano_Island.builder.mis"
        with tempfile.TemporaryDirectory() as temporary:
            project=Path(temporary)/"project"
            (project/"scripts/source_liquids").mkdir(parents=True)
            (project/"project.godot").write_text('[application]\nconfig/name="world asset fixture"\n',encoding="utf-8")
            shutil.copyfile(PROJECT_ROOT/"scripts/source_liquids/water_block.gdshader",project/"scripts/source_liquids/water_block.gdshader")
            from converters.packages.static_assets import compile_world
            result=compile_world(source,project/"generated")
            doc=json.loads(Path(result["records"]).read_text())
            manifest=json.loads(Path(result["manifest"]).read_text())
            liquids=[r for r in doc["records"] if r["class"]=="ClientEditWaterBlock"]
            self.assertEqual(len(liquids),12)
            self.assertEqual(manifest["actually_placed_liquid_count"],12)
            self.assertTrue(all(r.get("liquid_renderable") for r in liquids))
            falls=[r for r in doc["records"] if r.get("properties",{}).get("shapeName","").endswith(("waterfall_large.dts","lavafall.dts"))]
            self.assertEqual(len(falls),7)
            self.assertTrue(all(r.get("renderable",{}).get("mesh",{}).get("uv_animation") for r in falls))
            for record in falls:
                animation = record["renderable"]["mesh"]["uv_animation"]
                self.assertTrue(animation["sequence_flags"] & 16)
                for index, frame in enumerate(animation["frame_meshes"]):
                    self.assertTrue(all(value == index + 1 for value in frame["object_material_frames"].values()))
            for r in liquids:
                self.assertNotEqual(r["liquid_renderable"]["transform"],r["liquid_renderable"]["raw_source_transform"])
                self.assertEqual(r["liquid_renderable"]["transform"]["rotation"],[0.0,1.0,0.0,0.0])
            scene=Path(result["scene"]).read_text()
            self.assertEqual(scene.count('groups=["placed_liquid"]'),12)
            self.assertIn("animation_frames = Array[Mesh]",scene)
            self.assertIn("size = Vector2(1, 1)",scene)
            self.assertIn("scale = Vector3(64, 1, 96)",scene)


if __name__=="__main__":
    unittest.main()
