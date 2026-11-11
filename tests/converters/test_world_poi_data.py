"""World POI, spawn and launch-map data (UNB-201, proposed).

Corpus tests need ONVERSE_SOURCE_ROOT set to the ovNow corpus root (the folder that
holds onverse/, server/ and "ovNow Levels/"). They skip, naming that variable, when
it is unset or does not hold the corpus. Expected values below were read by hand
from the mission and batch-file lines cited next to them.
"""
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest

from converters.worlds import world_poi_data as w

ROOT_ENV = "ONVERSE_SOURCE_ROOT"
DATA = "onverse/server/data/"


def corpus_root():
    value = os.environ.get(ROOT_ENV)
    if not value or not (Path(value) / DATA / "Hub2012.builder.mis").is_file():
        raise unittest.SkipTest(f"{ROOT_ENV} not set to an ovNow corpus root with {DATA}Hub2012.builder.mis")
    return Path(value)


def poi(world, name):
    return next(p for p in world["pois"] if p["name"] == name)


class CorpusWorldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = corpus_root()
        cls.cache = {}

    def world(self, stem):
        if stem not in self.cache:
            self.cache[stem] = w.build_world(self.root, DATA + stem + ".builder.mis")
        return self.cache[stem]

    def test_poi_counts_and_samples(self):
        """Protects: every POI record of a mission is read, with its Godot position, yaw and flags.
        Truth: the ClientEditPoiPoint blocks in the .mis text, counted and converted (x, z, -y) by hand;
        e.g. Hub2012.builder.mis:10847 shark_tank_in position "-102.09334 -898.49054 640.06647", rotation "0 0 1 90.240746"."""
        counts = {"Hub2012": 75, "Volcano_Island": 11, "HubDay": 74, "HubNight": 75}
        for stem, count in counts.items():
            with self.subTest(world=stem):
                self.assertEqual(self.world(stem)["poi_count"], count)
        samples = {  # stem, name: godot position, yaw
            ("Hub2012", "shark_tank_in"): ([-102.09334, 640.06647, 898.49054], 90.240746),
            ("HubDay", "shark_tank_in"): ([-102.09334, 640.06647, 898.49054], 90.240753),   # HubDay.mis:10757
            ("HubNight", "shark_tank_in"): ([-102.09334, 640.06647, 898.49054], 90.240753),  # HubNight.mis:10845
            ("Volcano_Island", "ceph_underwater_in"): ([-223.22057, 785.0, 923.88678], 180.0),  # :12681
            ("temple", "solo1_1in"): ([-49.739697, 901.10004, 630.60797], 270.0),  # :78581, axis "0 0 -1 90"
            ("RolePlay", "velvet_out"): ([-32.511993, 1025.5962, 212.27251], 179.92087),  # :72
        }
        for (stem, name), (position, yaw) in samples.items():
            with self.subTest(world=stem, poi=name):
                record = poi(self.world(stem), name)
                self.assertEqual(record["position_godot"], position)
                self.assertAlmostEqual(record["yaw_degrees"], yaw, places=5)
        volcano = self.world("Volcano_Island")
        self.assertEqual(poi(volcano, "shrinecave_in")["is_game_poi"], True)    # :12692 IsGamePOI = "1"
        self.assertEqual(poi(volcano, "ceph_underwater_in")["is_game_poi"], False)  # :12682
        self.assertEqual(sum(p["is_game_poi"] for p in volcano["pois"]), 4)

    def test_temple_duplicates_keep_every_record_and_first_match(self):
        """Protects: duplicate names stay in order and resolve to the first record, as ovNow findPoi.
        Truth: temple.builder.mis holds two LocationGroup copies; solo1_1in is at :78581 and again in the second copy, both
        with their own text; ovNow SimSet::findPoi (game.cs) returns the first match."""
        temple = self.world("temple")
        self.assertEqual(temple["poi_count"], 98)
        self.assertEqual(temple["distinct_names"], 49)
        records = [p for p in temple["pois"] if p["name"] == "solo1_1in"]
        self.assertEqual(len(records), 2)
        self.assertLess(records[0]["line"], records[1]["line"])
        self.assertIs(w.resolve_poi(temple["pois"], "solo1_1in"), temple["pois"][temple["first_index_by_name"]["solo1_1in"]])
        self.assertEqual(w.resolve_poi(temple["pois"], "solo1_1in")["line"], records[0]["line"])

    def test_unnamed_poi_is_recorded(self):
        """Protects: a POI without PoiURLName is kept and labelled, never dropped.
        Truth: Splatball.builder.mis has 11 ClientEditPoiPoint blocks, the last (position "0 0 0", about :6573) without PoiURLName."""
        splat = self.world("Splatball")
        self.assertEqual(splat["poi_count"], 11)
        self.assertEqual(splat["unnamed_poi_count"], 1)
        unnamed = [p for p in splat["pois"] if p["unnamed"]]
        self.assertEqual(unnamed[0]["name"], None)
        self.assertEqual(unnamed[0]["position_torque"], [0.0, 0.0, 0.0])

    def test_spawn_feet_height_and_default_poi(self):
        """Protects: spawn_main is recorded with unrounded mission z and yaw; default POI names follow the table.
        Truth: Hub2012.builder.mis:10835 position "33.077095 28.770063 1027.655", rotation "0 0 1 225.35492";
        Volcano_Island.builder.mis:12668 position "-28.943613 -155.88078 1038.655"; RolePlay.mis:63 names its POI "default" and has no spawn_main."""
        hub = self.world("Hub2012")["spawn"]
        self.assertEqual(hub["feet_height"], 1027.655)
        self.assertEqual(hub["position_torque"], [33.077095, 28.770063, 1027.655])
        self.assertEqual(hub["position_godot"], [33.077095, 1027.655, -28.770063])
        self.assertAlmostEqual(hub["yaw_degrees"], 225.35492, places=5)
        self.assertEqual(hub["line"], 10835)
        island = self.world("Volcano_Island")["spawn"]
        self.assertEqual(island["feet_height"], 1038.655)
        self.assertEqual(island["line"], 12668)
        self.assertEqual(self.world("Volcano_Island")["default_poi"]["name"], "spawn_main")
        roleplay = self.world("RolePlay")
        self.assertIsNone(roleplay["spawn"])
        self.assertEqual(roleplay["default_poi"], {"name": "default", "set_by": "DEFAULT_POI_OVERRIDES", "present": True, "index": 0})
        old = w.build_world(self.root, "server/data/Splatball.builder.mis")
        self.assertEqual(old["default_poi"]["name"], "default")
        self.assertIsNone(old["spawn"])

    def test_every_mission_has_a_source_kind_and_the_cli_writes_files(self):
        """Protects: all 31 corpus missions are covered by the explicit source-kind table and emitted one file each.
        Truth: `find <root> -name '*.mis'` lists 31 files; the kind table names each path, so an unlisted file is an error."""
        files = w.corpus_files(self.root)
        self.assertEqual(len(files), 31)
        self.assertEqual(set(files), set(w.SOURCE_KIND))
        with tempfile.TemporaryDirectory() as temp:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(w.main(["--root", str(self.root), "--out", temp]), 0)
            names = sorted(p.name for p in Path(temp).iterdir())
            self.assertEqual(len(names), 32)  # 31 worlds + launch_map.json
            hub = json.loads((Path(temp) / "Hub2012.world.json").read_text())
            self.assertEqual(hub["source_kind"], "real")
            self.assertEqual(hub["spawn"]["feet_height"], 1027.655)


class LaunchMapTests(unittest.TestCase):
    def test_launch_map_reads_corpus_bat_files(self):
        """Protects: world -> location instance id comes from the launch scripts, and the no-row id is noted.
        Truth: ovNow Levels/hub_day.bat '-config HubDay.builder ... -id 9', volcano_island.bat '-id 10', hub_night.bat '-id 109';
        ovopen.db location_instances has ids 1,2,9,10,18,20,21,23,24,25,32,36,40,55,58,59,64,65 (no 109)."""
        launch = w.read_launch_map(corpus_root())["worlds"]
        self.assertEqual(launch["HubDay"]["location_instance_id"], 9)
        self.assertEqual(launch["Volcano_Island"]["location_instance_id"], 10)
        self.assertEqual(launch["temple"]["location_instance_id"], 1)
        self.assertEqual(launch["HubNight"]["location_instance_id"], 109)
        self.assertIn("no row", launch["HubNight"]["note"])
        self.assertNotIn("note", launch["HubDay"])
        self.assertEqual(len(launch), 17)

    def test_launch_map_parses_a_synthetic_script(self):
        """Protects: the parser reads -config/-port/-id from a CRLF script with no trailing newline.
        Truth: the hand-written script text below."""
        with tempfile.TemporaryDirectory() as temp:
            levels = Path(temp) / w.LEVELS_DIR
            levels.mkdir()
            (levels / "x.bat").write_bytes(b"cd C:\\x\r\nOnverse.exe --entry a.cs -config Foo_Bar.builder -port 28001 -nopatch -id 77 -user u")
            result = w.read_launch_map(Path(temp))["worlds"]
            self.assertEqual(result, {"Foo_Bar": {"location_instance_id": 77, "port": 28001, "config": "Foo_Bar.builder",
                                                  "launch_file": "ovNow Levels/x.bat"}})


class SyntheticMissionTests(unittest.TestCase):
    TEXT = '''new SimGroup(LocationGroup) {
  new SimSet(PoiPoints) {
    new ClientEditPoiPoint() { position = "1 2 3"; rotation = "0 0 1 90"; PoiURLName = "A"; IsGamePOI = "1"; category = "2"; editorName = "Nice"; };
    new ClientEditPoiPoint() { position = "4 5 6"; rotation = "1 0 0 0"; PoiURLName = "a"; IsGamePOI = "0"; category = "0"; };
    new ClientEditPoiPoint() { position = "0 0 0"; rotation = "1 0 0 0"; };
  };
};
'''

    def test_duplicates_unnamed_and_conversion(self):
        """Protects: Godot conversion (x, z, -y), first-match resolution, unnamed record and editorName on text with known answers.
        Truth: hand-written mission text above: "1 2 3" -> [1, 3, -2]; case-insensitive $= makes "a" resolve to the first record."""
        pois, diagnostics = w.extract_pois(self.TEXT)
        self.assertEqual(diagnostics, [])
        self.assertEqual([p["name"] for p in pois], ["A", "a", None])
        self.assertEqual(pois[0]["position_godot"], [1.0, 3.0, -2.0])
        self.assertEqual(pois[0]["yaw_degrees"], 90.0)
        self.assertEqual(pois[0]["editor_name"], "Nice")
        self.assertEqual((pois[0]["is_game_poi"], pois[0]["category"]), (True, 2))
        self.assertNotIn("editor_name", pois[1])
        self.assertTrue(pois[2]["unnamed"])
        self.assertEqual(w.resolve_poi(pois, "a")["index"], 0)

    def test_unknown_source_kind_is_an_error(self):
        """Protects: a mission missing from the explicit kind table fails instead of being guessed.
        Truth: SOURCE_KIND lists corpus paths only; a new path is not in it."""
        with self.assertRaises(KeyError):
            w.build_world(Path("."), "onverse/server/data/New_Thing.builder.mis")


if __name__ == "__main__":
    unittest.main()
