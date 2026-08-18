from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from notebook_grader.config.settings import Settings
from notebook_grader.repositories.container_repository import (
    ContainerIntegrityError,
    FileSystemContainerRepository,
)
from notebook_grader.services.container_service import (
    ContainerService,
    ContainerValidationError,
)


VALID_RUBRIC = b"""\
name: Minimal rubric
description: Used by service tests
pass_percentage: 70
timeout_seconds: 30
graph_tests:
  enabled: false
  max_points: 0
hidden_tests:
  - name: Answer exists
    points: 10
    expression: "answer == 42"
"""


class ContainerServiceTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = TemporaryDirectory()
        self.settings = Settings(
            container_storage_dir=Path(self.temporary_directory.name) / "containers",
            max_artifact_bytes=1024,
            max_container_bytes=2048,
            max_datasets_per_container=2,
        )
        self.repository = FileSystemContainerRepository(
            self.settings.container_storage_dir
        )
        self.service = ContainerService(self.repository, self.settings)

    def tearDown(self):
        self.temporary_directory.cleanup()

    def _create(self, **changes):
        values = {
            "name": "  Python   Basics  ",
            "description": "  Introductory   assignment ",
            "reference": ("reference.py", b"answer = 42\n"),
            "rubric": ("rubric.yaml", VALID_RUBRIC),
            "datasets": [("input data.csv", b"value\n42\n")],
        }
        values.update(changes)
        return self.service.create(**values)

    def test_create_normalizes_metadata_and_loads_exact_container_assets(self):
        created = self._create()
        reference, rubric, datasets = self.service.load_assets(created["id"])

        self.assertEqual(created["name"], "Python Basics")
        self.assertEqual(created["description"], "Introductory assignment")
        self.assertEqual(created["revision"], 1)
        self.assertEqual(reference, ("reference.py", b"answer = 42\n"))
        self.assertEqual(rubric["name"], "Minimal rubric")
        self.assertEqual(rubric["total_points"], 100.0)
        self.assertEqual(datasets, {"input data.csv": b"value\n42\n"})

    def test_rejects_invalid_container_configuration(self):
        cases = {
            "short name": {"name": "x"},
            "unsupported reference": {"reference": ("reference.txt", b"answer")},
            "unsupported rubric extension": {"rubric": ("rubric.json", VALID_RUBRIC)},
            "empty artifact": {"reference": ("reference.py", b"")},
            "path in filename": {"reference": ("../reference.py", b"answer")},
            "too many datasets": {
                "datasets": [
                    ("one.csv", b"1"),
                    ("two.csv", b"2"),
                    ("three.csv", b"3"),
                ]
            },
            "duplicate case-insensitive dataset names": {
                "datasets": [("Input.csv", b"1"), ("input.csv", b"2")]
            },
            "duplicate unicode-equivalent dataset names": {
                "datasets": [("caf\u00e9.csv", b"1"), ("cafe\u0301.csv", b"2")]
            },
            "duplicate case-insensitive dataset names": {
                "datasets": [("INPUT.csv", b"1"), ("input.csv", b"2")]
            },
            "reserved runtime dataset name": {
                "datasets": [("submission.ipynb", b"reserved")]
            },
            "oversized artifact": {"reference": ("reference.py", b"x" * 1025)},
            "invalid candidate limit": {"max_candidates": 0},
            "invalid worker count": {"worker_count": 0},
        }
        for label, changes in cases.items():
            with self.subTest(case=label):
                with self.assertRaises(ContainerValidationError):
                    self._create(**changes)

    def test_invalid_rubric_does_not_leave_partial_container_directory(self):
        with self.assertRaises(ValueError):
            self._create(rubric=("rubric.yaml", b"name: missing hidden tests\n"))

        self.assertEqual(self.service.list(), [])
        self.assertEqual(list(self.settings.container_storage_dir.iterdir()), [])

    def test_detects_corrupted_stored_artifact(self):
        created = self._create()
        dataset_path = (
            self.settings.container_storage_dir
            / created["id"]
            / "revisions"
            / "000001"
            / "datasets"
            / "input data.csv"
        )
        dataset_path.write_bytes(b"tampered")

        with self.assertRaises(ContainerIntegrityError):
            self.service.load_assets(created["id"])

    def test_evaluation_matrix_reports_a_missing_rubric_reference(self):
        rubric = VALID_RUBRIC.replace(
            b"description: Used by service tests\n",
            b"description: Used by service tests\nhands_on_file: reference.py\n",
        )
        created = self._create(rubric=("rubric.yaml", rubric))

        with patch.object(self.repository, "load_references", return_value={}):
            with self.assertRaisesRegex(
                ContainerIntegrityError,
                "Hands On file.*is missing",
            ):
                self.service.load_evaluation_matrix(created["id"])

    def test_update_identity_normalizes_fields_and_keeps_one_default_per_scope(self):
        first = self.service.create(name="Apex", description="First container")
        second = self.service.create(name="Nova", description="Second container")

        first_update = self.service.update_identity(
            first["id"],
            name="  Apex   Program ",
            description="  Updated   description ",
            is_default=True,
        )
        second_update = self.service.update_identity(
            second["id"],
            name="Nova",
            description="Second container",
            is_default=True,
        )

        self.assertEqual(first_update["name"], "Apex Program")
        self.assertEqual(first_update["description"], "Updated description")
        self.assertFalse(self.service.get(first["id"])["is_default"])
        self.assertTrue(second_update["is_default"])
        self.assertEqual(second_update["revision"], 0)


if __name__ == "__main__":
    unittest.main()
