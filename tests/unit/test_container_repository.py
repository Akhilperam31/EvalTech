from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from notebook_grader.repositories.container_repository import (
    ContainerNotFoundError,
    FileSystemContainerRepository,
)


class ContainerRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = TemporaryDirectory()
        self.root = Path(self.temporary_directory.name) / "containers"
        self.repository = FileSystemContainerRepository(self.root)

    def tearDown(self):
        self.temporary_directory.cleanup()

    def _create_container(self, *, name="Data Science Assignment"):
        container_id = self.repository.new_id()
        timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        record = {
            "id": container_id,
            "name": name,
            "description": "A test container",
            "created_at": timestamp,
            "updated_at": timestamp,
            "reference_filename": "reference.py",
            "rubric_filename": "rubric.yaml",
            "dataset_filenames": ["input.csv"],
            "rubric": {"name": "Test rubric"},
            "recent_jobs": [],
            "revision": 1,
        }
        created = self.repository.create(
            record,
            ("reference.py", b"answer = 42\n"),
            ("rubric.yaml", b"name: Test rubric\n"),
            {"input.csv": b"value\n42\n"},
        )
        return container_id, created

    def test_create_get_list_and_load_assets_round_trip(self):
        container_id, created = self._create_container()

        created["name"] = "Changed outside repository"
        loaded = self.repository.get(container_id)
        reference, rubric, datasets = self.repository.load_assets(container_id)

        self.assertEqual(loaded["name"], "Data Science Assignment")
        self.assertEqual(self.repository.list(), [loaded])
        self.assertEqual(reference, ("reference.py", b"answer = 42\n"))
        self.assertEqual(rubric, ("rubric.yaml", b"name: Test rubric\n"))
        self.assertEqual(datasets, {"input.csv": b"value\n42\n"})

    def test_delete_removes_only_the_requested_container(self):
        first_id, _ = self._create_container(name="First")
        second_id, _ = self._create_container(name="Second")

        self.repository.delete(first_id)

        self.assertIsNone(self.repository.get(first_id))
        self.assertEqual(self.repository.get(second_id)["name"], "Second")
        with self.assertRaises(ContainerNotFoundError):
            self.repository.load_assets(first_id)

    def test_update_identity_preserves_revision_assets_and_history(self):
        container_id, created = self._create_container()
        updated = self.repository.update_identity(
            container_id,
            name="Renamed assignment",
            description="Updated description",
            is_default=True,
            updated_at="2026-08-18T10:00:00+00:00",
        )
        reference, rubric, datasets = self.repository.load_assets(container_id)

        self.assertEqual(updated["name"], "Renamed assignment")
        self.assertEqual(updated["description"], "Updated description")
        self.assertTrue(updated["is_default"])
        self.assertEqual(updated["revision"], created["revision"])
        self.assertEqual(reference[0], "reference.py")
        self.assertEqual(rubric[0], "rubric.yaml")
        self.assertEqual(datasets, {"input.csv": b"value\n42\n"})

    def test_rejects_container_ids_that_could_escape_storage_root(self):
        for unsafe_id in ("../outside", "/tmp/outside", "", "not-a-uuid"):
            with self.subTest(container_id=unsafe_id):
                with self.assertRaises(ContainerNotFoundError):
                    self.repository.get(unsafe_id)

    def test_record_job_keeps_latest_result_and_computes_history_totals(self):
        container_id, _ = self._create_container()
        job = {
            "id": "job-1",
            "container_id": container_id,
            "status": "complete",
            "total": 2,
            "report_date": "2026-08-17 12:30",
            "summary": [
                {"Final Verdict": "Passed"},
                {"Final Verdict": "Failed"},
            ],
        }

        updated = self.repository.record_job(container_id, job)
        self.repository.record_job(container_id, {**job, "status": "failed"})
        reloaded = self.repository.get(container_id)

        self.assertEqual(updated["recent_jobs"][0]["passed"], 1)
        self.assertEqual(updated["recent_jobs"][0]["failed"], 1)
        self.assertEqual(len(reloaded["recent_jobs"]), 1)
        self.assertEqual(reloaded["recent_jobs"][0]["status"], "failed")

    def test_record_job_rejects_cross_container_history(self):
        first_id, _ = self._create_container(name="First")
        second_id, _ = self._create_container(name="Second")

        with self.assertRaises(ValueError):
            self.repository.record_job(
                second_id,
                {
                    "id": "job-1",
                    "container_id": first_id,
                    "status": "complete",
                    "total": 0,
                    "summary": [],
                },
            )


if __name__ == "__main__":
    unittest.main()
