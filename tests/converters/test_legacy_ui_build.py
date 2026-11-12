"""Bounded application selection and manifest smoke tests (no archive writes)."""
import json
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from converters.ui.build_legacy_ui import selected_screens, build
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

if __name__ == '__main__': unittest.main()
