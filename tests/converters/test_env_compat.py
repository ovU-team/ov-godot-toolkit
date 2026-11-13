import io
import os
import unittest
from contextlib import redirect_stderr
from unittest import mock

from tests.converters import env_compat


class TestEnvCompat(unittest.TestCase):
    def test_new_name_wins_and_does_not_warn(self):
        """Protects: a run that sets the new variable reads it, even when a retired one is also set.
        Truth: UNB-209 names OVU_TERRAIN_FIXTURES as the replacement of SLI007_FIXTURES; the values are made up here."""
        with mock.patch.dict(os.environ, {"OVU_TERRAIN_FIXTURES": "/new", "SLI007_FIXTURES": "/old"}), \
             mock.patch.object(env_compat, "_warned", set()), redirect_stderr(io.StringIO()) as err:
            self.assertEqual(env_compat.env_value("OVU_TERRAIN_FIXTURES"), "/new")
        self.assertEqual(err.getvalue(), "")

    def test_retired_names_are_still_read_with_one_warning(self):
        """Protects: a run that still sets only a retired variable selects the same fixtures and is told once.
        Truth: SLI008_PROJECT_ROOT, SLI007_PROJECT_ROOT and SLI009_PROJECT_ROOT were the three names the lane guide
        listed for a consumer project copy; UNB-209 merges them into OVU_CONSUMER_PROJECT_ROOT."""
        env = {"SLI009_PROJECT_ROOT": "/consumer"}
        with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(env_compat, "_warned", set()), \
             redirect_stderr(io.StringIO()) as err:
            for retired in ("SLI008_PROJECT_ROOT", "SLI007_PROJECT_ROOT"):
                os.environ.pop(retired, None)
            os.environ.pop("OVU_CONSUMER_PROJECT_ROOT", None)
            self.assertEqual(env_compat.env_value("OVU_CONSUMER_PROJECT_ROOT"), "/consumer")
            self.assertEqual(env_compat.env_value("OVU_CONSUMER_PROJECT_ROOT"), "/consumer")
        self.assertEqual(err.getvalue().count("SLI009_PROJECT_ROOT is retired"), 1)

    def test_unset_is_none(self):
        """Protects: an unset variable keeps the test skipped instead of selecting a path.
        Truth: unittest skip conditions in the converter tests test the value for truthiness."""
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(env_compat.env_value("OVU_ASSET_FIXTURES"))


if __name__ == "__main__":
    unittest.main()
