# AI Agent Collaboration & Operating Guidelines

This file outlines instructions, architectural boundaries, and conventions for AI coding agents (any LLM-based or automated runner) operating within the `torque3d-to-godot` repository.

---

## 1. Project Purpose & Scope

- **Repository Role:** `torque3d-to-godot` is a standalone converter, test harness, and Godot 4 runtime compatibility layer.
- **Strict Boundary:** Only files inside this repository should be modified. Any upstream or recovered Torque archive folders (such as `onverse/` or `ovNow/` in parent directories) must remain strictly read-only. Never modify, rename, or write to recovered vintage archives.
- **No Hallucinated Equivalences:** Do not claim behavioral, visual, or historical parity from static tests alone. Distinguish automated converter passes from native rendered visual validation.

---

## 2. Architecture & Design Rules

- **Algorithmic Converters:** Prefer structured, deterministic parsers and AST/IR emitters (in Python under `converters/` and `transpilers/`) over monolithic regex find-and-replace scripts or runtime dynamic evaluation.
- **Declarative Intermediate Representation:** Converter tools should produce schema-validated JSON Intermediate Representation (IR) before generating Godot scenes (`.tscn`) or resources (`.tres`).
- **Traceability:** Every converted object or control must retain provenance metadata: source file name, span lines, source byte range, and source SHA-256 hash.
- **Fail Closed:** On encountering malformed properties, invalid tokens, or unsupported engine constructs, the converter must fail closed or record explicit semantic diagnostic codes (`SEM-*`, `GEO-*`, `CLI-*`), rather than emitting broken scenes or silent empty defaults.
- **Runtime Services:** Keep native runtime code in `runtime/` clean and engine-independent where it lives in `runtime/core/`. Do not pollute Godot runtime scenes with Python tool dependencies.

---

## 3. Verification & Testing

Before proposing or committing changes:
1. Run Python unit tests:
   ```bash
   python3 -m unittest discover -s tests -t . -p "test_*.py"
   ```
2. Run Godot headless scene/unit tests where applicable through the native fixture runners in `tools/native/`.
3. Verify that generated resources conform to the schemas under `converters/*/schemas/`.
4. Keep git diffs minimal, atomic, and focused on the assigned outcome.

---

## 4. Git & Attribution Standards

- Maintain atomic commits with conventional commit messages (e.g. `feat(toolkit.converters): ...`, `fix(converter): ...`, `docs: ...`).
- Delivery status lives in the separate ovU ledger repository; do not record it here.
- Respect existing copyright notices, licenses, and contributor attributions.


---

## 5. Debug UI

- **One shell:** All debug UI goes through `OVDebugShell` (`runtime/resources/debug/`). A new debug view is an `OVDebugCategory` registered in `debug_categories.gd`; never add a one-off overlay, CanvasLayer, legend or key binding of its own. Scaffold new categories with `skills/debug-panel/scaffold_panel.py` (see `skills/debug-panel/SKILL.md`).
- **Text size:** Panel and world-label text use the shell's physical sizes: the client HUD's font one point larger (`OVDebugStyle.PANEL_FONT_SIZE`) at 96 dpi / 1x, multiplied by `OVDebugShell.ui_scale()`. Build widgets with the `OVDebugStyle` factories; do not set font sizes, margins or fixed pixel widths by hand.
- **Visuals before text:** Show a value as a drawing (bar, gauge, marker, 3D arrow) where one fits, above the rows; rows are a colour swatch, a name and a value. Visuals read recorded values only and never compute the behaviour they show.
- **Layout tests:** Every category has a layout test over `tests/debug/debug_layout_checks.gd` (800x600, 1280x720 and 2560x1440; display scales 1 and 2; reserved_top 0 and 40; off, compact and full) and it must pass.
