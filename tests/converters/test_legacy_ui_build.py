"""Bounded application selection and manifest smoke tests (no archive writes)."""
import json
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from converters.ui.build_legacy_ui import selected_screens, build, bind_native_node_types, stage_chat_icons
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'converters' / 'ui'))

class LegacyUIBuildTests(unittest.TestCase):
    def test_registration_driven_selection(self):
        source_text = __import__('os').environ.get('ONVERSE_SOURCE')
        if not source_text: self.skipTest('set ONVERSE_SOURCE to select the source corpus')
        source = Path(source_text)
        if not source.is_dir(): self.skipTest('archive source unavailable')
        screens = selected_screens(source)
        self.assertIn('client/ui/mainMenu.gui', screens)
        self.assertIn('client/gameMode/ui/chatHud.gui', screens)
        self.assertIn('client/locationsystem/ui/directory/Directory_Hub_Region.gui', screens)
        self.assertEqual(len(screens), len(set(screens)))
        # Protects: the Travel Map has a converted page for every registered location, not only Hub and Island.
        # Truth: the addLocation calls in the original directoryGUI.cs (43 locations; Directory_ForestLands is declared in Directory_ForestLand.gui).
        for name in ('Directory_Tilez', 'Directory_GuideHall', 'Directory_IceFall', 'Directory_Splatball', 'Directory_IslandMegaPlots', 'Directory_ForestLand'):
            self.assertIn(f'client/locationsystem/ui/directory/{name}.gui', screens)

    def test_every_registered_location_gets_a_scene(self):
        """Protects: build() converts a page for each of the 43 registered locations and stays publishable, including
        Directory_IceFall, whose container callback Directory_Casino.gui redefines (an original bug, reported as a warning).
        Truth: the 43 addLocation calls in the original directoryGUI.cs, counted by hand."""
        import tempfile
        source_text = __import__('os').environ.get('ONVERSE_SOURCE')
        if not source_text or not Path(source_text).is_dir(): self.skipTest('set ONVERSE_SOURCE to select the source corpus')
        with tempfile.TemporaryDirectory() as tmp:
            result = build(Path(source_text), Path(tmp))
            manifest = json.loads((Path(tmp) / 'generated/legacy_ui/application_manifest.json').read_text())
        self.assertTrue(result['publishable'])
        self.assertEqual(len(manifest['locations']), 43)
        for row in manifest['locations']:
            self.assertIn(row['directory_ui'] + '_Container', manifest['scenes'])

    def test_native_control_types_follow_the_script_base(self):
        """Protects: a node whose script extends a toolkit native control is declared with that native type; Godot refuses
        a `Control` node with a script that extends OVGuiTabs. Nodes with ordinary scripts or no script stay unchanged.
        Truth: the hand-written scene and scripts below; the expected types are what Godot requires for the script bases."""
        import tempfile
        scene = (
            '[gd_scene format=3]\n[ext_resource type="Script" path="res://scripts/tabs.gd" id="1_a"]\n'
            '[ext_resource type="Script" path="res://scripts/plain.gd" id="2_b"]\n'
            '[node name="Root" type="Control"]\n[node name="Tabs" type="Control" parent="."]\nscript = ExtResource("1_a")\n'
            '[node name="Other" type="Control" parent="."]\nscript = ExtResource("2_b")\n[node name="Bare" type="Control" parent="."]\n')
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'tabs.gd').write_text('extends OVGuiTabs\n')
            (Path(tmp) / 'plain.gd').write_text('extends Control\n')
            text, changed = bind_native_node_types(scene, Path(tmp))
        self.assertEqual(changed, 1)
        self.assertIn('[node name="Tabs" type="OVGuiTabs"', text)
        self.assertIn('[node name="Other" type="Control"', text)
        self.assertIn('[node name="Bare" type="Control"', text)

    def test_chat_line_icons_are_staged(self):
        """Protects: every icon MainChatHUD::GetIcon can return is staged and listed, so chat lines show their channel icon.
        Truth: the five paths returned by GetIcon in the fixture below (hand-written in the original's shape),
        and the files written into the output tree."""
        import tempfile
        names = ['all_tab', 'local_tab', 'shout_tab', 'announcement_tab', 'message_reply_tab']
        with tempfile.TemporaryDirectory() as tmp:
            source, output = Path(tmp) / 'src', Path(tmp) / 'out'
            icons_dir = source / 'data/live_assets/engine/ui/images/icons/chat/tabs'
            icons_dir.mkdir(parents=True)
            (source / 'client/gameMode/ui').mkdir(parents=True)
            body = ''.join(f'    if (%icon $= k{i}) {{ return "onverse/data/live_assets/engine/ui/images/icons/chat/tabs/{n}.png"; }}\n' for i, n in enumerate(names[1:]))
            (source / 'client/gameMode/ui/chatHud.cs').write_text('function MainChatHUD::GetIcon(%this, %icon)\n{\n' + body + '    return "onverse/data/live_assets/engine/ui/images/icons/chat/tabs/all_tab.png";\n}\n')
            for n in names:
                (icons_dir / (n + '.png')).write_bytes(b'png-' + n.encode())
            icons = stage_chat_icons(source, output, 'res://generated/legacy_ui')
            self.assertEqual(sorted(icons), sorted(names))
            self.assertEqual(icons['shout_tab'], 'res://generated/legacy_ui/assets/live_assets/engine/ui/images/icons/chat/tabs/shout_tab.png')
            for n in names:
                self.assertEqual((output / 'assets/live_assets/engine/ui/images/icons/chat/tabs' / (n + '.png')).read_bytes(), b'png-' + n.encode())
            (icons_dir / 'shout_tab.png').unlink()
            with self.assertRaises(ValueError):
                stage_chat_icons(source, Path(tmp) / 'out2', 'res://generated/legacy_ui')

if __name__ == '__main__': unittest.main()
