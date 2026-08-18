import importlib.util
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


DEPENDENCIES_AVAILABLE = all(
    importlib.util.find_spec(name) is not None for name in ("fastapi", "httpx")
)
PROJECT_ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(
    DEPENDENCIES_AVAILABLE,
    "frontend integration-test dependencies are not installed",
)
class FrontendNavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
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

        from fastapi.testclient import TestClient
        from notebook_grader.config.settings import Settings, get_settings

        get_settings.cache_clear()
        from notebook_grader.main import create_app

        cls._get_settings = staticmethod(get_settings)
        cls._client_type = TestClient
        cls._create_app = staticmethod(create_app)
        cls._settings_type = Settings

    @classmethod
    def tearDownClass(cls):
        cls._get_settings.cache_clear()
        cls._storage_environment.stop()
        cls._bootstrap_directory.cleanup()

    def setUp(self):
        self._temporary_directory = TemporaryDirectory()
        settings = self._settings_type(
            frontend_dir=PROJECT_ROOT / "frontend",
            container_storage_dir=Path(self._temporary_directory.name) / "containers",
        )
        self.client = self._client_type(self._create_app(settings=settings))

    def tearDown(self):
        self.client.close()
        self._temporary_directory.cleanup()

    def test_each_hierarchy_deep_link_serves_the_same_built_react_shell(self):
        responses = [
            self.client.get("/"),
            self.client.get("/containers/parent-123"),
            self.client.get("/containers/parent-123/subcontainers/assessment-456"),
        ]

        for response in responses:
            self.assertEqual(response.status_code, 200, response.text)
            self.assertTrue(response.headers["content-type"].startswith("text/html"))
            self.assertIn('<div id="root"></div>', response.text)
            self.assertRegex(response.text, r'src="/assets/[^\"]+\.js"')
            self.assertRegex(response.text, r'href="/assets/[^\"]+\.css"')

        self.assertEqual(responses[0].content, responses[1].content)
        self.assertEqual(responses[0].content, responses[2].content)

    def test_every_built_asset_link_is_served_with_the_expected_content_type(self):
        shell = self.client.get("/")
        links = re.findall(r'(?:src|href)="(/assets/[^"]+)"', shell.text)
        self.assertGreaterEqual(len(links), 2)

        responses = [self.client.get(link) for link in links]
        for response in responses:
            self.assertEqual(response.status_code, 200, response.text[:300])
        content_types = {response.headers["content-type"].split(";")[0] for response in responses}
        self.assertIn("text/javascript", content_types)
        self.assertIn("text/css", content_types)

    def test_unrelated_paths_are_not_mistaken_for_application_pages(self):
        response = self.client.get("/containers/parent-123/unknown")
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
