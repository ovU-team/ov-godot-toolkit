"""res:// paths of the world scene come from the project root, not the working directory (UNB-204).

Protects: `_project_relative` returns the folder relative to the Godot project that holds the output, whatever the
process's working directory is, so a conversion started from the repository root does not write res://client/....
Truth: the real HubDay package failure (liquid materials missing: res://client/generated/sli008/HubDay/liquids/...) and the
Godot rule that res:// is relative to the folder holding project.godot.
"""
import os
import tempfile
import unittest
from pathlib import Path

from converters.packages.sli008_static_assets import _project_relative


class ProjectRelativeTests(unittest.TestCase):
    def test_independent_of_working_directory(self):
        with tempfile.TemporaryDirectory() as repo:
            project = Path(repo) / "client"
            world_dir = project / "generated/sli008/HubDay"
            world_dir.mkdir(parents=True)
            before = Path.cwd()
            try:
                for cwd in (repo, project, tempfile.gettempdir()):
                    os.chdir(cwd)
                    self.assertEqual(_project_relative(world_dir, project, "HubDay"), Path("generated/sli008/HubDay"))
            finally:
                os.chdir(before)

    def test_without_a_project_falls_back_to_the_standard_folder(self):
        self.assertEqual(_project_relative(Path("/elsewhere/x"), None, "HubDay"), Path("generated/sli008/HubDay"))


if __name__ == "__main__":
    unittest.main()
