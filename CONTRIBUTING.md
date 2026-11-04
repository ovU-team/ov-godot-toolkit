# Contributing to torque3d-to-godot

Thank you for your interest in contributing to `torque3d-to-godot`! Whether you are helping reverse-engineer legacy Torque file formats, refining Godot 4 shaders and scenes, writing tests, or documenting game history, your contributions are welcome.

---

## Code of Conduct

All contributors and participants are expected to adhere to our [Code of Conduct](CODE_OF_CONDUCT.md). Please treat fellow contributors, preservationists, and community members with respect, patience, and empathy.

---

## Getting Started

1. **Clone the repository:**
   ```bash
   git clone <repository_url>
   cd torque3d-to-godot
   ```
2. **Setup your environment:**
   - Install **Godot 4.7.x** (compatible with GL Compatibility rendering).
   - Ensure **Python 3.10+** is installed on your system.

---

## Development Workflow

1. **Branching Strategy:**
   - Create a feature or fix branch from `main` (e.g. `feat/gui-parser-anchors`, `fix/dts-normals`).
2. **Testing:**
   - Run existing unit tests before making changes to ensure a baseline pass:
     ```bash
     python3 -m unittest discover -s tests -t . -p "test_*.py"
     ```
   - Add new tests for new converter functionality or fixed regressions.
3. **Coding Standards:**
   - **Python:** PEP 8 compliance, type annotations where feasible, clear docstrings.
   - **GDScript:** Godot standard style guidelines, static typing where practical, self-documenting method names.
4. **Commits:**
   - Use conventional commit messages (`feat:`, `fix:`, `docs:`, `refactor:`, `test:`).

---

## Preservation & Provenance Rules

- **Do Not Commit Proprietary Game Assets:** Converted open-source code and tooling should not bundle copyrighted commercial binaries, music, or proprietary 3D meshes without appropriate clearance. Generated assets should be produced on-demand via the pipeline.
- **Maintain Source Links:** When parsing or transforming legacy files, preserve source spans and checksums for auditability.

