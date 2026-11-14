#!/usr/bin/env python3
"""Build the bounded archive UI corpus and explicit application binding data.

This composes source GUI scenes; it does not translate arbitrary TorqueScript.
Archive paths are read only. Rebuild: python3 -m converters.ui.build_legacy_ui --source-root PATH --project-root CLIENT_DIR
The client's scripts/ (CLIENT_DIR/scripts) decide which nodes get toolkit native control types.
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
sys.path.insert(0, str(PROJECT_ROOT / 'converters' / 'ui'))  # gui_converter_pilot imports ui_profiles as a top-level module
from converters.content_names import TERRAIN, resolve_layer
from converters.ui.ui_conversion import convert_corpus
from converters.ui.gui_converter_pilot import _extract_directory_registrations, command_registry_key, TorqueBitmapResolver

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

NATIVE_CLASS = re.compile(r'^extends\s+(OVGui\w+)\s*$', re.MULTILINE)
EXT_SCRIPT = re.compile(r'^\[ext_resource type="Script" path="res://([^"]+)" id="([^"]+)"\]', re.MULTILINE)
NODE_HEADER = re.compile(r'^\[node name="[^"]*" type="(\w+)"')

def bind_native_node_types(scene_text: str, scripts_root: Path) -> tuple[str, int]:
    """Declare the native class on every node whose script extends a toolkit native control.

    The converter writes such nodes as plain `Control`/`Node` with a script; the script `extends OVGui...`, and Godot
    refuses a script whose native base differs from the node type. Returns the new text and the nodes changed.
    """
    native_by_id = {}
    for path, identifier in EXT_SCRIPT.findall(scene_text):
        if not path.startswith('scripts/'):
            continue
        script = scripts_root / path.removeprefix('scripts/')
        if script.is_file() and (match := NATIVE_CLASS.search(script.read_text())):
            native_by_id[identifier] = match.group(1)
    lines = scene_text.splitlines(keepends=True)
    changed = 0
    for index, line in enumerate(lines):
        header = NODE_HEADER.match(line)
        if not header:
            continue
        end = next((i for i in range(index + 1, len(lines)) if lines[i].startswith('[')), len(lines))
        for body in lines[index + 1:end]:
            bound = re.match(r'\s*script = ExtResource\("([^"]+)"\)', body)
            if bound and bound.group(1) in native_by_id and header.group(1) != native_by_id[bound.group(1)]:
                lines[index] = line.replace(f'type="{header.group(1)}"', f'type="{native_by_id[bound.group(1)]}"', 1)
                changed += 1
    return ''.join(lines), changed

CHAT_HUD_SCRIPT = 'client/gameMode/ui/chatHud.cs'

def stage_chat_icons(source: Path, output: Path, resource_prefix: str) -> dict:
    """Stage the line icons that MainChatHUD::GetIcon returns.

    The chat GUI file names only the tab icons; the script picks every other icon
    at run time, so no GUI conversion reaches them. Returns icon name -> res:// path.
    A path the script names that the archive lacks is an error, not a silent gap.
    """
    text = (source / CHAT_HUD_SCRIPT).read_text()
    function = re.search(r'function MainChatHUD::GetIcon\(.*?\n\}\n', text, re.S)
    if function is None:
        raise ValueError('MainChatHUD::GetIcon not found in ' + CHAT_HUD_SCRIPT)
    paths = re.findall(r'return "(onverse/data/live_assets/[^"]+)";', function.group(0))
    resolver = TorqueBitmapResolver(source / 'data/live_assets', output, resource_prefix)
    icons = {}
    for raw in paths:
        resolved = resolver.resolve(raw)
        if not resolved.get('resource_path'):
            raise ValueError('chat icon missing from the source archive: ' + raw)
        icons[Path(raw).stem] = resolved['resource_path']
    return icons

def build(source: Path, project: Path, world_records_root: Path | None = None) -> dict:
    output = project / 'generated/legacy_ui'
    result = convert_corpus(source, output, project, source_asset_root=source / 'data/live_assets', screens=selected_screens(source))
    chat_icons = stage_chat_icons(source, output, 'res://generated/legacy_ui')
    regions, locations = _extract_directory_registrations(source / DIRECTORY / 'directoryGUI.cs', source / DIRECTORY)
    # Native control types: scripts live in the consuming project (project/scripts); without them nothing is rebound.
    if (project / 'scripts').is_dir():
        for scene_path in sorted((output / 'scenes').glob('*.tscn')):
            text, changed = bind_native_node_types(scene_path.read_text(), project / 'scripts')
            if changed:
                scene_path.write_text(text)
    scenes = {}
    for row in result['files_manifest']:
        for scene in row['scenes']:
            scenes[scene['name']] = 'res://generated/legacy_ui/' + scene['scene']
    quality_text = (source / 'client/ui/optionsDlg.cs').read_text()
    qualities = [{'label': label, 'id': int(identifier)} for label, identifier in re.findall(r'OptQualityMenu\.add\("([^"]+)",\s*(\d+)\)', quality_text)]
    commands = ['CC_Quit();', 'CC_Logout();', 'ShowDirectory();', 'ShowOptions();', 'MainChatHUD.focus();', 'optionsDlg.applyGraphics();']
    points = {}
    records_root = world_records_root or resolve_layer(project / 'generated', TERRAIN)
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
                'scenes': scenes, 'chat_icons': chat_icons, 'regions': regions, 'locations': locations,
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
