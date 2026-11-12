#!/usr/bin/env python3
"""Build the bounded archive UI corpus and explicit application binding data.

This composes source GUI scenes; it does not translate arbitrary TorqueScript.
Archive paths are read only. Rebuild: python3 -m converters.ui.build_legacy_ui --source-root PATH
"""
from __future__ import annotations
import argparse
import hashlib
import json
import sys
from pathlib import Path
import re

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from converters.ui.ui_conversion import convert_corpus
from converters.ui.gui_converter_pilot import _extract_directory_registrations, command_registry_key

DIRECTORY = 'client/locationsystem/ui/directory'
SCREENS = ['client/ui/mainMenu.gui', 'client/ui/optionsDlg.gui',
           'client/gameMode/ui/chatHud.gui', 'client/gameMode/ui/windowBar.gui',
           f'{DIRECTORY}/directoryGUI.gui', f'{DIRECTORY}/Directory_World.gui',
           f'{DIRECTORY}/Directory_Hub.gui', f'{DIRECTORY}/Directory_Island.gui']

def _gui_file_for_identity(directory: Path, identity: str) -> str:
    """The .gui file that declares `<identity>_Container`; the file name is not always the identity
    (Directory_ForestLand.gui declares Directory_ForestLands)."""
    exact = directory / f'{identity}.gui'
    if exact.is_file():
        return exact.name
    declaration = re.compile(rf'^\s*new\s+GuiControl\(\s*{re.escape(identity)}_Container\s*\)', re.MULTILINE)
    for candidate in sorted(directory.glob('*.gui')):
        if declaration.search(candidate.read_text(encoding='utf-8', errors='replace')):
            return candidate.name
    raise SystemExit(f'no .gui file declares {identity}_Container in {directory}')

def selected_screens(source: Path) -> list[str]:
    """Fixed screens, every registered region page and every registered location page (UNB-204).

    Original reference: directoryGUI.cs `addRegion`/`addLocation` calls in initializeActiveDirectoryList;
    each location registers the page the Travel Map shows for it, so each one is converted.
    """
    directory = source / DIRECTORY
    regions, locations = _extract_directory_registrations(directory / 'directoryGUI.cs', directory)
    screens = list(SCREENS)
    for row in regions + locations:
        screen = f'{DIRECTORY}/{_gui_file_for_identity(directory, row["directory_ui"])}'
        if screen not in screens:
            screens.append(screen)
    return screens

def build(source: Path, project: Path, world_records_root: Path | None = None) -> dict:
    output = project / 'generated/legacy_ui'
    result = convert_corpus(source, output, project, source_asset_root=source / 'data/live_assets', screens=selected_screens(source))
    regions, locations = _extract_directory_registrations(source / DIRECTORY / 'directoryGUI.cs', source / DIRECTORY)
    scenes = {}
    for row in result['files_manifest']:
        for scene in row['scenes']:
            scenes[scene['name']] = 'res://generated/legacy_ui/' + scene['scene']
    quality_text = (source / 'client/ui/optionsDlg.cs').read_text()
    qualities = [{'label': label, 'id': int(identifier)} for label, identifier in re.findall(r'OptQualityMenu\.add\("([^"]+)",\s*(\d+)\)', quality_text)]
    commands = ['CC_Quit();', 'CC_Logout();', 'ShowDirectory();', 'ShowOptions();', 'MainChatHUD.focus();', 'optionsDlg.applyGraphics();']
    points = {}
    records_root = world_records_root or project / 'generated/sli007'
    for world in ('Hub2012', 'Volcano_Island'):
        records_path = records_root / world / 'world-records.json'
        points[world] = {}
        if not records_path.is_file():
            continue
        records = json.loads(records_path.read_text())
        for record in records.get('records', []):
            poi = record.get('properties', {}).get('PoiURLName')
            position = record.get('source_transform', {}).get('position')
            if not poi or not isinstance(position, list) or len(position) != 3:
                continue
            points[world][poi] = {'position': [position[0], position[2], -position[1]],
                'source_span': record.get('source_span'), 'records_sha256': hashlib.sha256(records_path.read_bytes()).hexdigest()}
    manifest = {'schema_version': 1, 'spawn_points': points, 'publishable': result['publishable'], 'source_ui_manifest_sha256': result['manifest_sha256'], 'integration': 'explicit source GUI composition, not general script translation',
                'scenes': scenes, 'regions': regions, 'locations': locations,
                'quality_presets': qualities, 'quality_source_sha256': hashlib.sha256(quality_text.encode()).hexdigest(),
                'command_keys': {command: command_registry_key(command) for command in commands}}
    (output / 'application_manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    return result

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-root', required=True, type=Path)
    parser.add_argument('--project-root', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--world-records-root', type=Path)
    args = parser.parse_args()
    result = build(args.source_root.resolve(), args.project_root.resolve(), args.world_records_root)
    print(json.dumps({'publishable': result['publishable'], 'coverage': result['coverage']}))
    if not result['publishable']:
        raise SystemExit(1)

if __name__ == '__main__': main()
