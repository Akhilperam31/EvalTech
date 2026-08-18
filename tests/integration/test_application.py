import importlib.util
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


DEPENDENCIES_AVAILABLE = all(
    importlib.util.find_spec(name) is not None
    for name in ("fastapi", "nbformat", "testbook")
)


@unittest.skipUnless(DEPENDENCIES_AVAILABLE, "application dependencies are not installed")
class ApplicationFactoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Importing notebook_grader.main builds the module-level ASGI app. Point
        # that bootstrap instance at disposable storage as well as every app
        # created explicitly by these tests.
        cls._bootstrap_directory = TemporaryDirectory()
        cls._storage_environment = patch.dict(
            os.environ,
            {
                "CONTAINER_STORAGE_DIR": str(
                    Path(cls._bootstrap_directory.name) / "bootstrap-containers"
                )
            },
        )
        cls._storage_environment.start()
        from notebook_grader.config.settings import get_settings

        get_settings.cache_clear()
        from notebook_grader.main import create_app

        cls.create_app = staticmethod(create_app)
        cls._get_settings = staticmethod(get_settings)

    @classmethod
    def tearDownClass(cls):
        cls._get_settings.cache_clear()
        cls._storage_environment.stop()
        cls._bootstrap_directory.cleanup()

    def test_factory_registers_public_routes(self):
        from notebook_grader.config.settings import Settings

        with TemporaryDirectory() as temporary_directory:
            app = self.create_app(
                settings=Settings(
                    container_storage_dir=Path(temporary_directory) / "containers"
                )
            )
            routes = {route.path for route in app.routes}

        self.assertIn("/api/health", routes)
        self.assertIn("/api/containers", routes)
        self.assertIn("/api/containers/{container_id}", routes)
        self.assertIn("/api/containers/{parent_id}/subcontainers", routes)
        self.assertIn("/api/containers/{container_id}/grade", routes)
        self.assertIn("/api/containers/{container_id}/grade/target", routes)
        self.assertIn("/api/containers/{container_id}/jobs", routes)
        self.assertIn("/api/containers/{container_id}/jobs/{job_id}", routes)
        self.assertIn("/api/containers/{container_id}/jobs/reports", routes)
        self.assertIn("/api/rubrics/default", routes)
        self.assertIn("/api/rubrics/parse", routes)

    def test_factory_uses_isolated_repository(self):
        from notebook_grader.config.settings import Settings

        with TemporaryDirectory() as temporary_directory:
            settings = Settings(
                container_storage_dir=Path(temporary_directory) / "containers"
            )
            first = self.create_app(settings=settings)
            second = self.create_app(settings=settings)

        self.assertIsNot(first.state.job_repository, second.state.job_repository)
        self.assertIsNot(
            first.state.container_repository,
            second.state.container_repository,
        )
        self.assertEqual(
            first.state.container_repository.root,
            settings.container_storage_dir.resolve(),
        )
        self.assertEqual(
            first.state.job_repository.root,
            settings.container_storage_dir.resolve(),
        )
