"""Bounded application selection and manifest smoke tests (no archive writes)."""
import json
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from converters.ui.build_legacy_ui import selected_screens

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
        self.assertNotIn('client/locationsystem/ui/directory/Directory_IslandMegaPlots.gui', screens)
    def test_built_manifest_uses_generic_source_scenes(self):
        path = Path(__file__).resolve().parents[1] / 'generated/legacy_ui/application_manifest.json'
        if not path.exists(): self.skipTest('run python3 -m converters.ui.build_legacy_ui first')
        manifest = json.loads(path.read_text())
        self.assertEqual(len(manifest['quality_presets']), 5)
        self.assertTrue(all('/legacy_ui/scenes/' in value for value in manifest['scenes'].values()))
        self.assertIn('DirectoryGUI', manifest['scenes'])
        self.assertIn('MainChatHUD', manifest['scenes'])
        self.assertNotIn('travel_directory', ''.join(manifest['scenes'].values()))

if __name__ == '__main__': unittest.main()
