import tempfile
import unittest
from pathlib import Path

from converters.packages.sli009_streaming import _load_editor_import_md5


def cache_text(md5: str) -> str:
    # Directory line, then one file line shaped like Godot's filesystem cache rows:
    # name::type::uid::modified::import-modified::valid::group::class<>..<>import_md5<>..::deps
    return f"::res://generated/w/::0\na.png::Texture2D::uid://x::1::2::3::4::5<>6<>7<>8<>9<>{md5}<>z::deps\n"


class EditorCacheTests(unittest.TestCase):
    def test_a_stale_temporary_cache_does_not_replace_the_versioned_one(self):
        """Protects: the import provenance check reads Godot's versioned filesystem_cache<N> and
        ignores the filesystem_cache<N>-<random> temporary an interrupted import leaves behind.
        Truth: the shared test-stack project holds filesystem_cache10 (current) and a
        filesystem_cache10-XKyiz4 left on 12 Nov, which sorts last by name and made packaging
        compare against stale md5 values."""
        with tempfile.TemporaryDirectory() as name:
            editor = Path(name) / ".godot/editor"
            editor.mkdir(parents=True)
            (editor / "filesystem_cache10").write_text(cache_text("a" * 32), encoding="utf-8")
            (editor / "filesystem_cache10-XKyiz4").write_text(cache_text("b" * 32), encoding="utf-8")
            self.assertEqual(_load_editor_import_md5(Path(name)), {"res://generated/w/a.png": "a" * 32})

    def test_the_highest_cache_version_wins(self):
        """Protects: a newer cache version is preferred numerically (10 over 9).
        Truth: hand-built files; 'filesystem_cache9' sorts after 'filesystem_cache10' as text."""
        with tempfile.TemporaryDirectory() as name:
            editor = Path(name) / ".godot/editor"
            editor.mkdir(parents=True)
            (editor / "filesystem_cache9").write_text(cache_text("b" * 32), encoding="utf-8")
            (editor / "filesystem_cache10").write_text(cache_text("a" * 32), encoding="utf-8")
            self.assertEqual(_load_editor_import_md5(Path(name)), {"res://generated/w/a.png": "a" * 32})


if __name__ == "__main__":
    unittest.main()
