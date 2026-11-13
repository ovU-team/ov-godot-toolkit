"""DTS shapes whose rest pose the converter used to refuse."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from tests.converters.env_compat import env_value  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
try:
    from converters.packages import static_assets as assets
except ImportError as missing:  # dtslib is fetched separately (converters/fetch_dtslib.py)
    assets = None
    MISSING = str(missing)
else:
    MISSING = ""

FIXTURE_ROOT = Path(env_value("OVU_ASSET_FIXTURES")) if env_value("OVU_ASSET_FIXTURES") else None
ARCHIVE = None
if FIXTURE_ROOT is not None:
    ARCHIVE = FIXTURE_ROOT / "onverse" if (FIXTURE_ROOT / "onverse/data").is_dir() else FIXTURE_ROOT
SHAPES = "data/live_assets/shapes/"


@unittest.skipIf(assets is None, MISSING)
@unittest.skipUnless(ARCHIVE is not None, "set OVU_ASSET_FIXTURES to the recovered archive root")
class TestDtsRestPose(unittest.TestCase):
    def export(self, relative):
        with tempfile.TemporaryDirectory() as temporary:
            return assets.export_dts(ARCHIVE / SHAPES / relative, "~/" + SHAPES + relative, Path(temporary), {})

    def test_sequence_scale_pools_do_not_block_the_rest_pose(self):
        """Protects: lamp_suspended (uniform scale pool 1.0003..) and mushroom2 (aligned scale
        pool) convert; those lists are sequence keyframes, a node has no default scale.
        Truth: the original files' node counts (3 and 4) and the dtslib sequence mapping that
        fills the pools per sequence; the lamp height is recorded from this run."""
        lamp = self.export("static/manmade/world_objects/lamp_suspended.dts")
        self.assertGreater(lamp["mesh"]["triangle_count"], 0)
        self.assertAlmostEqual(lamp["bounds"]["max"][1], 1.0067, places=3)
        mushroom = self.export("static/nature/plants/mushroom2.dts")
        self.assertGreater(mushroom["mesh"]["triangle_count"], 0)

    def test_object_without_a_node_sits_in_model_space(self):
        """Protects: an object whose nodeIndex is -1 (the door's panel set, the shark's skin
        mesh) is placed unmoved instead of blocking the shape.
        Truth: door_accordion_wood_paneling.dts object 1 has node_index -1 and its sibling
        object's panels span -1..1 m in x as read from its meshes (extent values were recorded from this run, not hand-derived)."""
        door = self.export("dynamic/placed/home_improvement/paneling/door_accordion_wood_paneling.dts")
        self.assertAlmostEqual(door["bounds"]["max"][0] - door["bounds"]["min"][0], 2.0, places=3)
        self.assertAlmostEqual(door["bounds"]["max"][1], 3.4006, places=3)
        self.assertGreater(self.export("dynamic/pets/sharkswim_01.dts")["mesh"]["triangle_count"], 0)

    def test_sorted_mesh_converts_with_its_plain_vertices(self):
        """Protects: a sorted (type 3) mesh converts through its vertices and primitives.
        Truth: plant_darkgreen.dts holds sorted meshes 0 and 1 (18 vertices, 4 primitives each)
        and its height is recorded from this run."""
        plant = self.export("dynamic/placed/house_plants/plant_darkgreen.dts")
        self.assertGreater(plant["mesh"]["triangle_count"], 0)
        self.assertAlmostEqual(plant["bounds"]["max"][1], 1.8029, places=3)


if __name__ == "__main__":
    unittest.main()
