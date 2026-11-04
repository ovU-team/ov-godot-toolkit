import unittest
import os
import sys
import tempfile
import json
import hashlib
import subprocess
import hashlib
from pathlib import Path

# Resolve absolute paths independent of caller's current working directory (Gate H5)
TESTS_DIR = Path(__file__).resolve().parent
GODOT_PORT_DIR = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = GODOT_PORT_DIR.parent
TOOLS_DIR = GODOT_PORT_DIR / "converters/ui"
PROFILE = os.environ.get("ONVERSE_PROFILE", "canonical")
FIXTURE_RELATIVES = (
    "client/masterserver/ui/masterConnectDlg.gui",
    "client/ui/mainMenu.gui",
    "client/ui/SplashScreen.gui",
    "client/gameMode/ui/FadingText.gui",
    "client/gameMode/ui/inGameUI.gui",
)
FIXTURE_PROFILE = {
    "canonical": {
        "hashes": (
            "429baa01df370122a9105ed34a183b795d6b671086fcff14940f0087297aec6b",
            "f869d1e79e9a3c515cb4316c321955cf8334013d70e3a796e4430128f6a92f39",
            "49684050a85c087bdec6ce9ee6262639c4cd0dac76fc31b3fde19c8ce16b8dd0",
            "032c8ecc26cfa10ee8851791e95858c67918c14e73d0848e7a4be4a8cf1231e6",
            "f19364541b74d83c9f011b982fdc967b8a1b5d581d31ad10db19306ef3e3f69e",
        ),
        "counts": (298, 49, 45, 51, 165),
        "window_offsets": (375.0, 200.0, 631.0, 244.0),
        "total": 608,
    },
    "historical": {
        "hashes": (
            "5f446050586bab616ff356be51e4b46aa413bfb0b43f86ee46b2f9a13bbd899e",
            "f869d1e79e9a3c515cb4316c321955cf8334013d70e3a796e4430128f6a92f39",
            "49684050a85c087bdec6ce9ee6262639c4cd0dac76fc31b3fde19c8ce16b8dd0",
            "032c8ecc26cfa10ee8851791e95858c67918c14e73d0848e7a4be4a8cf1231e6",
            "f19364541b74d83c9f011b982fdc967b8a1b5d581d31ad10db19306ef3e3f69e",
        ),
        "counts": (284, 49, 45, 51, 165),
        "window_offsets": (189.0, 176.0, 450.0, 304.0),
        "total": 594,
    },
}

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from gui_converter_pilot import (
    TorqueLexer,
    TorqueGuiParser,
    GodotSceneGenerator,
    run_pipeline,
    SEMANTIC_TAXONOMY
)

class TestConverterPilot(unittest.TestCase):
    def setUp(self):
        if PROFILE not in FIXTURE_PROFILE:
            self.fail(f"unknown ONVERSE_PROFILE={PROFILE!r}; choose canonical or historical")
        if PROFILE == "historical":
            source = os.environ.get("ONVERSE_HISTORICAL_SOURCE")
            if not source:
                self.fail("historical fixture profile requires explicit ONVERSE_HISTORICAL_SOURCE")
            self.onverse_dir = Path(source)
        else:
            source = os.environ.get("ONVERSE_SOURCE")
            if not source:
                self.skipTest("set ONVERSE_SOURCE to select the canonical source corpus")
            self.onverse_dir = Path(source)
        self.assertTrue(self.onverse_dir.exists(), f"onverse directory must exist at {self.onverse_dir}")
        profile = FIXTURE_PROFILE[PROFILE]
        observed_hashes = tuple(hashlib.sha256((self.onverse_dir / rel).read_bytes()).hexdigest() for rel in FIXTURE_RELATIVES)
        self.assertEqual(observed_hashes, profile["hashes"], f"{PROFILE} fixture source hashes changed")
        self.temp_dir = tempfile.TemporaryDirectory()
        self.output_dir = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    # Gate H1 & Gate G1: Root preservation and multi-root accounting.
    def test_multi_root_accounting_fading_text(self):
        # The recovered source fixture has real fade-timing blockers. Exercise
        # the legacy multi-root emission contract with a bounded valid source.
        temp_gui = self.output_dir / "FadingText.gui"
        temp_gui.write_text('new GuiControlProfile(FadingProfile) { fontSize = "12"; }; new GuiControl(FadingTextGui) { visible = "1"; }; new GuiControl(AreaTriggerFadingTextGui) { visible = "1"; };', encoding="utf-8")
        res = run_pipeline(str(temp_gui), output_dir=str(self.output_dir), base_project_dir=str(GODOT_PORT_DIR))
        self.assertTrue(res["ok"], "Valid two-root fixture must convert without errors")
        self.assertEqual(res["declarations_count"], 3, "Must parse exactly 3 top-level declarations")
        self.assertEqual(res["profiles_count"], 1, "Must identify exactly 1 profile declaration")
        self.assertEqual(res["gui_roots_count"], 2, "Must identify exactly 2 GUI control roots")

        # Must emit 2 scene outputs
        scene_names = [s["scene_name"] for s in res["generated_scenes"]]
        self.assertEqual(len(scene_names), 2, "Must generate exactly 2 scene files")
        self.assertIn("FadingText_FadingTextGui.tscn", scene_names)
        self.assertIn("FadingText_AreaTriggerFadingTextGui.tscn", scene_names)

        for s in res["generated_scenes"]:
            self.assertTrue(os.path.exists(s["scene_path"]))

        source_res = run_pipeline(str(self.onverse_dir / "client/gameMode/ui/FadingText.gui"), output_dir=str(self.output_dir / "source_fading"), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(source_res["ok"], "Recovered fade timing properties remain blocking")
        self.assertTrue(any(d.get("rule") == "retained_unimplemented_property" for d in source_res["diagnostics"]))

    # Hash-locked accounting is versioned because masterConnectDlg changed in
    # the canonical recovery. Historical and canonical source profiles retain
    # separate, exact expectations.
    def test_reconciliation_594_assignments(self):
        profile = FIXTURE_PROFILE[PROFILE]
        fixture_paths = [
            self.onverse_dir / rel for rel in FIXTURE_RELATIVES
        ]

        total_source_assignments = 0
        total_ledger_entries = 0

        for index, f_path in enumerate(fixture_paths):
            res = run_pipeline(str(f_path), output_dir=str(self.output_dir), base_project_dir=str(GODOT_PORT_DIR))
            base = f_path.name
            expected = profile["counts"][index]
            self.assertEqual(res["total_source_assignments"], expected, f"{base} assignment count mismatch")
            self.assertEqual(len(res["property_ledger"]["entries"]), expected, f"{base} ledger count mismatch")
            total_source_assignments += res["total_source_assignments"]
            total_ledger_entries += len(res["property_ledger"]["entries"])

        self.assertEqual(total_source_assignments, profile["total"], f"{PROFILE} corpus assignment count mismatch")
        self.assertEqual(total_ledger_entries, profile["total"], f"{PROFILE} ledger count mismatch")

    # Gate H1: Lossless duplicate preservation with effective last-wins lookup
    def test_duplicate_property_preservation(self):
        fixture = self.onverse_dir / "client/masterserver/ui/masterConnectDlg.gui"
        res = run_pipeline(str(fixture), output_dir=str(self.output_dir), base_project_dir=str(GODOT_PORT_DIR))

        with open(res["ir_file"], "r", encoding="utf-8") as f:
            ir_data = json.load(f)

        # In masterConnectDlg.gui, ServerAddress has duplicate password = "0"; assignments at lines 90 and 93
        found_dup_key = False
        def check_node(node):
            nonlocal found_dup_key
            if node.get("name") == "ServerAddress" or node.get("effective_properties", {}).get("internalName", {}).get("raw_value") == "ServerAddress":
                assignments = node.get("assignments", [])
                pwd_assignments = [a for a in assignments if a["property"] == "password"]
                if len(pwd_assignments) >= 2:
                    found_dup_key = True
                    self.assertEqual(len(pwd_assignments), 2, "Must preserve both duplicate password assignments")
                    self.assertNotEqual(pwd_assignments[0]["line"], pwd_assignments[1]["line"], "Duplicate assignments must record distinct source lines")
                    # Effective view must hold the latter assignment
                    eff_pwd = node.get("effective_properties", {}).get("password")
                    self.assertEqual(eff_pwd["line"], pwd_assignments[-1]["line"], "Effective property must follow last-wins semantics")
            for ch in node.get("children", []):
                check_node(ch)

        for root in ir_data["gui_roots"]:
            check_node(root)
        self.assertTrue(found_dup_key, "Must locate ServerAddress and verify duplicate assignment preservation")

    # Gate H3 & Gate G5: Strict two-generation determinism across all emitted files
    def test_output_determinism_across_runs(self):
        fixture = str(self.onverse_dir / "client/masterserver/ui/masterConnectDlg.gui")
        dir_a = self.output_dir / "run_a"
        dir_b = self.output_dir / "run_b"

        res_a = run_pipeline(fixture, output_dir=str(dir_a), base_project_dir=str(GODOT_PORT_DIR))
        res_b = run_pipeline(fixture, output_dir=str(dir_b), base_project_dir=str(GODOT_PORT_DIR))

        # 1. Compare IR files
        with open(res_a["ir_file"], "r", encoding="utf-8") as fa, open(res_b["ir_file"], "r", encoding="utf-8") as fb:
            self.assertEqual(fa.read(), fb.read(), "IR documents must be bit-for-bit identical across runs")

        # 2. Compare generated scenes
        self.assertEqual(len(res_a["generated_scenes"]), len(res_b["generated_scenes"]))
        for sc_a, sc_b in zip(res_a["generated_scenes"], res_b["generated_scenes"]):
            self.assertEqual(sc_a["md5"], sc_b["md5"], "Scene MD5 checksums must be identical")
            with open(sc_a["scene_path"], "r", encoding="utf-8") as fa, open(sc_b["scene_path"], "r", encoding="utf-8") as fb:
                self.assertEqual(fa.read(), fb.read(), "Scene files must be bit-for-bit identical")

    # Gate H2: Zero silent loss in property classification
    def test_zero_silent_loss_accounting(self):
        fixture = str(self.onverse_dir / "client/masterserver/ui/masterConnectDlg.gui")
        res = run_pipeline(fixture, output_dir=str(self.output_dir), base_project_dir=str(GODOT_PORT_DIR))
        ledger = res["property_ledger"]

        self.assertEqual(ledger["unclassified"], 0, "Zero properties may remain unclassified")
        self.assertGreater(ledger["implemented"], 0)
        self.assertGreater(ledger["structural"], 0)
        self.assertGreater(ledger["metadata"], 0)
        self.assertGreater(ledger["retained_unimplemented"], 0)

        for entry in ledger["entries"]:
            self.assertIn(entry["category"], ("implemented", "structural", "metadata", "retained_unimplemented", "unsupported"))
            self.assertGreater(entry["line"], 0)

    # Gate H2: Command metadata preservation without execution
    def test_command_metadata_preservation(self):
        temp_gui = self.output_dir / "commands.gui"
        temp_gui.write_text('new GuiButtonCtrl(Commands) { closeCommand = "quit();"; altCommand = "masterConnectDlg.onConnectClick();"; command = "$ThisControl.getParent().getParent().onConnectClick();"; };', encoding="utf-8")
        res = run_pipeline(str(temp_gui), output_dir=str(self.output_dir), base_project_dir=str(GODOT_PORT_DIR))
        scene_file = res["generated_scenes"][0]["scene_path"]

        with open(scene_file, "r", encoding="utf-8") as f:
            content = f.read()

        self.assertIn('metadata/torque_closecommand = "quit();"', content)
        self.assertIn('metadata/torque_altcommand = "masterConnectDlg.onConnectClick();"', content)
        self.assertIn('metadata/torque_command = "$ThisControl.getParent().getParent().onConnectClick();"', content)

        source_res = run_pipeline(str(self.onverse_dir / "client/masterserver/ui/masterConnectDlg.gui"), output_dir=str(self.output_dir / "source_commands"), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(source_res["ok"], "Source tab completion remains blocking")
        self.assertTrue(any(d.get("rule") == "unimplemented_behavioral_property" for d in source_res["diagnostics"]))

    # Gate H2: String escaping and semicolon inside string literals
    def test_string_escapes_and_semicolons(self):
        src = r"""
        new GuiTextCtrl(TestEscape) {
            text = "Semi; inside string; literal";
            command = "call(\"arg\");";
        };
        """
        temp_gui = self.output_dir / "escape.gui"
        temp_gui.write_text(src, encoding="utf-8")

        res = run_pipeline(str(temp_gui), output_dir=str(self.output_dir), base_project_dir=str(GODOT_PORT_DIR))
        self.assertTrue(res["ok"])
        with open(res["generated_scenes"][0]["scene_path"], "r", encoding="utf-8") as f:
            tscn = f.read()
        self.assertIn('text = "Semi; inside string; literal"', tscn)

    # Gate H4: Malformed geometry vector arity and non-numeric handling
    def test_malformed_vector_handling(self):
        # 1. Non-numeric vector
        bad_vec_src = """
        new GuiControl(BadVec) {
            position = "oops 10";
            Extent = "200 100";
        };
        """
        temp_gui1 = self.output_dir / "bad_vec.gui"
        temp_gui1.write_text(bad_vec_src, encoding="utf-8")

        res1 = run_pipeline(str(temp_gui1), output_dir=str(self.output_dir), base_project_dir=str(GODOT_PORT_DIR))
        geo_errs = [d for d in res1["diagnostics"] if d["rule"] == "non_numeric_vector_component"]
        self.assertGreater(len(geo_errs), 0, "Must emit non_numeric_vector_component diagnostic")
        self.assertEqual(geo_errs[0]["line"], 3)

        # 2. Wrong arity vector
        bad_arity_src = """
        new GuiControl(BadArity) {
            position = "10";
            Extent = "200 100 50";
        };
        """
        temp_gui2 = self.output_dir / "bad_arity.gui"
        temp_gui2.write_text(bad_arity_src, encoding="utf-8")

        res2 = run_pipeline(str(temp_gui2), output_dir=str(self.output_dir), base_project_dir=str(GODOT_PORT_DIR))
        arity_errs = [d for d in res2["diagnostics"] if d["rule"] == "malformed_geometry_vector"]
        self.assertGreater(len(arity_errs), 0, "Must emit malformed_geometry_vector diagnostic")

    # Gate H4: Unclassified property triggers diagnostic
    def test_unclassified_property_diagnostic(self):
        bad_prop_src = """
        new GuiControl(BadProp) {
            completelyUnclassifiedRogueProperty = "rogue";
        };
        """
        temp_gui = self.output_dir / "bad_prop.gui"
        temp_gui.write_text(bad_prop_src, encoding="utf-8")

        res = run_pipeline(str(temp_gui), output_dir=str(self.output_dir), base_project_dir=str(GODOT_PORT_DIR))
        unclass_errs = [d for d in res["diagnostics"] if d["rule"] == "unclassified_property"]
        self.assertGreater(len(unclass_errs), 0, "Unclassified property must emit error diagnostic")
        self.assertFalse(res["ok"], "Unclassified property must fail strict conversion status")

    # Gate H6: Parent-relative geometry translation accuracy
    def test_parent_relative_geometry_translation(self):
        left, top, right, bottom = FIXTURE_PROFILE[PROFILE]["window_offsets"]
        temp_gui = self.output_dir / "geometry.gui"
        temp_gui.write_text(f'new GuiControl(Root) {{ extent = "500 400"; new GuiTextCtrl(Child) {{ position = "{left} {top}"; extent = "{right-left} {bottom-top}"; }}; }};', encoding="utf-8")
        res = run_pipeline(str(temp_gui), output_dir=str(self.output_dir), base_project_dir=str(GODOT_PORT_DIR))
        with open(res["generated_scenes"][0]["scene_path"], "r", encoding="utf-8") as f:
            tscn = f.read()

        for name, expected in (("left", left), ("top", top), ("right", right), ("bottom", bottom)):
            self.assertIn(f"offset_{name} = {expected}", tscn)

    # Gate H1 & EH-C01: Escaped quotes followed by adjacent property loads in Godot
    def test_escaped_quote_and_adjacent_property_godot_load(self):
        src = r'''
        new GuiTextCtrl(EscapeNode) {
            text = "He said \"hello\"";
            internalName = "MyNode";
            command = "echo(\"yes\");";
        };
        '''
        temp_gui = self.output_dir / "escaped_prop.gui"
        temp_gui.write_text(src, encoding="utf-8")
        res = run_pipeline(str(temp_gui), output_dir=str(self.output_dir), base_project_dir=str(GODOT_PORT_DIR))
        self.assertTrue(res["ok"])
        scene_file = res["generated_scenes"][0]["scene_path"]
        import subprocess
        check_gd = self.output_dir / "verify_escape.gd"
        check_gd.write_text(
            f'extends SceneTree\nfunc _init():\n\tvar n = load("{scene_file}").instantiate()\n\tprint(JSON.stringify({{"text": n.text, "cmd": n.get_meta("torque_command") if n.has_meta("torque_command") else null}}))\n\tn.free()\n\tquit()\n',
            encoding="utf-8"
        )
        proc = subprocess.run(
            ["godot", "--headless", "--path", str(GODOT_PORT_DIR), "--script", str(check_gd)],
            capture_output=True, text=True, timeout=15
        )
        self.assertEqual(proc.returncode, 0)
        self.assertIn('"text":"He said \\"hello\\""', proc.stdout)
        self.assertIn('"cmd":"echo(\\"yes\\");"', proc.stdout)

    # Gate H2 & EH-C02: Strict unknown profile attribute failure
    def test_unknown_profile_property_fails(self):
        src = """
        //--- PROFILE DECLARATION ---
        new GuiControlProfile(BadProfile) {
            fillColor = "0 0 0 0";
            completelyRogueProfileKey = "bad";
        };
        """
        temp_gui = self.output_dir / "bad_prof.gui"
        temp_gui.write_text(src, encoding="utf-8")
        res = run_pipeline(str(temp_gui), output_dir=str(self.output_dir), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res["ok"], "Unknown profile property must fail strict conversion")
        errs = [d for d in res["diagnostics"] if d["code"] == "SEM-003"]
        self.assertGreater(len(errs), 0, "Must emit SEM-003 error for unknown profile property")

    # Gate H2 & EH-C02: Lowercase command properties serialized as metadata
    def test_lowercase_command_metadata(self):
        src = """
        new GuiButtonCtrl(BtnCmd) {
            command = "doAction();";
            altcommand = "doAlt();";
            rightmousecommand = "doRight();";
            closecommand = "doClose();";
        };
        """
        temp_gui = self.output_dir / "cmd_case.gui"
        temp_gui.write_text(src, encoding="utf-8")
        res = run_pipeline(str(temp_gui), output_dir=str(self.output_dir), base_project_dir=str(GODOT_PORT_DIR))
        self.assertTrue(res["ok"])
        scene_text = Path(res["generated_scenes"][0]["scene_path"]).read_text(encoding="utf-8")
        self.assertIn('metadata/torque_command = "doAction();"', scene_text)
        self.assertIn('metadata/torque_altcommand = "doAlt();"', scene_text)
        self.assertIn('metadata/torque_rightmousecommand = "doRight();"', scene_text)
        self.assertIn('metadata/torque_closecommand = "doClose();"', scene_text)

    # Gate H2 & EH-C02: Justify and maxLength mapping
    def test_justify_and_max_length_emission(self):
        src = """
        new GuiTextCtrl(JustText) {
            text = "Centered";
            justify = "center";
        };
        new GuiTextEditCtrl(MaxEdit) {
            maxLength = "64";
        };
        """
        temp_gui = self.output_dir / "attrs.gui"
        temp_gui.write_text(src, encoding="utf-8")
        res = run_pipeline(str(temp_gui), output_dir=str(self.output_dir), base_project_dir=str(GODOT_PORT_DIR))
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["generated_scenes"]), 2)
        just_scene = Path(res["generated_scenes"][0]["scene_path"]).read_text(encoding="utf-8")
        max_scene = Path(res["generated_scenes"][1]["scene_path"]).read_text(encoding="utf-8")
        self.assertIn("horizontal_alignment = 1", just_scene)
        self.assertIn("max_length = 64", max_scene)

    # Gate H3 & EH-C04: Full 5-fixture determinism measured in test
    def test_full_corpus_determinism_measured(self):
        fixture_paths = [
            self.onverse_dir / "client/masterserver/ui/masterConnectDlg.gui",
            self.onverse_dir / "client/ui/mainMenu.gui",
            self.onverse_dir / "client/ui/SplashScreen.gui",
            self.onverse_dir / "client/gameMode/ui/FadingText.gui",
            self.onverse_dir / "client/gameMode/ui/inGameUI.gui"
        ]
        dir_a = self.output_dir / "trial_a"
        dir_b = self.output_dir / "trial_b"
        for f_path in fixture_paths:
            res_a = run_pipeline(str(f_path), output_dir=str(dir_a), base_project_dir=str(GODOT_PORT_DIR))
            res_b = run_pipeline(str(f_path), output_dir=str(dir_b), base_project_dir=str(GODOT_PORT_DIR))
            with open(res_a["ir_file"], "rb") as fa, open(res_b["ir_file"], "rb") as fb:
                self.assertEqual(fa.read(), fb.read(), f"IR mismatch on {f_path.name}")
            for sc_a, sc_b in zip(res_a["generated_scenes"], res_b["generated_scenes"]):
                with open(sc_a["scene_path"], "rb") as fa, open(sc_b["scene_path"], "rb") as fb:
                    self.assertEqual(fa.read(), fb.read(), f"Scene mismatch on {sc_a['scene_name']}")

    # Gate H4 & EH-C03: Negative extent emits GEO-003 and fails
    def test_negative_extent_emits_error(self):
        src = """
        new GuiControl(NegExt) {
            position = "0 0";
            Extent = "-50 100";
        };
        """
        temp_gui = self.output_dir / "neg_ext.gui"
        temp_gui.write_text(src, encoding="utf-8")
        res = run_pipeline(str(temp_gui), output_dir=str(self.output_dir), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res["ok"])
        geo_errs = [d for d in res["diagnostics"] if d["code"] == "GEO-003"]
        self.assertGreater(len(geo_errs), 0, "Must emit GEO-003 for negative extent")

    # Gate H4 & EH-C03: Duplicate scene root collision detection
    def test_duplicate_root_collision_detection(self):
        src = """
        new GuiControl(SameName) {
            position = "0 0";
            Extent = "100 100";
        };
        new GuiControl(SameName) {
            position = "0 0";
            Extent = "100 100";
        };
        """
        temp_gui = self.output_dir / "collision.gui"
        temp_gui.write_text(src, encoding="utf-8")
        res = run_pipeline(str(temp_gui), output_dir=str(self.output_dir), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res["ok"], "Duplicate root scene names must fail")
        cli_errs = [d for d in res["diagnostics"] if d["code"] == "CLI-001"]
        self.assertGreater(len(cli_errs), 0, "Must emit CLI-001 collision error")

    # Gate H4 & EH-C03: Subprocess nonzero CLI exit on error
    def test_cli_nonzero_exit_code_on_error(self):
        import subprocess
        bad_src = """
        new GuiControl(Bad) {
            unknownRogueField = "bad";
        };
        """
        temp_gui = self.output_dir / "bad_cli.gui"
        temp_gui.write_text(bad_src, encoding="utf-8")
        cli_script = TOOLS_DIR / "gui_converter_pilot.py"
        proc = subprocess.run(
            [sys.executable, str(cli_script), str(temp_gui), str(self.output_dir)],
            capture_output=True, text=True
        )
        self.assertEqual(proc.returncode, 1, "CLI must exit with code 1 on conversion error")

    # Gate H4 & EH-C03: Atomic writes - no scenes written when conversion has error
    def test_atomic_writes_no_scenes_on_error(self):
        bad_src = """
        new GuiControl(BadAtomic) {
            completelyUnclassifiedRogueProperty = "rogue";
        };
        """
        temp_gui = self.output_dir / "bad_atomic.gui"
        temp_gui.write_text(bad_src, encoding="utf-8")
        out_sub = self.output_dir / "atomic_out"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res["ok"])
        scenes_dir = out_sub / "scenes"
        if scenes_dir.exists():
            emitted = list(scenes_dir.glob("*.tscn"))
            self.assertEqual(len(emitted), 0, "No .tscn files may be published on conversion failure")

    # H004 / Gate H1 & H4: Merged assignments boundary hardening
    def test_malformed_merged_assignments_fails_closed(self):
        src = 'new GuiTextCtrl(Merged) { text = "Hello" visible = "0"; };'
        temp_gui = self.output_dir / "merged.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "merged_out"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res["ok"], "Merged assignments without semicolon must fail")
        errs = [d for d in res["diagnostics"] if d.get("code") == "SYN-008"]
        self.assertEqual(len(errs), 1, "Must emit exactly one SYN-008 merged assignment error")
        self.assertEqual(errs[0]["rule"], "merged_property_assignment")
        self.assertGreater(errs[0]["line"], 0)
        self.assertGreater(errs[0]["col"], 0)
        # Confirm both properties were retained in AST rather than swallowed
        with open(res["ir_file"], "r", encoding="utf-8") as f:
            ir_data = json.load(f)
        root_props = [a["property"] for a in ir_data["gui_roots"][0]["assignments"]]
        self.assertIn("text", root_props)
        self.assertIn("visible", root_props)
        # Zero scenes published on error
        scenes_dir = out_sub / "scenes"
        if scenes_dir.exists():
            self.assertEqual(len(list(scenes_dir.glob("*.tscn"))), 0)
        # Subprocess CLI exit code 1
        cli_script = TOOLS_DIR / "gui_converter_pilot.py"
        proc = subprocess.run([sys.executable, str(cli_script), str(temp_gui), str(out_sub)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, "CLI must exit with code 1 on merged assignment error")

    # H004 / Gate H1 & H4: Missing assignment operator fails closed
    def test_missing_assignment_operator_fails_closed(self):
        src = 'new GuiTextCtrl(Dropped) { text "Hello"; visible = "0"; };'
        temp_gui = self.output_dir / "dropped.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "dropped_out"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res["ok"], "Missing assignment operator must fail")
        errs = [d for d in res["diagnostics"] if d.get("code") == "SYN-010"]
        self.assertEqual(len(errs), 1, "Must emit exactly one SYN-010 missing assignment operator error")
        self.assertEqual(errs[0]["rule"], "missing_assignment_operator")
        self.assertGreater(errs[0]["line"], 0)
        self.assertGreater(errs[0]["col"], 0)
        scenes_dir = out_sub / "scenes"
        if scenes_dir.exists():
            self.assertEqual(len(list(scenes_dir.glob("*.tscn"))), 0)
        cli_script = TOOLS_DIR / "gui_converter_pilot.py"
        proc = subprocess.run([sys.executable, str(cli_script), str(temp_gui), str(out_sub)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, "CLI must exit with code 1 on missing assignment operator")

    # H004 / Gate H1 & H2: Valid semicolon inside quoted value preserves distinct records
    def test_semicolon_inside_quoted_value_remains_valid(self):
        src = 'new GuiTextCtrl(Valid) { text = "One; two"; visible = "0"; };'
        temp_gui = self.output_dir / "valid_semi.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "valid_semi_out"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertTrue(res["ok"], "Valid semicolon inside quoted value must succeed")
        self.assertEqual(len([d for d in res["diagnostics"] if d["severity"] == "error"]), 0)
        with open(res["ir_file"], "r", encoding="utf-8") as f:
            ir_data = json.load(f)
        assignments = ir_data["gui_roots"][0]["assignments"]
        self.assertEqual(len(assignments), 2, "Must preserve exactly two distinct assignments")
        self.assertEqual(assignments[0]["property"], "text")
        self.assertEqual(assignments[0]["decoded_value"], "One; two")
        self.assertEqual(assignments[1]["property"], "visible")
        self.assertEqual(assignments[1]["decoded_value"], "0")
        self.assertEqual(len(res["generated_scenes"]), 1)
        sc_text = Path(res["generated_scenes"][0]["scene_path"]).read_text(encoding="utf-8")
        self.assertIn('text = "One; two"', sc_text)
        self.assertIn('visible = false', sc_text)

    # H004 / Gate H1: Escaped quotes and backslashes with adjacent valid field
    def test_escaped_quotes_and_backslashes_with_adjacent_assignment(self):
        src = r"""new GuiTextCtrl(Escaped) { text = "He said \"hello\""; visible = "1"; };"""
        temp_gui = self.output_dir / "escaped_adj.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "escaped_adj_out"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertTrue(res["ok"])
        self.assertEqual(len([d for d in res["diagnostics"] if d["severity"] == "error"]), 0)
        with open(res["ir_file"], "r", encoding="utf-8") as f:
            ir_data = json.load(f)
        assignments = ir_data["gui_roots"][0]["assignments"]
        self.assertEqual(len(assignments), 2)
        self.assertEqual(assignments[0]["property"], "text")
        self.assertEqual(assignments[1]["property"], "visible")
        sc_path = res["generated_scenes"][0]["scene_path"]
        self.assertTrue(Path(sc_path).exists())

    # H004 / Gate H4: Mixed valid root followed by malformed root fails closed atomically
    def test_mixed_valid_and_malformed_roots_atomicity(self):
        src = """
        new GuiTextCtrl(ValidRoot) { text = "Valid"; visible = "1"; };
        new GuiTextCtrl(BadRoot) { text = "Broken" visible = "0"; };
        """
        temp_gui = self.output_dir / "mixed_roots.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "mixed_roots_out"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res["ok"], "File with malformed second root must fail")
        errs = [d for d in res["diagnostics"] if d.get("code") == "SYN-008"]
        self.assertEqual(len(errs), 1)
        # Atomicity check: zero scenes written on disk, not even for ValidRoot
        scenes_dir = out_sub / "scenes"
        if scenes_dir.exists():
            self.assertEqual(len(list(scenes_dir.glob("*.tscn"))), 0, "ValidRoot must NOT be published if BadRoot fails")
        cli_script = TOOLS_DIR / "gui_converter_pilot.py"
        proc = subprocess.run([sys.executable, str(cli_script), str(temp_gui), str(out_sub)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, "CLI must exit with code 1 on mixed-root failure")

    # H004 / Gate H4: Empty property value fails closed
    def test_empty_property_value_fails_closed(self):
        src = 'new GuiTextCtrl(Empty) { text = ; visible = "0"; };'
        temp_gui = self.output_dir / "empty_val.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "empty_val_out"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res["ok"])
        errs = [d for d in res["diagnostics"] if d.get("code") == "SYN-007"]
        self.assertGreater(len(errs), 0)
        scenes_dir = out_sub / "scenes"
        if scenes_dir.exists():
            self.assertEqual(len(list(scenes_dir.glob("*.tscn"))), 0)

    # H004 / Gate H4: Trailing unexpected tokens after value fail closed
    def test_trailing_tokens_after_value_fails_closed(self):
        src = 'new GuiTextCtrl(Extra) { text = "Hello" "World"; visible = "0"; };'
        temp_gui = self.output_dir / "extra_val.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "extra_val_out"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res["ok"])
        errs = [d for d in res["diagnostics"] if d.get("code") == "SYN-009"]
        self.assertGreater(len(errs), 0)
        scenes_dir = out_sub / "scenes"
        if scenes_dir.exists():
            self.assertEqual(len(list(scenes_dir.glob("*.tscn"))), 0)

    # H004 / Gate H1: Legal bare properties and unquoted values succeed
    def test_legal_bare_property_shorthand(self):
        src = 'new GuiControl(LegalBare) { canSave; visible = "1"; groupNum = "-1"; };'
        temp_gui = self.output_dir / "bare_legal.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "bare_legal_out"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertTrue(res["ok"])
        self.assertEqual(len([d for d in res["diagnostics"] if d["severity"] == "error"]), 0)
        with open(res["ir_file"], "r", encoding="utf-8") as f:
            ir_data = json.load(f)
        assignments = ir_data["gui_roots"][0]["assignments"]
        self.assertEqual(len(assignments), 3)
        self.assertEqual(assignments[0]["property"], "canSave")
        self.assertEqual(assignments[0]["decoded_value"], "1")

    # H006 / Gate H4: Invalid RHS starter '=' fails closed
    def test_invalid_rhs_second_equals_fails_closed(self):
        src = 'new GuiTextCtrl(Bad1) { text = =; visible = "0"; };'
        temp_gui = self.output_dir / "rhs_eq.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "rhs_eq_out"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res["ok"], "text = =; must fail conversion")
        errs = [d for d in res["diagnostics"] if d.get("code") == "SYN-011"]
        self.assertEqual(len(errs), 1, "Must emit exactly one SYN-011 error")
        self.assertEqual(errs[0]["rule"], "invalid_property_value_token")
        self.assertGreater(errs[0]["line"], 0)
        self.assertGreater(errs[0]["col"], 0)
        # Confirm subsequent assignment is not swallowed
        with open(res["ir_file"], "r", encoding="utf-8") as f:
            ir_data = json.load(f)
        root_props = [a["property"] for a in ir_data["gui_roots"][0]["assignments"]]
        self.assertIn("visible", root_props)
        # Zero scenes published
        scenes_dir = out_sub / "scenes"
        if scenes_dir.exists():
            self.assertEqual(len(list(scenes_dir.glob("*.tscn"))), 0)
        # Subprocess CLI exit code 1
        cli_script = TOOLS_DIR / "gui_converter_pilot.py"
        proc = subprocess.run([sys.executable, str(cli_script), str(temp_gui), str(out_sub)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, "CLI must exit with code 1 on invalid RHS starter '=' ")

    # H006 / Gate H4: Invalid RHS starter ':' fails closed
    def test_invalid_rhs_colon_fails_closed(self):
        src = 'new GuiTextCtrl(Bad2) { text = :; visible = "0"; };'
        temp_gui = self.output_dir / "rhs_colon.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "rhs_colon_out"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res["ok"], "text = :; must fail conversion")
        errs = [d for d in res["diagnostics"] if d.get("code") == "SYN-011"]
        self.assertEqual(len(errs), 1, "Must emit exactly one SYN-011 error")
        self.assertEqual(errs[0]["rule"], "invalid_property_value_token")
        scenes_dir = out_sub / "scenes"
        if scenes_dir.exists():
            self.assertEqual(len(list(scenes_dir.glob("*.tscn"))), 0)
        cli_script = TOOLS_DIR / "gui_converter_pilot.py"
        proc = subprocess.run([sys.executable, str(cli_script), str(temp_gui), str(out_sub)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, "CLI must exit with code 1 on invalid RHS starter ':' ")

    # H006 / Gate H4: Invalid RHS starter ')' fails closed
    def test_invalid_rhs_closing_paren_fails_closed(self):
        src = 'new GuiTextCtrl(Bad3) { text = ); visible = "0"; };'
        temp_gui = self.output_dir / "rhs_paren.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "rhs_paren_out"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res["ok"], "text = ); must fail conversion")
        errs = [d for d in res["diagnostics"] if d.get("code") == "SYN-011"]
        self.assertEqual(len(errs), 1, "Must emit exactly one SYN-011 error")
        self.assertEqual(errs[0]["rule"], "invalid_property_value_token")
        scenes_dir = out_sub / "scenes"
        if scenes_dir.exists():
            self.assertEqual(len(list(scenes_dir.glob("*.tscn"))), 0)
        cli_script = TOOLS_DIR / "gui_converter_pilot.py"
        proc = subprocess.run([sys.executable, str(cli_script), str(temp_gui), str(out_sub)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, "CLI must exit with code 1 on invalid RHS starter ')' ")

    # H006 / Gate H4: Mixed valid root followed by invalid RHS starter root atomicity
    def test_invalid_rhs_mixed_roots_atomicity(self):
        src = """
        new GuiTextCtrl(GoodRoot) { text = "Valid"; visible = "1"; };
        new GuiTextCtrl(BadRoot) { text = =; visible = "0"; };
        """
        temp_gui = self.output_dir / "mixed_rhs.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "mixed_rhs_out"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res["ok"], "File with invalid RHS root must fail")
        errs = [d for d in res["diagnostics"] if d.get("code") == "SYN-011"]
        self.assertEqual(len(errs), 1)
        scenes_dir = out_sub / "scenes"
        if scenes_dir.exists():
            self.assertEqual(len(list(scenes_dir.glob("*.tscn"))), 0, "Zero scenes may be published when one root has invalid RHS starter")
        cli_script = TOOLS_DIR / "gui_converter_pilot.py"
        proc = subprocess.run([sys.executable, str(cli_script), str(temp_gui), str(out_sub)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, "CLI must exit with code 1 on mixed-root invalid RHS")

    # H006 / Gate H1: Supported unquoted identifier/numeric value succeeds
    def test_supported_unquoted_rhs_value_succeeds(self):
        src = 'new GuiControl(Unquoted) { Profile = GuiDefaultProfile; canSave = 1; };'
        temp_gui = self.output_dir / "unquoted.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "unquoted_out"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertTrue(res["ok"], "Supported unquoted identifier and numeric values must succeed")
        self.assertEqual(len([d for d in res["diagnostics"] if d["severity"] == "error"]), 0)
        with open(res["ir_file"], "r", encoding="utf-8") as f:
            ir_data = json.load(f)
        assignments = ir_data["gui_roots"][0]["assignments"]
        self.assertEqual(len(assignments), 2)
        self.assertEqual(assignments[0]["property"], "Profile")
        self.assertEqual(assignments[0]["decoded_value"], "GuiDefaultProfile")
        self.assertEqual(assignments[1]["property"], "canSave")
        self.assertEqual(assignments[1]["decoded_value"], "1")

    # H008 / Gate H4: Non-finite extent with 'inf' fails closed
    def test_non_finite_extent_infinity_fails_closed(self):
        src = 'new GuiControl(BadInfinity) { position = "0 0"; extent = "inf 30"; };'
        temp_gui = self.output_dir / "bad_inf.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "bad_inf_out"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res["ok"], "extent = 'inf 30' must fail conversion")
        errs = [d for d in res["diagnostics"] if d.get("code") == "GEO-004"]
        self.assertEqual(len(errs), 1, "Must emit exactly one GEO-004 error")
        self.assertEqual(errs[0]["rule"], "non_finite_vector_component")
        self.assertGreater(errs[0]["line"], 0)
        # Verify original ordered IR retains the problematic source property lexeme
        with open(res["ir_file"], "r", encoding="utf-8") as f:
            ir_data = json.load(f)
        ext_assign = [a for a in ir_data["gui_roots"][0]["assignments"] if a["property"].lower() == "extent"][0]
        self.assertEqual(ext_assign["raw_lexeme"], '"inf 30"')
        # Zero scenes published
        scenes_dir = out_sub / "scenes"
        if scenes_dir.exists():
            self.assertEqual(len(list(scenes_dir.glob("*.tscn"))), 0)
        # Subprocess CLI exit code 1
        cli_script = TOOLS_DIR / "gui_converter_pilot.py"
        proc = subprocess.run([sys.executable, str(cli_script), str(temp_gui), str(out_sub)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, "CLI must exit with code 1 on non-finite extent")

    # H008 / Gate H4: Non-finite position with 'nan' fails closed
    def test_non_finite_position_nan_fails_closed(self):
        src = 'new GuiControl(BadNan) { position = "nan 5"; extent = "100 30"; };'
        temp_gui = self.output_dir / "bad_nan.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "bad_nan_out"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res["ok"], "position = 'nan 5' must fail conversion")
        errs = [d for d in res["diagnostics"] if d.get("code") == "GEO-004"]
        self.assertEqual(len(errs), 1, "Must emit exactly one GEO-004 error")
        self.assertEqual(errs[0]["rule"], "non_finite_vector_component")
        scenes_dir = out_sub / "scenes"
        if scenes_dir.exists():
            self.assertEqual(len(list(scenes_dir.glob("*.tscn"))), 0)
        cli_script = TOOLS_DIR / "gui_converter_pilot.py"
        proc = subprocess.run([sys.executable, str(cli_script), str(temp_gui), str(out_sub)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, "CLI must exit with code 1 on non-finite position")

    # H008 / Gate H4: Exponent overflow ('1e309') and negative infinity ('-inf') fail closed as GEO-004
    def test_non_finite_overflow_and_negative_inf_fails_closed(self):
        src_overflow = 'new GuiControl(BadOver) { position = "0 0"; extent = "1e309 30"; };'
        temp_gui1 = self.output_dir / "bad_over.gui"
        temp_gui1.write_text(src_overflow, encoding="utf-8")
        res1 = run_pipeline(str(temp_gui1), output_dir=str(self.output_dir / "out1"), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res1["ok"])
        errs1 = [d for d in res1["diagnostics"] if d.get("code") == "GEO-004"]
        self.assertEqual(len(errs1), 1, "1e309 overflow must emit GEO-004")

        src_neginf = 'new GuiControl(BadNegInf) { position = "0 0"; extent = "-inf 30"; };'
        temp_gui2 = self.output_dir / "bad_neginf.gui"
        temp_gui2.write_text(src_neginf, encoding="utf-8")
        res2 = run_pipeline(str(temp_gui2), output_dir=str(self.output_dir / "out2"), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res2["ok"])
        errs2 = [d for d in res2["diagnostics"] if d.get("code") == "GEO-004"]
        self.assertEqual(len(errs2), 1, "-inf must emit GEO-004, not GEO-003")
        self.assertEqual(len([d for d in res2["diagnostics"] if d.get("code") == "GEO-003"]), 0)

    # H008 / Gate H4: Nested child non-finite position fails closed
    def test_nested_child_non_finite_position_fails_closed(self):
        src = """
        new GuiControl(Root) {
            position = "0 0";
            extent = "200 200";
            new GuiControl(Child) {
                position = "10 nan";
                extent = "50 50";
            };
        };
        """
        temp_gui = self.output_dir / "child_nan.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "child_nan_out"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res["ok"])
        errs = [d for d in res["diagnostics"] if d.get("code") == "GEO-004"]
        self.assertEqual(len(errs), 1, "Child non-finite position must emit GEO-004")
        scenes_dir = out_sub / "scenes"
        if scenes_dir.exists():
            self.assertEqual(len(list(scenes_dir.glob("*.tscn"))), 0)

    # H008 / Gate H4: Mixed valid root followed by non-finite vector root atomicity
    def test_non_finite_mixed_roots_atomicity(self):
        src = """
        new GuiControl(Good) { position = "0 0"; extent = "100 100"; };
        new GuiControl(Bad) { position = "0 0"; extent = "inf 30"; };
        """
        temp_gui = self.output_dir / "mixed_geom.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "mixed_geom_out"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res["ok"])
        errs = [d for d in res["diagnostics"] if d.get("code") == "GEO-004"]
        self.assertEqual(len(errs), 1)
        # Atomicity check: zero scenes written on disk, not even for Good
        scenes_dir = out_sub / "scenes"
        if scenes_dir.exists():
            self.assertEqual(len(list(scenes_dir.glob("*.tscn"))), 0, "Good root must NOT be published if Bad root has non-finite extent")
        cli_script = TOOLS_DIR / "gui_converter_pilot.py"
        proc = subprocess.run([sys.executable, str(cli_script), str(temp_gui), str(out_sub)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, "CLI must exit with code 1 on mixed-root non-finite failure")

    # H008 / Gate H1: Positive controls: finite scientific notation, finite negative positions, and GEO-001/002/003
    def test_positive_finite_vectors_and_original_geo_protections(self):
        # 1. Finite scientific notation
        src_exp = 'new GuiControl(Exp) { position = "1.5e2 3e1"; extent = "2e2 1e2"; };'
        temp_gui1 = self.output_dir / "exp.gui"
        temp_gui1.write_text(src_exp, encoding="utf-8")
        res1 = run_pipeline(str(temp_gui1), output_dir=str(self.output_dir / "out_exp"), base_project_dir=str(GODOT_PORT_DIR))
        self.assertTrue(res1["ok"], "Finite scientific notation must succeed")
        self.assertEqual(len([d for d in res1["diagnostics"] if d["severity"] == "error"]), 0)

        # 2. Finite negative position coordinates
        src_neg_pos = 'new GuiControl(NegPos) { position = "-15.5 -20.0"; extent = "100 100"; };'
        temp_gui2 = self.output_dir / "neg_pos.gui"
        temp_gui2.write_text(src_neg_pos, encoding="utf-8")
        res2 = run_pipeline(str(temp_gui2), output_dir=str(self.output_dir / "out_neg_pos"), base_project_dir=str(GODOT_PORT_DIR))
        self.assertTrue(res2["ok"], "Finite negative position coordinates must succeed")
        self.assertEqual(len([d for d in res2["diagnostics"] if d["severity"] == "error"]), 0)

        # 3. Finite negative extent still correctly triggers GEO-003
        src_neg_ext = 'new GuiControl(NegExt) { position = "0 0"; extent = "-50 100"; };'
        temp_gui3 = self.output_dir / "neg_ext.gui"
        temp_gui3.write_text(src_neg_ext, encoding="utf-8")
        res3 = run_pipeline(str(temp_gui3), output_dir=str(self.output_dir / "out_neg_ext"), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res3["ok"])
        errs3 = [d for d in res3["diagnostics"] if d.get("code") == "GEO-003"]
        self.assertEqual(len(errs3), 1, "Finite negative extent must emit GEO-003")

    # H010 / Gate H4: Derived geometry offset overflow on both axes fails closed
    def test_derived_geometry_overflow_both_axes_fails_closed(self):
        src = """
        new GuiControl(Root) {
            position = "0 0";
            extent = "100 100";
            new GuiControl(Child) {
                position = "1e308 1e308";
                extent = "1e308 1e308";
            };
        };
        """
        temp_gui = self.output_dir / "overflow_both.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "out_overflow_both"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res["ok"], "Derived offset overflow must fail conversion")
        errs = [d for d in res["diagnostics"] if d.get("code") == "GEO-005"]
        self.assertEqual(len(errs), 1, "Must emit exactly one GEO-005 error")
        self.assertEqual(errs[0]["rule"], "derived_geometry_overflow")
        self.assertIn("offset_right", errs[0]["message"])
        self.assertIn("offset_bottom", errs[0]["message"])
        self.assertGreater(errs[0]["line"], 0)
        # Verify raw input lexemes are retained in IR
        with open(res["ir_file"], "r", encoding="utf-8") as f:
            ir_data = json.load(f)
        child = ir_data["gui_roots"][0]["children"][0]
        child_pos = [a for a in child["assignments"] if a["property"].lower() == "position"][0]
        child_ext = [a for a in child["assignments"] if a["property"].lower() == "extent"][0]
        self.assertEqual(child_pos["raw_lexeme"], '"1e308 1e308"')
        self.assertEqual(child_ext["raw_lexeme"], '"1e308 1e308"')
        # Zero scenes published
        scenes_dir = out_sub / "scenes"
        if scenes_dir.exists():
            self.assertEqual(len(list(scenes_dir.glob("*.tscn"))), 0)
        # Subprocess CLI exit code 1
        cli_script = TOOLS_DIR / "gui_converter_pilot.py"
        proc = subprocess.run([sys.executable, str(cli_script), str(temp_gui), str(out_sub)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, "CLI must exit with code 1 on derived geometry overflow")

    # H010 / Gate H4: Single-axis derived geometry overflow (right-only and bottom-only)
    def test_derived_geometry_overflow_single_axis_fails_closed(self):
        # 1. Right-only overflow
        src_r = """
        new GuiControl(Root) {
            position = "0 0";
            extent = "100 100";
            new GuiControl(ChildR) {
                position = "1e308 10";
                extent = "1e308 20";
            };
        };
        """
        temp_gui_r = self.output_dir / "overflow_r.gui"
        temp_gui_r.write_text(src_r, encoding="utf-8")
        out_sub_r = self.output_dir / "out_overflow_r"
        res_r = run_pipeline(str(temp_gui_r), output_dir=str(out_sub_r), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res_r["ok"])
        errs_r = [d for d in res_r["diagnostics"] if d.get("code") == "GEO-005"]
        self.assertEqual(len(errs_r), 1)
        self.assertIn("offset_right", errs_r[0]["message"])
        self.assertNotIn("offset_bottom", errs_r[0]["message"])
        if (out_sub_r / "scenes").exists():
            self.assertEqual(len(list((out_sub_r / "scenes").glob("*.tscn"))), 0)

        # 2. Bottom-only overflow
        src_b = """
        new GuiControl(Root) {
            position = "0 0";
            extent = "100 100";
            new GuiControl(ChildB) {
                position = "10 1e308";
                extent = "20 1e308";
            };
        };
        """
        temp_gui_b = self.output_dir / "overflow_b.gui"
        temp_gui_b.write_text(src_b, encoding="utf-8")
        out_sub_b = self.output_dir / "out_overflow_b"
        res_b = run_pipeline(str(temp_gui_b), output_dir=str(out_sub_b), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res_b["ok"])
        errs_b = [d for d in res_b["diagnostics"] if d.get("code") == "GEO-005"]
        self.assertEqual(len(errs_b), 1)
        self.assertIn("offset_bottom", errs_b[0]["message"])
        self.assertNotIn("offset_right", errs_b[0]["message"])
        if (out_sub_b / "scenes").exists():
            self.assertEqual(len(list((out_sub_b / "scenes").glob("*.tscn"))), 0)

    # H010 / Gate H1 & H4: Valid finite derived offsets and negative positions succeed
    def test_derived_geometry_valid_finite_and_negative_positions_succeed(self):
        src = """
        new GuiControl(Root) {
            position = "0 0";
            extent = "500 500";
            new GuiControl(Child1) {
                position = "100 100";
                extent = "200 100";
            };
            new GuiControl(Child2) {
                position = "-10 -20";
                extent = "100 100";
            };
        };
        """
        temp_gui = self.output_dir / "valid_derived.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "out_valid_derived"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertTrue(res["ok"])
        self.assertEqual(len([d for d in res["diagnostics"] if d["severity"] == "error"]), 0)
        sc_path = Path(res["generated_scenes"][0]["scene_path"])
        content = sc_path.read_text(encoding="utf-8")
        # Child1 exact derived offsets: 100 + 200 = 300, 100 + 100 = 200
        self.assertIn("offset_right = 300.0", content)
        self.assertIn("offset_bottom = 200.0", content)
        # Child2 exact derived offsets: -10 + 100 = 90, -20 + 100 = 80
        self.assertIn("offset_left = -10.0", content)
        self.assertIn("offset_top = -20.0", content)
        self.assertIn("offset_right = 90.0", content)
        self.assertIn("offset_bottom = 80.0", content)

    # H010 / Gate H4: Mixed valid root followed by derived overflow root atomicity
    def test_derived_geometry_overflow_mixed_roots_atomicity(self):
        src = """
        new GuiControl(GoodRoot) {
            position = "0 0";
            extent = "100 100";
        };
        new GuiControl(BadRoot) {
            position = "0 0";
            extent = "100 100";
            new GuiControl(Child) {
                position = "1e308 1e308";
                extent = "1e308 1e308";
            };
        };
        """
        temp_gui = self.output_dir / "mixed_derived.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "out_mixed_derived"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res["ok"])
        errs = [d for d in res["diagnostics"] if d.get("code") == "GEO-005"]
        self.assertEqual(len(errs), 1)
        # Atomicity check: zero scenes written on disk, not even for GoodRoot
        scenes_dir = out_sub / "scenes"
        if scenes_dir.exists():
            self.assertEqual(len(list(scenes_dir.glob("*.tscn"))), 0, "GoodRoot must NOT be published if BadRoot has derived overflow")
        cli_script = TOOLS_DIR / "gui_converter_pilot.py"
        proc = subprocess.run([sys.executable, str(cli_script), str(temp_gui), str(out_sub)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, "CLI must exit with code 1 on mixed-root derived overflow")

    # H013 / Gate H4: Exact duplicate sibling node name fails closed
    def test_exact_sibling_name_collision_fails_closed(self):
        src = """
        new GuiControl(Root) {
            extent = "200 200";
            new GuiTextCtrl(Dup) { text = "A"; };
            new GuiTextCtrl(Dup) { text = "B"; };
        };
        """
        temp_gui = self.output_dir / "dup_exact.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "out_dup_exact"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res["ok"], "Duplicate sibling name must fail conversion")
        errs = [d for d in res["diagnostics"] if d.get("code") == "CLI-002"]
        self.assertEqual(len(errs), 1, "Must emit exactly one CLI-002 error")
        self.assertEqual(errs[0]["rule"], "sibling_node_path_collision")
        self.assertGreater(errs[0]["line"], 0)
        # Verify full IR retains both original controls and their properties
        with open(res["ir_file"], "r", encoding="utf-8") as f:
            ir_data = json.load(f)
        children = ir_data["gui_roots"][0]["children"]
        self.assertEqual(len(children), 2, "Both controls must be retained in IR")
        self.assertEqual(children[0]["assignments"][0]["decoded_value"], "A")
        self.assertEqual(children[1]["assignments"][0]["decoded_value"], "B")
        # Zero scenes published
        scenes_dir = out_sub / "scenes"
        if scenes_dir.exists():
            self.assertEqual(len(list(scenes_dir.glob("*.tscn"))), 0)
        # Subprocess CLI exit code 1
        cli_script = TOOLS_DIR / "gui_converter_pilot.py"
        proc = subprocess.run([sys.executable, str(cli_script), str(temp_gui), str(out_sub)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, "CLI must exit with code 1 on sibling collision")

    # H013 / Gate H4: Normalized sibling name collision fails closed
    def test_normalized_sibling_name_collision_fails_closed(self):
        src = """
        new GuiControl(Root) {
            extent = "200 200";
            new GuiTextCtrl("A.B") { text = "A"; };
            new GuiTextCtrl("A_B") { text = "B"; };
        };
        """
        temp_gui = self.output_dir / "dup_norm.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "out_dup_norm"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res["ok"], "Normalized colliding sibling names must fail conversion")
        errs = [d for d in res["diagnostics"] if d.get("code") == "CLI-002"]
        self.assertEqual(len(errs), 1)
        self.assertIn("A_B", errs[0]["message"])
        if (out_sub / "scenes").exists():
            self.assertEqual(len(list((out_sub / "scenes").glob("*.tscn"))), 0)
        cli_script = TOOLS_DIR / "gui_converter_pilot.py"
        proc = subprocess.run([sys.executable, str(cli_script), str(temp_gui), str(out_sub)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, "CLI must exit with code 1 on normalized sibling collision")

    # H013 / Gate H1 & H4: Same leaf name under different parents succeeds
    def test_same_name_different_parents_succeeds(self):
        src = """
        new GuiControl(Root) {
            new GuiControl(Container1) {
                new GuiTextCtrl(TextItem) { text = "First"; };
            };
            new GuiControl(Container2) {
                new GuiTextCtrl(TextItem) { text = "Second"; };
            };
        };
        """
        temp_gui = self.output_dir / "diff_parents.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "out_diff_parents"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertTrue(res["ok"], "Same leaf name under different parents must succeed")
        self.assertEqual(len([d for d in res["diagnostics"] if d["severity"] == "error"]), 0)
        sc_path = Path(res["generated_scenes"][0]["scene_path"])
        content = sc_path.read_text(encoding="utf-8")
        self.assertIn('[node name="TextItem" type="Label" parent="./Container1"]', content)
        self.assertIn('[node name="TextItem" type="Label" parent="./Container2"]', content)

    # H013 / Gate H1 & H4: Same name across separate scene roots succeeds
    def test_same_name_separate_roots_succeeds(self):
        src = """
        new GuiControl(Root1) {
            new GuiTextCtrl(SharedName) { text = "One"; };
        };
        new GuiControl(Root2) {
            new GuiTextCtrl(SharedName) { text = "Two"; };
        };
        """
        temp_gui = self.output_dir / "diff_roots.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "out_diff_roots"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertTrue(res["ok"], "Same name across separate roots must succeed")
        self.assertEqual(len(res["generated_scenes"]), 2)
        self.assertEqual(len([d for d in res["diagnostics"] if d["severity"] == "error"]), 0)

    # H013 / Gate H4: Sibling collision multi-root atomicity
    def test_sibling_collision_multi_root_atomicity(self):
        src = """
        new GuiControl(ValidRoot) {
            new GuiTextCtrl(Good) { text = "Valid"; };
        };
        new GuiControl(BadRoot) {
            new GuiTextCtrl(Dup) { text = "A"; };
            new GuiTextCtrl(Dup) { text = "B"; };
        };
        """
        temp_gui = self.output_dir / "mixed_atomicity.gui"
        temp_gui.write_text(src, encoding="utf-8")
        out_sub = self.output_dir / "out_mixed_atomicity"
        res = run_pipeline(str(temp_gui), output_dir=str(out_sub), base_project_dir=str(GODOT_PORT_DIR))
        self.assertFalse(res["ok"])
        errs = [d for d in res["diagnostics"] if d.get("code") == "CLI-002"]
        self.assertEqual(len(errs), 1)
        # Atomicity check: zero scenes written on disk, not even for ValidRoot
        scenes_dir = out_sub / "scenes"
        if scenes_dir.exists():
            self.assertEqual(len(list(scenes_dir.glob("*.tscn"))), 0, "ValidRoot must NOT be published if BadRoot has sibling collision")
        cli_script = TOOLS_DIR / "gui_converter_pilot.py"
        proc = subprocess.run([sys.executable, str(cli_script), str(temp_gui), str(out_sub)], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1, "CLI must exit with code 1 on mixed-root sibling collision")

if __name__ == "__main__":
    unittest.main()
