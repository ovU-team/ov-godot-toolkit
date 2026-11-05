---
name: debug-panel
description: Add or change a debug view in the ov-godot-toolkit debug shell (OVDebugShell). Use when a system needs debug rows, visuals or 3D drawings, when adding a debug category such as collision geometry, animation or lighting, or when changing debug panel layout or text sizing.
---

# Debug panel

All debug UI in this toolkit is a category of the one debug shell,
`runtime/resources/debug/debug_shell.gd`. Read the rules in `AGENTS.md`
section 5 before starting.

## Add a category

1. From the repository root, scaffold the category, its registration and its
   layout test:

   ```bash
   python3 skills/debug-panel/scaffold_panel.py --id lighting --title Lighting \
       --summary "sun angle, light counts and shadow cascades."
   ```

   This writes `runtime/resources/debug/categories/<id>_category.gd`, adds it
   between the scaffold markers in `runtime/resources/debug/debug_categories.gd`
   and writes `tests/debug/test_<id>_category.gd`. It refuses existing files and
   ids that are already registered.
2. Edit the category against the contract in `debug_category.gd`:
   - `rows()`: one `{"key", "label", "color"}` per value; emit
     `layout_changed` when the set of rows changes.
   - `value_sample()` or `sample_for(key)`: the widest expected value text.
   - Data in: pull with `refresh()` from `provider` (hosts call
     `shell.set_provider(id, callable)`), or push with `topics()` and
     `consume()` (hosts call `shell.publish(topic, data)`).
   - Visuals first: `build_visuals()` returns a Control shown above the rows;
     use `debug_bar.gd` for magnitudes against a limit. Visuals read recorded
     values only.
   - 3D: draw in `draw_world()` with `line()`, `arrow()`, `ring()`, `cross()`,
     `plane()`, `box()` and `world_label()`. The shell calls it only while the
     category is active or pinned and places labels clear of panels.
   - Build every widget with the `debug_style.gd` factories so text keeps its
     physical size.
3. Extend the generated test for the category's own values; keep its
   `layout_matrix()` call.

## Verify

Stage the runtime resources and tests into a project that has the packaged
`addons/ov_toolkit` (the repository's `build/proj`), then run each test through
the fixture runner:

```bash
python3 tools/native/run_fixture.py --godot godot --project build/proj \
    --script res://tests/debug/test_<id>_category.gd --log build/logs/<id>.log
```

Also run `tests/debug/test_debug_layout.gd` and `test_debug_shell_api.gd`. For
images, `tools/native/capture_motion_debug.py --category <id>` captures the
category at a fixed display scale.
