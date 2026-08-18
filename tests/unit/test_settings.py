import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from notebook_grader.config.settings import Settings, get_settings


class ConfigTests(unittest.TestCase):
    def test_grade_workers_is_bounded_by_workload(self):
        with patch.dict(os.environ, {"GRADE_WORKERS": "6"}):
            self.assertEqual(Settings().workers_for(3), 3)

    def test_grade_workers_handles_invalid_configuration(self):
        with patch.dict(os.environ, {"GRADE_WORKERS": "invalid"}):
            self.assertEqual(Settings().workers_for(20), 2)

    def test_cors_origins_discards_blank_values(self):
        with patch.dict(os.environ, {"FRONTEND_ORIGINS": "https://one.test, ,https://two.test"}):
            get_settings.cache_clear()
            self.assertEqual(
                get_settings().cors_origins,
                ("https://one.test", "https://two.test"),
            )
            get_settings.cache_clear()

    def test_container_storage_directory_comes_from_environment(self):
        with TemporaryDirectory() as temporary_directory:
            configured_path = Path(temporary_directory) / "container-data"
            with patch.dict(
                os.environ,
                {"CONTAINER_STORAGE_DIR": str(configured_path)},
            ):
                get_settings.cache_clear()
                self.assertEqual(
                    get_settings().container_storage_dir,
                    configured_path,
                )
                get_settings.cache_clear()
