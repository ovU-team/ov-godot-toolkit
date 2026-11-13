"""Trigger volumes survive conversion as editable records (UNB-073).

The authority reads each world's `ClientEditTrigger` records at run time to decide when a player has
walked into a building, so the converted records must keep everything that places a volume and names
its action. The corpus test needs OVU_TERRAIN_FIXTURES set to the recovered onverse root (the folder that
holds server/data/Hub2012.builder.mis) and skips, naming that variable, when it is unset.
"""
import os
from pathlib import Path
import tempfile
import unittest

from converters.terrain.terrain_materials import parse_world_records
from tests.converters.env_compat import env_value  # noqa: E402

POLYHEDRON = "-0.5000000 0.5000000 -0.5000000 1.0000000 0.0000000 0.0000000 0.0000000 -1.0000000 0.0000000 0.0000000 0.0000000 1.0000000"

MISSION = f'''new SimGroup(LocationGroup) {{
   new SimSet(PoiPoints) {{
      new ClientEditPoiPoint() {{
         position = "12.343063 19.446192 1027.783";
         rotation = "0 0 1 136.65045";
         scale = "1 1 1";
         PoiURLName = "shop_in";
      }};
   }};
   new ClientEditTrigger() {{
      canSaveDynamicFields = "1";
      position = "1193.4077 -552.13177 525.19495";
      rotation = "0 0 1 180";
      scale = "10 1 5";
      dataBlock = "DefaultTrigger";
      polyhedron = "{POLYHEDRON}";
      TargetClass = "FuncTeleport";
      Arg[0] = "shop_in";
   }};
   new ClientEditTrigger() {{
      position = "1 2 3";
      rotation = "1 0 0 0";
      scale = "1 1 1";
      dataBlock = "DefaultTrigger";
      polyhedron = "{POLYHEDRON}";
   }};
}};
'''


class TriggerRecordTests(unittest.TestCase):
    def test_trigger_volume_and_action_survive_conversion(self):
        """Protects: a trigger's placement, volume and action are kept in its converted record, including a
        trigger with no TargetClass, which stays an (inert) record so it can be edited later.
        Truth: the values written in the mission text above, copied from Hub2012.builder.mis:39199-39210
        (position, rotation, scale, polyhedron, TargetClass, Arg[0]) and a POI named by that Arg[0]."""
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "w.builder.mis"
            path.write_text(MISSION)
            document = parse_world_records(path)
        triggers = [r for r in document["records"] if r["class"] == "ClientEditTrigger"]
        self.assertEqual(len(triggers), 2)
        door, inert = triggers
        self.assertEqual(door["properties"]["TargetClass"], "FuncTeleport")
        self.assertEqual(door["properties"]["Arg[0]"], "shop_in")
        self.assertEqual(door["properties"]["polyhedron"], POLYHEDRON)
        self.assertEqual(door["source_transform"], {"position": [1193.4077, -552.13177, 525.19495],
                                                    "rotation": [0, 0, 1, 180], "scale": [10, 1, 5], "valid": True})
        self.assertNotIn("TargetClass", inert["properties"])
        pois = [r["properties"]["PoiURLName"] for r in document["records"] if r["class"] == "ClientEditPoiPoint"]
        self.assertEqual(pois, [door["properties"]["Arg[0]"]])

    @unittest.skipUnless(env_value("OVU_TERRAIN_FIXTURES"), "set OVU_TERRAIN_FIXTURES to the recovered onverse root")
    def test_hub2012_keeps_all_150_triggers_and_98_resolving_teleports(self):
        """Protects: every Hub2012 trigger becomes a record and every FuncTeleport names a POI of the world.
        Truth: the mission text counted by hand: 150 `new ClientEditTrigger` blocks, 98 with
        TargetClass "FuncTeleport" (grep of Hub2012.builder.mis), and the 75 ClientEditPoiPoint names."""
        root = Path(env_value("OVU_TERRAIN_FIXTURES"))
        document = parse_world_records(root / "server/data/Hub2012.builder.mis")
        triggers = [r for r in document["records"] if r["class"] == "ClientEditTrigger"]
        self.assertEqual(len(triggers), 150)
        teleports = [r for r in triggers if r["properties"].get("TargetClass") == "FuncTeleport"]
        self.assertEqual(len(teleports), 98)
        pois = {r["properties"]["PoiURLName"] for r in document["records"] if r["class"] == "ClientEditPoiPoint"}
        self.assertEqual(len(pois), 75)
        self.assertEqual([r["properties"]["Arg[0]"] for r in teleports if r["properties"]["Arg[0]"] not in pois], [])
        for record in teleports:
            self.assertEqual(record["properties"]["polyhedron"], POLYHEDRON)
            self.assertTrue(record["source_transform"]["valid"])


if __name__ == "__main__":
    unittest.main()
