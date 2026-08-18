import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import uuid

from notebook_grader.repositories.job_repository import (
    FileSystemJobRepository,
    InMemoryJobRepository,
)


class JobRepositoryTests(unittest.TestCase):
    def test_job_store_returns_copies(self):
        store = InMemoryJobRepository()
        created = store.create("job-1", {"status": "running"})
        created["status"] = "changed-outside-store"

        self.assertEqual(store.get("job-1"), {"status": "running"})

    def test_job_store_updates_existing_job(self):
        store = InMemoryJobRepository()
        store.create("job-1", {"status": "running", "completed": 0})

        updated = store.update("job-1", status="complete", completed=1)

        self.assertEqual(updated, {"status": "complete", "completed": 1})

    def test_job_store_deep_copies_nested_values(self):
        store = InMemoryJobRepository()
        created = store.create("job-1", {"status": "running", "details": []})
        created["details"].append({"unexpected": True})

        self.assertEqual(store.get("job-1")["details"], [])

    def test_job_store_lists_only_jobs_for_requested_container(self):
        store = InMemoryJobRepository()
        store.create("job-1", {"status": "complete", "container_id": "container-a"})
        store.create("job-2", {"status": "running", "container_id": "container-b"})
        store.create("legacy-job", {"status": "complete"})

        self.assertEqual(
            [job["container_id"] for job in store.list("container-a")],
            ["container-a"],
        )
        self.assertEqual(len(store.list()), 3)


class FileSystemJobRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = TemporaryDirectory()
        self.root = Path(self.temporary_directory.name) / "jobs"
        self.repository = FileSystemJobRepository(self.root)
        self.first_container_id = uuid.uuid4().hex
        self.second_container_id = uuid.uuid4().hex

    def tearDown(self):
        self.temporary_directory.cleanup()

    def _create(self, container_id, *, status="complete", job_id=None):
        job_id = job_id or uuid.uuid4().hex
        return self.repository.create(
            job_id,
            {
                "id": job_id,
                "container_id": container_id,
                "container_revision": 1,
                "status": status,
                "total": 1,
                "completed": 1 if status == "complete" else 0,
                "summary": [],
                "details": [],
            },
        )

    def test_jobs_are_available_after_repository_restart(self):
        created = self._create(self.first_container_id)
        self.repository.update(
            created["id"],
            report_date="2026-08-17 12:30",
            summary=[{"Final Verdict": "Passed"}],
        )

        restarted = FileSystemJobRepository(self.root)
        loaded = restarted.get(created["id"])

        self.assertEqual(loaded["container_id"], self.first_container_id)
        self.assertEqual(loaded["summary"], [{"Final Verdict": "Passed"}])
        self.assertEqual(
            [job["id"] for job in restarted.list(self.first_container_id)],
            [created["id"]],
        )

    def test_filter_and_delete_are_isolated_by_container(self):
        first_job = self._create(self.first_container_id)
        second_job = self._create(self.second_container_id)

        self.assertEqual(
            [job["id"] for job in self.repository.list(self.first_container_id)],
            [first_job["id"]],
        )
        self.repository.delete_for_container(self.first_container_id)

        self.assertIsNone(self.repository.get(first_job["id"]))
        self.assertEqual(
            self.repository.get(second_job["id"])["container_id"],
            self.second_container_id,
        )
        restarted = FileSystemJobRepository(self.root)
        self.assertEqual(restarted.list(self.first_container_id), [])
        self.assertEqual(
            [job["id"] for job in restarted.list(self.second_container_id)],
            [second_job["id"]],
        )

    def test_restart_marks_interrupted_running_jobs_failed(self):
        running = self._create(self.first_container_id, status="running")
        complete = self._create(self.first_container_id, status="complete")

        restarted = FileSystemJobRepository(self.root)
        recovered = restarted.get(running["id"])

        self.assertEqual(recovered["status"], "failed")
        self.assertIsNone(recovered["current"])
        self.assertIn("restarted", recovered["error"])
        self.assertEqual(restarted.get(complete["id"])["status"], "complete")

    def test_rejects_invalid_job_and_container_ids(self):
        with self.assertRaises(ValueError):
            self.repository.create(
                "../job",
                {
                    "id": "../job",
                    "container_id": self.first_container_id,
                    "status": "running",
                },
            )
        with self.assertRaises(ValueError):
            self.repository.create(
                uuid.uuid4().hex,
                {
                    "container_id": "../container",
                    "status": "running",
                },
            )

    def test_migrates_legacy_job_layout_without_losing_history(self):
        job_id = uuid.uuid4().hex
        container_path = self.root / self.first_container_id
        container_path.mkdir(parents=True, exist_ok=True)
        legacy_path = self.root / "_jobs" / self.first_container_id
        legacy_path.mkdir(parents=True)
        (legacy_path / f"{job_id}.json").write_text(
            json.dumps(
                {
                    "id": job_id,
                    "container_id": self.first_container_id,
                    "status": "complete",
                }
            ),
            encoding="utf-8",
        )

        migrated = FileSystemJobRepository(self.root)

        self.assertEqual(migrated.get(job_id)["status"], "complete")
        self.assertTrue(
            (container_path / "jobs" / f"{job_id}.json").is_file()
        )
        self.assertFalse(legacy_path.exists())
