import hashlib
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = Path(__import__("os").environ["ONVERSE_SOURCE_ROOT"]) / "onverse" if __import__("os").environ.get("ONVERSE_SOURCE_ROOT") else Path("/__onverse_source_unconfigured__")
sys.path.insert(0, str(ROOT))
from converters.ui.gui_converter_pilot import TorqueGuiParser, TorqueLexer, classify_property, property_disposition_reason
from converters.ui.ui_profiles import convert_torque_markup
from converters.ui import ui_conversion


class UIConversionTests(unittest.TestCase):
    def test_source_profile_resolves_from_extracted_project_root(self):
        profile = ROOT / "profiles/source-profile.json"
        self.assertTrue(profile.is_file())
        self.assertEqual(ui_conversion.Path(ui_conversion.__file__).resolve().parents[2], ROOT)

    def test_torque_markup_defers_styles_and_preserves_blank_lines_without_empty_blocks(self):
        source = '<font:Arial Bold:32><Color:ffffff><shadow:2:2><just:center><shadowcolor:34527a>Welcome to Onverse<br><font:Arial Bold:8><shadow:0:0><br><Color:ffffff><just:left><font:Arial Bold:16>To travel, click a region below on the map.'
        rows=[]
        converted, diagnostics = convert_torque_markup(source, paragraphs_out=rows)
        self.assertEqual(converted.count('[font=res://generated/legacy_ui/fonts/Arial_Bold.tres]'),2)
        self.assertTrue(converted.startswith('[center][font_size=32]'))
        self.assertIn('\n[font_size=16]',converted)
        self.assertNotIn('[center][/center]', converted)
        self.assertNotIn('[font_size=8]', converted)
        self.assertEqual(converted.count('\n'), 1)
        self.assertEqual(diagnostics, [])
        self.assertEqual([r["shadow_offset"] for r in rows],[[2,2],[0,0]])
        self.assertEqual([r["shadow_color"] for r in rows],["#34527a","#34527a"])

    def test_torque_markup_keeps_adjacent_bitmap_runs_separate(self):
        class Resolver:
            def resolve(self, value): return {"resource_path":"res://"+value+".tres"}
        converted, diagnostics = convert_torque_markup('<bitmap:first><bitmap:second>', Resolver())
        self.assertEqual(converted, '[img]res://first.tres[/img][img]res://second.tres[/img]')
        self.assertEqual(diagnostics, [])

    def test_torque_markup_escapes_bbcode_and_keeps_unknown_tag_and_shadow_gates(self):
        converted, diagnostics = convert_torque_markup('Literal [center] text <shadow:1:1><mystery:x>')
        self.assertEqual(converted, 'Literal [lb]center[rb] text ')
        self.assertEqual([item['rule'] for item in diagnostics], ['mltext_tag_unimplemented'])
        self.assertEqual(diagnostics[-1]['severity'], 'error')

    def test_explicit_faces_and_mixed_shadow_diagnostics(self):
        converted, diagnostics = convert_torque_markup('a<font:Arial Bold:14>b<font:Arial:14>c',font_scale=0.75)
        self.assertTrue(converted.startswith('a[font_size=10]'))
        self.assertIn('[font=res://generated/legacy_ui/fonts/Arial_Bold.tres]b[/font]',converted)
        self.assertIn('[font=res://generated/legacy_ui/fonts/Arial.tres]c[/font]',converted)
        self.assertEqual(diagnostics,[])
        _, diagnostics=convert_torque_markup('<shadow:1:1>a<shadow:0:0>b')
        self.assertEqual(diagnostics[0]["rule"],"mltext_mixed_paragraph_shadow")
        _, diagnostics=convert_torque_markup('<font:Unknown:14>a')
        self.assertEqual(diagnostics[0]["rule"],"mltext_font_unimplemented")

    def test_progress_numeric_and_explicit_face_resources(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); source=base/"src"; (source/"client/ui").mkdir(parents=True)
            (source/"client/ui/defaultProfiles.cs").write_text('new GuiControlProfile(GuiDefaultProfile) { fontType="Arial Bold"; fontSize="14"; fontColor="255 255 255"; }; new GuiControlProfile(GuiProgressProfile) { opaque="0"; fillColor="255 172 47 120"; border="1"; borderColor="255 255 255 100"; }; new GuiControlProfile(GuiNumEditProfile) { numbersOnly="1"; };')
            (source/"Screen.gui").write_text('new GuiControl(Screen) { new GuiTextEditCtrl(N) { profile="GuiNumEditProfile"; }; new GuiProgressCtrl(P) { profile="GuiProgressProfile"; extent="172 7"; }; };')
            result=ui_conversion.convert_corpus(source,base/"out",base)
            progress=(base/"out/themes/GuiProgressProfile.tres").read_text()
            self.assertIn('ProgressBar/styles/fill = SubResource("Progress_fill")',progress)
            self.assertIn('bg_color = Color(1.000000, 0.674510, 0.184314, 0.470588)',progress)
            self.assertIn('border_color = Color(1.000000, 1.000000, 1.000000, 0.392157)',progress)
            theme=(base/"out/themes/GuiDefaultProfile.tres").read_text()
            self.assertIn('RichTextLabel/colors/default_color = Color(1.000000, 1.000000, 1.000000, 1.000000)',theme)
            self.assertNotIn('/font_sizes/normal_font_size',theme)
            self.assertIn('font_weight = 400',(base/"out/fonts/Arial.tres").read_text())
            self.assertIn('font_weight = 700',(base/"out/fonts/Arial_Bold.tres").read_text())
            scene=(base/"out"/result["files_manifest"][0]["scenes"][0]["scene"]).read_text()
            self.assertIn('res://scripts/converted_gui_numeric_edit.gd',scene)
            self.assertIn('[node name="P" type="ProgressBar"',scene)
            self.assertIn('show_percentage = false',scene.split('[node name="P" type="ProgressBar"',1)[1].split('[node ',1)[0])
            self.assertIn('numeric_ascii_digits_only',[d["rule"] for d in result["diagnostics"]])

    @unittest.skipUnless(SOURCE.is_dir(), "canonical read-only Onverse source tree is unavailable")
    def test_target_screen_properties_have_explicit_taxonomy_and_reasons(self):
        paths=["client/ui/mainMenu.gui","client/gameMode/ui/windowBar.gui","client/gameMode/ui/chatHud.gui","client/ui/optionsDlg.gui","client/locationsystem/ui/directory/directoryGUI.gui"]
        paths += [f"client/locationsystem/ui/directory/Directory_{name}_Region.gui" for name in ["Hub","Penthouse","Island","Paradise","Burning","Forest","AncientMoon","Candyland","Games","Events"]]
        paths += ["client/locationsystem/ui/directory/Directory_IslandMegaPlots.gui"]
        properties=set()
        def walk(node):
            properties.update(item["property"] for item in node.get("assignments",[]))
            for child in node.get("children",[]): walk(child)
        for relative in paths:
            text=(SOURCE/relative).read_text(encoding="utf-8")
            for declaration in TorqueGuiParser(TorqueLexer(text,relative).tokens,relative).parse_file(): walk(declaration)
        self.assertTrue(properties)
        for prop in properties:
            self.assertNotEqual(classify_property(prop),"unclassified",prop)
            self.assertTrue(property_disposition_reason(prop),prop)

    def test_bitmap_array_public_slicer_excludes_separator_and_preserves_order(self):
        from converters.ui.ui_profiles import write_png_rgba, bitmap_rectangles, write_atlas_resources
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); image=base/"atlas.png"
            red=(255,0,0,255); blue=(0,0,255,255); green=(0,255,0,255)
            write_png_rgba(image,[[red]*6,[blue,blue,red,green,green,green],[blue,blue,red,green,green,green],[red]*6,[green]*6])
            expected=[[0,1,2,2],[3,1,3,2],[0,4,6,1]]
            self.assertEqual(bitmap_rectangles(image),expected)
            records=write_atlas_resources(image,base/"slices","res://atlas.png","res://slices")
            self.assertEqual([r["rectangle"] for r in records],expected)
            self.assertIn("region = Rect2(3, 1, 3, 2)",(base/"slices/001.tres").read_text())

    def test_registry_receiver_calls_are_literal_bounded_and_non_evaluating(self):
        from converters.ui.gui_converter_pilot import command_registry_key
        self.assertEqual(command_registry_key('MainChatHUD.focus();'),'mainchathud.focus:[]')
        self.assertEqual(command_registry_key('DirectoryGUI.showRegion(Penthouse);'),'directorygui.showregion:["Penthouse"]')
        self.assertEqual(command_registry_key('F("a,b", -2, true);'),'f:["a,b",-2,true]')
        for expression in ['F(1,,2);','F(1,);','F(); G();','F($dynamic);','DirectoryGUI.showRegion(NotARegion);','F(other.call());']:
            self.assertEqual(command_registry_key(expression),"",expression)

    def test_inherited_text_autosize_is_explicit_runtime_behavior(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); source=base/"src"; (source/"client/ui").mkdir(parents=True)
            (source/"client/ui/defaultProfiles.cs").write_text('new GuiControlProfile(GuiDefaultProfile) { autoSizeWidth="1"; autoSizeHeight="1"; }; new GuiControlProfile(P : GuiDefaultProfile) {};')
            (source/"Screen.gui").write_text('new GuiControl(Screen) { new GuiTextCtrl(T) { profile="P"; position="12 13"; extent="40 18"; text="Quality:"; }; };')
            result=ui_conversion.convert_corpus(source,base/"out",base)
            scene=(base/"out"/result["files_manifest"][0]["scenes"][0]["scene"]).read_text()
            self.assertIn('metadata/torque_auto_size_width = true',scene)
            self.assertIn('metadata/torque_auto_size_height = true',scene)
            self.assertIn('metadata/torque_source_extent = Vector2(40.0, 18.0)',scene)
            self.assertIn('metadata/torque_source_position = Vector2(12.0, 13.0)',scene)

    def test_profile_inheritance_and_required_atlas_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);source=base/"src";(source/"client/ui").mkdir(parents=True)
            (source/"client/ui/defaultProfiles.cs").write_text('new GuiControlProfile(GuiDefaultProfile) { fontSize="14"; opaque="0"; }; new GuiControlProfile(Base : GuiDefaultProfile) { fontColor="255 0 0"; }; new GuiControlProfile(Child : Base) { fontSize="18"; };',encoding="utf-8")
            (source/"Screen.gui").write_text('new GuiControl(Screen) { new GuiWindowCtrl(W) { profile="Child"; extent="100 80"; }; };',encoding="utf-8")
            result=ui_conversion.convert_corpus(source,base/"out",base)
            child=next(r for r in result["profiles"] if r["name"]=="Child")
            self.assertEqual(child["effective_properties"]["fontcolor"],"255 0 0")
            self.assertEqual(child["effective_properties"]["fontsize"],"18")
            self.assertFalse(result["screens"]["Screen.gui"]["publishable"])
            self.assertTrue(any(d["rule"]=="window_atlas_semantics_unresolved" for d in result["diagnostics"]))

    def test_output_never_writes_into_source_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "source"
            source.mkdir()
            original = source / "original.gui"
            original.write_bytes(b"new GuiControl(Original) {};")
            with self.assertRaisesRegex(ValueError, "read-only source"):
                ui_conversion.convert_corpus(source, source / "generated", base)
            self.assertEqual(list(source.iterdir()), [original])

    def test_safe_callbacks_are_typed_and_dynamic_torque_is_blocked(self):
        safe = {"name":"Sample::hideTarget", "parameters":"%this", "body":" Target.setVisible(0); ", "start_line":4,"end_line":6}
        gd, diagnostics = ui_conversion._safe_callback(safe, "sample.gui")
        self.assertEqual(diagnostics, [])
        self.assertIn('runtime.call("set_control_visible", "Target", false)', gd)
        unsafe = safe | {"body":" eval($GuiCallback); "}
        gd, diagnostics = ui_conversion._safe_callback(unsafe, "sample.gui")
        self.assertIsNone(gd)
        self.assertEqual(diagnostics[0]["code"], "UI-CB-001")

    def test_callback_tokenizer_preserves_strings_and_rejects_add(self):
        safe = {"name":"Sample::text", "parameters":"%this", "body":'Target.setText("https://x, spaces /* literal */");', "start_line":1,"end_line":1}
        gd, diagnostics = ui_conversion._safe_callback(safe, "sample.gui", related_controls={"Target"})
        self.assertEqual(diagnostics, [])
        self.assertIn('https://x, spaces /* literal */', gd)
        add = safe | {"body":"%this.add(HiddenChild);"}
        gd, diagnostics = ui_conversion._safe_callback(add, "sample.gui")
        self.assertEqual(diagnostics, [])
        self.assertIn('runtime.call("attach_child", "", "HiddenChild")', gd)

    def test_screen_gate_reports_independent_publishability_and_registry_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); source=base/"src"; source.mkdir()
            (source/"Good.gui").write_text('new GuiControl(Good) { new GuiButtonCtrl(B) { command = "DoThing(\\"hello\\", 3);"; }; };',encoding="utf-8")
            (source/"Bad.gui").write_text('new GuiControl(Bad) { Mystery = 1; };',encoding="utf-8")
            result=ui_conversion.convert_corpus(source,base/"out",base,screens=["Good.gui"])
            self.assertEqual(result["files"],1)
            self.assertTrue(result["screens"]["Good.gui"]["publishable"])
            ir=json.loads((base/"out"/result["files_manifest"][0]["ir"]).read_text())
            self.assertEqual(ir["commands"][0]["disposition"],"registry_bound")
            self.assertEqual(ir["commands"][0]["registry_key"],'dothing:["hello",3]')
            scene=(base/"out"/result["files_manifest"][0]["scenes"][0]["scene"]).read_text()
            self.assertIn('metadata/torque_command_key = "dothing:[\\"hello\\",3]"',scene)

    def test_callback_owner_resolves_from_sibling_gui_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); source=base/"src"; source.mkdir()
            (source/"Owner.gui").write_text('new GuiControl(Owner_Container) { new GuiControl(Child) {}; };',encoding="utf-8")
            (source/"Caller.gui").write_text('new GuiControl(Caller) {};\nfunction Owner_Container::onWake(%this) { %this.add(Child); }',encoding="utf-8")
            result=ui_conversion.convert_corpus(source,base/"out",base,screens=["Caller.gui"])
            self.assertTrue(result["screens"]["Caller.gui"]["publishable"])
            self.assertEqual([x.casefold() for x in result["coverage"]["dependency_screens"]],["owner.gui"])
            row=next(row for row in result["files_manifest"] if row["source_file"].casefold()=="owner.gui")
            owner_ir=json.loads((base/"out"/row["ir"]).read_text())
            self.assertEqual(owner_ir["callbacks"][0]["disposition"],"transpiled")
            self.assertEqual(owner_ir["callbacks"][0]["source_file"],"Caller.gui")
            script=(base/"out"/row["scenes"][0]["callback_script"]).read_text()
            self.assertIn('"Owner_Container", "Child"',script)

    def test_profile_source_compiles_theme_with_provenance_and_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); source=base/"src"; (source/"client/ui").mkdir(parents=True); (source/"client/gameMode/ui").mkdir(parents=True)
            (source/"client/ui/defaultProfiles.cs").write_text('new GuiControlProfile(P) { fontType = "RareFace"; fontSize = "12"; fontColor = "255 0 0"; fillColor = "0 0 0 128"; };',encoding="utf-8")
            (source/"client/gameMode/ui/profiles.cs").write_text('new GuiControlProfile(Q) { justify = "center"; };',encoding="utf-8")
            (source/"Screen.gui").write_text('new GuiControl(Screen) { Profile = "P"; };',encoding="utf-8")
            result=ui_conversion.convert_corpus(source,base/"out",base)
            self.assertEqual([row["name"] for row in result["profiles"]],["P","Q"])
            record=result["profiles"][0]
            self.assertIn("start_byte",record["source_span"])
            theme=(base/"out"/record["theme"]).read_text()
            self.assertIn("Label/colors/font_color = Color(1.000000, 0.000000, 0.000000, 1.000000)",theme)
            self.assertIn('RichTextLabel/fonts/bold_font = SubResource("SourceBold")', theme)
            self.assertIn('RichTextLabel/fonts/italics_font = SubResource("SourceItalic")', theme)
            self.assertEqual(theme.count('font_names = PackedStringArray("RareFace")'), 4)
            scene=(base/"out"/result["files_manifest"][0]["scenes"][0]["scene"]).read_text()
            self.assertIn('theme = ExtResource(',scene)
            self.assertTrue(any(item["code"]=="UI-PROFILE-001" for item in result["diagnostics"]))

    def test_callback_scanner_ignores_fake_headers_and_reports_unterminated_body(self):
        blocks, diagnostics = ui_conversion._callback_blocks('''// function Fake::f() { }
/* function Fake::g() { } */
function Real::f() { Target.setVisible(0); }
function Broken::g() { Target.setVisible(1);
''')
        self.assertEqual([item["name"] for item in blocks], ["Real::f"])
        self.assertIn("unterminated_callback_body", [item["rule"] for item in diagnostics])

    def test_callbacks_retain_spans_and_emit_connected_scene(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); source = base / "src"; source.mkdir()
            (source / "Sample.gui").write_text('''new GuiControl(Sample) {
 position = "0 0"; Extent = "200 100";
 new GuiButtonCtrl(HideButton) { position = "0 0"; Extent = "80 24"; command = "hideTarget();"; text = "Hide"; };
 new GuiControl(Target) { position = "0 30"; Extent = "80 24"; Visible = "1"; };
};
function Sample::hideTarget(%this) { Target.setVisible(0); }
''', encoding="utf-8")
            out = base / "out"
            result = ui_conversion.convert_corpus(source, out, base)
            self.assertEqual(result["files"], 1)
            self.assertEqual(result["callbacks"], {"discovered":1,"transpiled":1})
            manifest_file = Path(result["manifest_path"])
            manifest = json.loads(manifest_file.read_text())
            self.assertEqual(manifest["files_manifest"][0]["source_sha256"], hashlib.sha256((source/"Sample.gui").read_bytes()).hexdigest())
            scene = out / manifest["files_manifest"][0]["scenes"][0]["scene"]
            scene_text = scene.read_text()
            self.assertIn('method="hideTarget"', scene_text)
            self.assertIn('id="converted_runtime"', scene_text)
            ir=json.loads((out/result["files_manifest"][0]["ir"]).read_text())
            command=ir["commands"][0]
            original=(source/"Sample.gui").read_bytes()
            span=command["source_span"]
            self.assertEqual(original[span["start_byte"]:span["end_byte"]], b'command = "hideTarget();";')
            first_hash = {p.relative_to(out).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in out.rglob("*") if p.is_file()}
            ui_conversion.convert_corpus(source, out, base)
            second_hash = {p.relative_to(out).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in out.rglob("*") if p.is_file()}
            self.assertEqual(first_hash, second_hash)

    def test_invalid_utf8_blocks_scene_and_keeps_original_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); source=base/"src"; source.mkdir()
            raw=b'new GuiControl(Sample) { text = "bad\xff"; };'
            (source/"bad.gui").write_bytes(raw)
            result=ui_conversion.convert_corpus(source,base/"out",base)
            self.assertFalse(result["publishable"])
            self.assertEqual(result["files_manifest"][0]["scenes"],[])
            self.assertEqual(result["files_manifest"][0]["source_sha256"],hashlib.sha256(raw).hexdigest())

    def test_output_prefix_follows_output_location(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); project=base/"project"; project.mkdir(); source=base/"src"; source.mkdir()
            (source/"sample.gui").write_text('new GuiControl(Sample) { };\n',encoding="utf-8")
            external_hashes=[]
            for path,prefix in ((project/"generated"/"ui", "res://generated/ui"),(base/"external", "res://installed/ui"),(base/"external-copy", "res://installed/ui")):
                result=ui_conversion.convert_corpus(source,path,project,resource_prefix=prefix if path.is_relative_to(project) is False else None)
                scene=(path/result["files_manifest"][0]["scenes"][0]["scene"]).read_text()
                self.assertIn(prefix+"/callbacks/",scene)
                self.assertNotIn("res://generated/ui_conversion",scene)
                if not path.is_relative_to(project):
                    external_hashes.append({p.relative_to(path).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in path.rglob("*") if p.is_file()})
            self.assertEqual(external_hashes[0],external_hashes[1])

    @unittest.skipUnless(SOURCE.is_dir(), "canonical read-only Onverse source tree is unavailable")
    def test_canonical_source_accounting_covers_every_gui_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "converted"
            result = ui_conversion.convert_corpus(SOURCE, output, tmp, source_asset_root=SOURCE / "data/live_assets")
            self.assertEqual(result["files"], len(list(SOURCE.rglob("*.gui"))))
            self.assertEqual(result["files"], 92)
            self.assertEqual(len(result["files_manifest"]), 92)
            self.assertTrue(all(len(row["source_sha256"]) == 64 for row in result["files_manifest"]))
            self.assertGreater(result["objects"], 0)


if __name__ == "__main__": unittest.main()
