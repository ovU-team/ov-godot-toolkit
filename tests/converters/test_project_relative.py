"""res:// paths of the world scene come from the project root, not the working directory (UNB-204).

Protects: `_project_relative` returns the folder relative to the Godot project that holds the output, whatever the
process's working directory is, so a conversion started from the repository root does not write res://client/....
Truth: the real HubDay package failure (liquid materials missing: res://client/generated/<layer>/HubDay/liquids/...) and the
Godot rule that res:// is relative to the folder holding project.godot.
"""
import os
import tempfile
import unittest
from pathlib import Path

from converters.packages.static_assets import _project_relative


class ProjectRelativeTests(unittest.TestCase):
    def test_independent_of_working_directory(self):
        """Protects: the world folder is taken relative to the project that holds the output, whatever the working
        directory is, and is written under the current layer folder (generated/world).
        Truth: the Godot rule that res:// is relative to the folder holding project.godot, and the approved UNB-209
        folder name `world`."""
        with tempfile.TemporaryDirectory() as repo:
            project = Path(repo) / "client"
            world_dir = project / "generated/world/HubDay"
            world_dir.mkdir(parents=True)
            before = Path.cwd()
            try:
                for cwd in (repo, project, tempfile.gettempdir()):
                    os.chdir(cwd)
                    self.assertEqual(_project_relative(world_dir, project, "HubDay"), Path("generated/world/HubDay"))
            finally:
                os.chdir(before)

    def test_without_a_project_falls_back_to_the_standard_folder(self):
        """Protects: with no project the writer falls back to the standard current folder generated/world/<World>.
        Truth: the approved UNB-209 folder name `world`, written out as a literal."""
        self.assertEqual(_project_relative(Path("/elsewhere/x"), None, "HubDay"), Path("generated/world/HubDay"))

    def test_a_folder_with_the_retired_layer_name_is_written_under_the_current_one(self):
        """Protects: a caller that still passes the retired generated/<layer> output folder gets res:// paths in the
        current layout (packet UNB-209 step 4a: the converter keeps the caller's folder but writes current paths).
        Truth: the approved map of UNB-209 contract v2 sends the retired world layer folder to `world`."""
        with tempfile.TemporaryDirectory() as repo:
            project = Path(repo)
            retired = "sli008"  # old-layout folder name, spelled only here and in converters/content_names.py
            world_dir = project / "generated" / retired / "HubDay"
            world_dir.mkdir(parents=True)
            self.assertEqual(_project_relative(world_dir, project, "HubDay"), Path("generated/world/HubDay"))
            elsewhere = project / "custom/HubDay"
            elsewhere.mkdir(parents=True)
            self.assertEqual(_project_relative(elsewhere, project, "HubDay"), Path("custom/HubDay"))


if __name__ == "__main__":
    unittest.main()
