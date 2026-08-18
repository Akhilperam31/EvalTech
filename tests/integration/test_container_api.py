import importlib.util
import os
from datetime import datetime, timezone
from html import escape
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile


DEPENDENCIES_AVAILABLE = all(
    importlib.util.find_spec(name) is not None
    for name in ("fastapi", "httpx", "multipart", "yaml")
)


VALID_RUBRIC = b"""\
name: API rubric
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


class RecordingWorker:
    def __init__(self):
        self.calls = []
        self.target_calls = []

    def run(self, *arguments):
        self.calls.append(arguments)

    def run_target(self, *arguments):
        self.target_calls.append(arguments)


@unittest.skipUnless(DEPENDENCIES_AVAILABLE, "API test dependencies are not installed")
class ContainerApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The main module exposes a ready-made ASGI app at import time. Keep its
        # persistent repository disposable even though these tests create their
        # own explicitly configured app instances below.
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
        from notebook_grader.api.dependencies import get_grading_worker
        from notebook_grader.config.settings import Settings, get_settings

        get_settings.cache_clear()
        from notebook_grader.main import create_app
        from notebook_grader.repositories.container_repository import (
            FileSystemContainerRepository,
        )
        from notebook_grader.repositories.job_repository import InMemoryJobRepository

        cls.TestClient = TestClient
        cls.Settings = Settings
        cls.create_app = staticmethod(create_app)
        cls.FileSystemContainerRepository = FileSystemContainerRepository
        cls.InMemoryJobRepository = InMemoryJobRepository
        cls.get_grading_worker = staticmethod(get_grading_worker)
        cls._get_settings = staticmethod(get_settings)

    @classmethod
    def tearDownClass(cls):
        cls._get_settings.cache_clear()
        cls._storage_environment.stop()
        cls._bootstrap_directory.cleanup()

    def setUp(self):
        self.temporary_directory = TemporaryDirectory()
        self.settings = self.Settings(
            container_storage_dir=Path(self.temporary_directory.name) / "containers",
            max_artifact_bytes=1024 * 1024,
            max_container_bytes=2 * 1024 * 1024,
            max_job_bytes=2 * 1024 * 1024,
        )
        self.jobs = self.InMemoryJobRepository()
        self.containers = self.FileSystemContainerRepository(
            self.settings.container_storage_dir
        )
        self.worker = RecordingWorker()
        app = self.create_app(
            settings=self.settings,
            repository=self.jobs,
            container_repository=self.containers,
        )
        app.dependency_overrides[self.get_grading_worker] = lambda: self.worker
        self.client = self.TestClient(app)

    def tearDown(self):
        self.client.close()
        self.temporary_directory.cleanup()

    def test_rubric_yaml_import_validates_and_preserves_editor_values(self):
        rubric = VALID_RUBRIC.replace(b"points: 10", b"points: 17.5")
        response = self.client.post(
            "/api/rubrics/parse",
            files={"file": ("custom.yml", rubric, "application/x-yaml")},
        )

        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["filename"], "custom.yml")
        self.assertEqual(payload["rubric"]["name"], "API rubric")
        self.assertEqual(payload["rubric"]["hidden_tests"][0]["points"], 17.5)

    def test_rubric_yaml_import_rejects_invalid_content_and_extension(self):
        invalid = self.client.post(
            "/api/rubrics/parse",
            files={"file": ("broken.yaml", b"name: Missing tests\n", "application/x-yaml")},
        )
        wrong_extension = self.client.post(
            "/api/rubrics/parse",
            files={"file": ("rubric.txt", VALID_RUBRIC, "text/plain")},
        )

        self.assertEqual(invalid.status_code, 400, invalid.text)
        self.assertIn("hidden_tests", invalid.json()["detail"])
        self.assertEqual(wrong_extension.status_code, 400, wrong_extension.text)
        self.assertIn(".yaml or .yml", wrong_extension.json()["detail"])

    def _create_root(self, name="Python Assignment"):
        response = self.client.post(
            "/api/containers",
            data={
                "name": name,
                "description": "Container API integration test",
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    @staticmethod
    def _candidate_workbook(
        headers=None,
        rows=None,
        employee_id_width=None,
        scientific_employee_ids=False,
    ):
        headers = headers or ["Name", "Employee ID", "Email", "LOB"]
        rows = rows or [["Akhil Kumar", "HCL001", "akhil@example.com", "Engineering"]]
        worksheet_rows = []
        for row_number, row in enumerate([headers, *rows], start=1):
            cells = []
            for column, value in enumerate(row, start=1):
                number = column
                letters = ""
                while number:
                    number, remainder = divmod(number - 1, 26)
                    letters = chr(65 + remainder) + letters
                if (employee_id_width or scientific_employee_ids) and row_number > 1 and column == 2:
                    raw_value = (
                        f"{int(value) / 100_000_000:.8f}E8"
                        if scientific_employee_ids
                        else str(int(value))
                    )
                    style = ' s="1"' if employee_id_width else ""
                    cells.append(
                        f'<c r="{letters}{row_number}"{style}><v>{raw_value}</v></c>'
                    )
                else:
                    cells.append(
                        f'<c r="{letters}{row_number}" t="inlineStr"><is><t>'
                        f"{escape(str(value))}</t></is></c>"
                    )
            worksheet_rows.append(
                f'<row r="{row_number}">{"".join(cells)}</row>'
            )
        output = BytesIO()
        with ZipFile(output, "w", ZIP_DEFLATED) as archive:
            archive.writestr(
                "xl/workbook.xml",
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                '<sheets><sheet name="Candidates" sheetId="1" r:id="rId1"/></sheets>'
                "</workbook>",
            )
            archive.writestr(
                "xl/_rels/workbook.xml.rels",
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Target="worksheets/sheet1.xml" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/>'
                "</Relationships>",
            )
            archive.writestr(
                "xl/worksheets/sheet1.xml",
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f'<sheetData>{"".join(worksheet_rows)}</sheetData></worksheet>',
            )
            if employee_id_width:
                archive.writestr(
                    "xl/styles.xml",
                    '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                    f'<numFmts count="1"><numFmt numFmtId="164" formatCode="{"0" * employee_id_width}"/></numFmts>'
                    '<cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="164"/></cellXfs>'
                    "</styleSheet>",
                )
        return output.getvalue()

    def _create_subcontainer(
        self,
        parent_id,
        name="Python Assignment - Cohort A",
    ):
        response = self.client.post(
            f"/api/containers/{parent_id}/subcontainers",
            data={
                "name": name,
                "description": "Sub-container API integration test",
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def _create_draft(self, name="Python Assignment"):
        root = self._create_root(f"{name} Collection")
        return self._create_subcontainer(root["id"], name)

    def _configure_container(
        self,
        container_id,
        *,
        with_dataset=True,
        reference=("reference.py", b"answer = 42\n", "text/x-python"),
        max_candidates="3",
        worker_count="1",
        folder_url_path=None,
    ):
        files = [
            ("reference", reference),
            ("rubric", ("rubric.yaml", VALID_RUBRIC, "application/yaml")),
        ]
        if with_dataset:
            files.append(
                ("datasets", ("input.csv", b"value\n42\n", "text/csv"))
            )
        data = {
            "max_candidates": max_candidates,
            "worker_count": worker_count,
        }
        if folder_url_path is not None:
            data["folder_url_path"] = folder_url_path
        response = self.client.put(
            f"/api/containers/{container_id}/configuration",
            data=data,
            files=files,
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def _create_container(self, name="Python Assignment", *, with_dataset=True):
        draft = self._create_draft(name)
        return self._configure_container(
            draft["id"],
            with_dataset=with_dataset,
        )

    def test_create_container_only_requires_identity_and_returns_a_draft(self):
        created = self._create_root("  Draft   assessment  ")

        self.assertEqual(created["name"], "Draft assessment")
        self.assertEqual(created["description"], "Container API integration test")
        self.assertFalse(created["configured"])
        self.assertEqual(created["revision"], 0)
        self.assertIsNone(created["parent_id"])
        self.assertFalse(created["legacy_assessment"])
        self.assertEqual(created["subcontainer_count"], 0)
        self.assertEqual(created.get("recent_jobs"), [])

        fetched = self.client.get(f"/api/containers/{created['id']}")
        listed = self.client.get("/api/containers")
        self.assertEqual(fetched.status_code, 200, fetched.text)
        self.assertFalse(fetched.json()["configured"])
        self.assertEqual(fetched.json()["subcontainer_count"], 0)
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertFalse(listed.json()[0]["configured"])
        self.assertEqual([item["id"] for item in listed.json()], [created["id"]])

    def test_container_identity_can_be_updated_without_changing_configuration_revision(self):
        root = self._create_root("Apex")
        child = self._create_subcontainer(root["id"], "Week 1")
        configured = self._configure_container(child["id"])

        root_update = self.client.put(
            f"/api/containers/{root['id']}",
            data={
                "name": "Apex Program",
                "description": "Updated parent identity",
                "is_default": "true",
            },
        )
        child_update = self.client.put(
            f"/api/containers/{child['id']}",
            data={
                "name": "Week 01",
                "description": "Updated assessment identity",
                "is_default": "true",
            },
        )

        self.assertEqual(root_update.status_code, 200, root_update.text)
        self.assertEqual(root_update.json()["name"], "Apex Program")
        self.assertTrue(root_update.json()["is_default"])
        self.assertEqual(child_update.status_code, 200, child_update.text)
        self.assertEqual(child_update.json()["name"], "Week 01")
        self.assertEqual(child_update.json()["revision"], configured["revision"])
        self.assertEqual(
            child_update.json()["reference"]["filename"],
            configured["reference"]["filename"],
        )

        missing = self.client.put(
            "/api/containers/00000000000000000000000000000000",
            data={"name": "Missing", "description": ""},
        )
        invalid = self.client.put(
            f"/api/containers/{root['id']}",
            data={"name": "x", "description": ""},
        )
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(invalid.status_code, 400)

    def test_configuration_is_scoped_and_each_reconfiguration_creates_a_revision(self):
        draft = self._create_draft()

        configured = self._configure_container(
            draft["id"], folder_url_path="https://files.example.com/apex/week-1"
        )
        self.assertTrue(configured["configured"])
        self.assertEqual(configured["revision"], 1)
        self.assertEqual(configured["reference"]["filename"], "reference.py")
        self.assertEqual(configured["rubric"]["filename"], "rubric.yaml")
        self.assertEqual(configured["settings"]["max_candidates"], 3)
        self.assertEqual(configured["settings"]["worker_count"], 1)
        self.assertEqual(
            configured["settings"]["folder_url_path"],
            "https://files.example.com/apex/week-1",
        )

        reconfigured = self._configure_container(
            draft["id"],
            with_dataset=False,
            reference=("solution.py", b"answer = 84\n", "text/x-python"),
            max_candidates="2",
            worker_count="2",
        )
        self.assertTrue(reconfigured["configured"])
        self.assertEqual(reconfigured["revision"], 2)
        self.assertEqual(reconfigured["reference"]["filename"], "solution.py")
        self.assertEqual(
            [item["filename"] for item in reconfigured["datasets"]],
            ["input.csv"],
        )
        self.assertEqual(reconfigured["settings"]["max_candidates"], 2)
        self.assertEqual(reconfigured["settings"]["worker_count"], 2)
        self.assertEqual(
            reconfigured["settings"]["folder_url_path"],
            "https://files.example.com/apex/week-1",
        )

        container_root = self.settings.container_storage_dir / draft["id"] / "revisions"
        self.assertEqual(
            (container_root / "000001" / "reference" / "reference.py").read_bytes(),
            b"answer = 42\n",
        )
        self.assertEqual(
            (container_root / "000002" / "reference" / "solution.py").read_bytes(),
            b"answer = 84\n",
        )

    def test_configuration_publishes_multiple_hands_on_files(self):
        draft = self._create_draft("Multiple references")
        response = self.client.put(
            f"/api/containers/{draft['id']}/configuration",
            data={"max_candidates": "3", "worker_count": "1"},
            files=[
                ("reference", ("solution-one.py", b"answer = 1\n", "text/x-python")),
                ("reference", ("solution-two.py", b"answer = 2\n", "text/x-python")),
                ("rubric", ("rubric.yaml", VALID_RUBRIC, "application/yaml")),
            ],
        )

        self.assertEqual(response.status_code, 200, response.text)
        configured = response.json()
        self.assertEqual(
            [item["filename"] for item in configured["references"]],
            ["solution-one.py", "solution-two.py"],
        )
        self.assertEqual(
            [item["filename"] for item in configured["artifacts"]["references"]],
            ["solution-one.py", "solution-two.py"],
        )

        updated = self.client.put(
            f"/api/containers/{draft['id']}/configuration",
            data={
                "max_candidates": "4",
                "worker_count": "2",
                "folder_url_path": "https://files.example.com/updated",
            },
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        body = updated.json()
        self.assertEqual(body["revision"], 2)
        self.assertEqual(
            [item["filename"] for item in body["references"]],
            ["solution-one.py", "solution-two.py"],
        )
        self.assertEqual(body["rubric"]["filename"], "rubric.yaml")
        self.assertEqual(body["settings"]["max_candidates"], 4)

        merged = self.client.put(
            f"/api/containers/{draft['id']}/configuration",
            files=[
                ("reference", ("solution-three.py", b"answer = 3\n", "text/x-python")),
            ],
        )
        self.assertEqual(merged.status_code, 200, merged.text)
        self.assertEqual(
            [item["filename"] for item in merged.json()["references"]],
            ["solution-one.py", "solution-three.py", "solution-two.py"],
        )

    def test_rubric_delete_persists_and_last_delete_retains_other_assets(self):
        draft = self._create_draft("Rubric deletion")
        rubric = b"""\
name: First rubric
hands_on_file: solution-one.py
pass_percentage: 70
graph_tests: {enabled: false, max_points: 0}
hidden_tests:
  - {name: First, points: 10, expression: "answer == 1"}
active_rubric_id: rubric-one
rubric_library:
  - id: rubric-one
    name: First rubric
    hands_on_file: solution-one.py
    pass_percentage: 70
    graph_tests: {enabled: false, max_points: 0}
    hidden_tests:
      - {name: First, points: 10, expression: "answer == 1"}
  - id: rubric-two
    name: Second rubric
    hands_on_file: solution-two.py
    pass_percentage: 70
    graph_tests: {enabled: false, max_points: 0}
    hidden_tests:
      - {name: Second, points: 10, expression: "answer == 2"}
"""
        configured = self.client.put(
            f"/api/containers/{draft['id']}/configuration",
            files=[
                ("reference", ("solution-one.py", b"answer = 1\n", "text/x-python")),
                ("reference", ("solution-two.py", b"answer = 2\n", "text/x-python")),
                ("rubric", ("rubrics.yaml", rubric, "application/yaml")),
                ("datasets", ("input.csv", b"value\n1\n", "text/csv")),
            ],
        )
        self.assertEqual(configured.status_code, 200, configured.text)

        first_delete = self.client.delete(
            f"/api/containers/{draft['id']}/rubrics/rubric-one"
        )
        self.assertEqual(first_delete.status_code, 200, first_delete.text)
        self.assertTrue(first_delete.json()["configured"])
        self.assertEqual(
            [item["id"] for item in first_delete.json()["rubric"]["rubric_library"]],
            ["rubric-two"],
        )

        last_delete = self.client.delete(
            f"/api/containers/{draft['id']}/rubrics/rubric-two"
        )
        self.assertEqual(last_delete.status_code, 200, last_delete.text)
        cleared = last_delete.json()
        self.assertFalse(cleared["configured"])
        self.assertNotIn("rubric", cleared)
        self.assertEqual(
            [item["filename"] for item in cleared["references"]],
            ["solution-one.py", "solution-two.py"],
        )
        self.assertEqual(
            [item["filename"] for item in cleared["datasets"]],
            ["input.csv"],
        )

        retained_delete = self.client.delete(
            f"/api/containers/{draft['id']}/references/solution-one.py"
        )
        self.assertEqual(retained_delete.status_code, 200, retained_delete.text)
        self.assertEqual(
            [item["filename"] for item in retained_delete.json()["references"]],
            ["solution-two.py"],
        )
        final_retained_delete = self.client.delete(
            f"/api/containers/{draft['id']}/references/solution-two.py"
        )
        self.assertEqual(final_retained_delete.status_code, 200, final_retained_delete.text)
        self.assertNotIn("references", final_retained_delete.json())
        self.assertEqual(
            [item["filename"] for item in final_retained_delete.json()["datasets"]],
            ["input.csv"],
        )

        replacement = VALID_RUBRIC.replace(
            b"name: API rubric\n",
            b"name: Replacement rubric\nhands_on_file: solution-two.py\n",
        )
        restored = self.client.put(
            f"/api/containers/{draft['id']}/configuration",
            files=[
                ("reference", ("solution-two.py", b"answer = 2\n", "text/x-python")),
                ("rubric", ("replacement.yaml", replacement, "application/yaml")),
            ],
        )
        self.assertEqual(restored.status_code, 200, restored.text)
        self.assertTrue(restored.json()["configured"])
        self.assertEqual(restored.json()["reference_filename"], "solution-two.py")
        self.assertEqual(
            [item["filename"] for item in restored.json()["references"]],
            ["solution-two.py"],
        )

    def test_published_hands_on_files_can_be_deleted_safely(self):
        draft = self._create_draft("Delete references")
        configured = self.client.put(
            f"/api/containers/{draft['id']}/configuration",
            data={"max_candidates": "3", "worker_count": "1"},
            files=[
                ("reference", ("solution-one.py", b"answer = 1\n", "text/x-python")),
                ("reference", ("solution-two.py", b"answer = 2\n", "text/x-python")),
                ("rubric", ("rubric.yaml", VALID_RUBRIC, "application/yaml")),
            ],
        )
        self.assertEqual(configured.status_code, 200, configured.text)

        deleted = self.client.delete(
            f"/api/containers/{draft['id']}/references/solution-two.py"
        )
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertEqual(
            [item["filename"] for item in deleted.json()["references"]],
            ["solution-one.py"],
        )
        self.assertEqual(deleted.json()["revision"], 2)

        final_file = self.client.delete(
            f"/api/containers/{draft['id']}/references/solution-one.py"
        )
        self.assertEqual(final_file.status_code, 400, final_file.text)
        self.assertIn("At least one Hands On file is required", final_file.json()["detail"])

    def test_hands_on_file_linked_to_a_rubric_cannot_be_deleted(self):
        draft = self._create_draft("Linked reference")
        linked_rubric = VALID_RUBRIC.replace(
            b"name: API rubric\n",
            b"name: API rubric\nhands_on_file: solution-two.py\n",
        )
        configured = self.client.put(
            f"/api/containers/{draft['id']}/configuration",
            data={"max_candidates": "3", "worker_count": "1"},
            files=[
                ("reference", ("solution-one.py", b"answer = 1\n", "text/x-python")),
                ("reference", ("solution-two.py", b"answer = 2\n", "text/x-python")),
                ("rubric", ("rubric.yaml", linked_rubric, "application/yaml")),
            ],
        )
        self.assertEqual(configured.status_code, 200, configured.text)

        response = self.client.delete(
            f"/api/containers/{draft['id']}/references/solution-two.py"
        )
        self.assertEqual(response.status_code, 400, response.text)
        self.assertIn('used by rubric "API rubric"', response.json()["detail"])

    def test_grading_is_blocked_until_the_container_is_configured(self):
        draft = self._create_draft()

        response = self.client.post(
            f"/api/containers/{draft['id']}/grade",
            files=[
                ("candidates", ("candidate.py", b"answer = 42\n", "text/x-python"))
            ],
        )

        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["detail"], "Container is not configured")
        self.assertEqual(self.worker.calls, [])
        self.assertEqual(self.jobs.list(draft["id"]), [])

    def test_container_crud_persists_public_artifact_metadata(self):
        created = self._create_container()
        parent_id = created["parent_id"]

        listed = self.client.get("/api/containers")
        fetched = self.client.get(f"/api/containers/{created['id']}")

        self.assertEqual(listed.status_code, 200)
        self.assertEqual([item["id"] for item in listed.json()], [parent_id])
        self.assertEqual(fetched.status_code, 200)
        body = fetched.json()
        self.assertEqual(body["name"], "Python Assignment")
        self.assertTrue(body["configured"])
        self.assertEqual(body["revision"], 1)
        self.assertEqual(body["reference"]["filename"], "reference.py")
        self.assertEqual(body["rubric"]["filename"], "rubric.yaml")
        self.assertEqual(
            [dataset["filename"] for dataset in body["datasets"]],
            ["input.csv"],
        )
        self.assertEqual(body["settings"]["max_candidates"], 3)
        self.assertNotIn("hidden_tests", body["rubric"])

        deleted = self.client.delete(f"/api/containers/{created['id']}")
        self.assertEqual(deleted.status_code, 204, deleted.text)
        self.assertEqual(
            self.client.get(f"/api/containers/{created['id']}").status_code,
            404,
        )
        parent = self.client.get(f"/api/containers/{parent_id}")
        self.assertEqual(parent.status_code, 200, parent.text)
        self.assertEqual(parent.json()["subcontainer_count"], 0)

    def test_grade_and_job_reads_are_scoped_to_the_selected_container(self):
        selected = self._create_container("Selected Assignment")
        other = self._create_container("Other Assignment", with_dataset=False)

        response = self.client.post(
            f"/api/containers/{selected['id']}/grade",
            files=[
                ("candidates", ("candidate.py", b"answer = 42\n", "text/x-python"))
            ],
        )

        self.assertEqual(response.status_code, 202, response.text)
        job = response.json()
        self.assertEqual(job["container_id"], selected["id"])
        self.assertEqual(job["container_revision"], selected["revision"])
        self.assertEqual(job["status"], "running")
        self.assertEqual(len(self.worker.calls), 1)
        worker_call = self.worker.calls[0]
        self.assertEqual(worker_call[3], [("candidate.py", b"answer = 42\n")])
        self.assertEqual(worker_call[5], {"input.csv": b"value\n42\n"})
        self.assertEqual(worker_call[6], selected["id"])
        self.assertEqual(worker_call[7], 1)

        selected_jobs = self.client.get(
            f"/api/containers/{selected['id']}/jobs"
        )
        other_jobs = self.client.get(f"/api/containers/{other['id']}/jobs")
        wrong_scope = self.client.get(
            f"/api/containers/{other['id']}/jobs/{job['id']}"
        )

        self.assertEqual(selected_jobs.status_code, 200)
        self.assertEqual([item["id"] for item in selected_jobs.json()], [job["id"]])
        self.assertEqual(other_jobs.json(), [])
        self.assertEqual(wrong_scope.status_code, 404)

        blocked_delete = self.client.delete(
            f"/api/containers/{selected['id']}"
        )
        self.assertEqual(blocked_delete.status_code, 409)
        self.jobs.update(job["id"], status="complete")
        self.assertEqual(
            self.client.delete(f"/api/containers/{selected['id']}").status_code,
            204,
        )
        self.assertIsNone(self.jobs.get(job["id"]))
        self.assertIsNotNone(self.containers.get(other["id"]))

    def test_target_link_matches_roster_email_folder_and_enqueues_notebook(self):
        parent = self._create_root("Target evaluation")
        child = self._create_subcontainer(parent["id"], "Week One")
        child = self._configure_container(child["id"], with_dataset=False)
        roster = self.client.put(
            f"/api/containers/{parent['id']}/candidates",
            files={
                "file": (
                    "candidates.xlsx",
                    self._candidate_workbook(
                        rows=[
                            ["Akhil Kumar", "HCL001", "akhil@example.com", "Engineering"],
                            ["Not Submitted", "HCL002", "other@example.com", "Engineering"],
                        ]
                    ),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        self.assertEqual(roster.status_code, 200, roster.text)
        target = Path(self.temporary_directory.name) / "evaluation-target"
        candidate_folder = target / "akhil@example.com"
        candidate_folder.mkdir(parents=True)
        notebook = (
            b'{"cells":[{"cell_type":"code","execution_count":null,"id":"answer",'
            b'"metadata":{},"outputs":[],"source":["answer = 42\\n"]}],'
            b'"metadata":{"kernelspec":{"display_name":"Python 3","language":"python",'
            b'"name":"python3"}},"nbformat":4,"nbformat_minor":5}'
        )
        (candidate_folder / "submission.ipynb").write_bytes(notebook)

        response = self.client.post(
            f"/api/containers/{child['id']}/grade/target",
            data={"target_link": str(target)},
        )

        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(response.json()["total"], 1)
        self.assertEqual(len(self.worker.target_calls), 1)
        self.assertEqual(
            [
                (item["candidate"], item["source_name"], item["content"])
                for item in self.worker.target_calls[0][1]
            ],
            [("akhil@example.com.ipynb", "submission.ipynb", notebook)],
        )

        first_job = response.json()
        first_report = {
            "Candidate": "akhil@example.com.ipynb",
            "Final Verdict": "Passed",
            "Score": 100,
            "Maximum": 100,
            "Percentage": 100,
        }
        self.jobs.update(first_job["id"], status="complete", summary=[first_report])
        second_folder = target / "other@example.com"
        second_folder.mkdir()
        (second_folder / "submission.ipynb").write_bytes(notebook)

        second = self.client.post(
            f"/api/containers/{child['id']}/grade/target",
            data={"target_link": str(target)},
        )

        self.assertEqual(second.status_code, 202, second.text)
        self.assertEqual(len(self.worker.target_calls), 2)
        self.assertEqual(
            [
                (item["candidate"], item["source_name"], item["content"])
                for item in self.worker.target_calls[1][1]
            ],
            [("other@example.com.ipynb", "submission.ipynb", notebook)],
        )
        reports = self.client.get(
            f"/api/containers/{child['id']}/jobs/reports"
        )
        self.assertEqual(reports.status_code, 200, reports.text)
        self.assertEqual(reports.json(), [first_report])

        second_report = {
            "Candidate": "other@example.com.ipynb",
            "Final Verdict": "Failed",
            "Score": 60,
            "Maximum": 100,
            "Percentage": 60,
        }
        self.jobs.update(second.json()["id"], status="complete", summary=[second_report])
        repeated = self.client.post(
            f"/api/containers/{child['id']}/grade/target",
            data={"target_link": str(target)},
        )
        self.assertEqual(repeated.status_code, 202, repeated.text)
        self.assertEqual(len(self.worker.target_calls), 2)

    def test_candidate_reevaluation_uses_configured_folder_and_only_selected_email(self):
        parent = self._create_root("Candidate re-evaluation")
        child = self._create_subcontainer(parent["id"], "Week One")
        target = Path(self.temporary_directory.name) / "reevaluation-target"
        notebook = b'{"cells":[],"metadata":{},"nbformat":4,"nbformat_minor":5}'
        for email in ("akhil@example.com", "other@example.com"):
            folder = target / email
            folder.mkdir(parents=True)
            (folder / "submission.ipynb").write_bytes(notebook)
        child = self._configure_container(
            child["id"],
            with_dataset=False,
            folder_url_path=str(target),
        )
        roster = self.client.put(
            f"/api/containers/{parent['id']}/candidates",
            files={
                "file": (
                    "candidates.xlsx",
                    self._candidate_workbook(rows=[
                        ["Akhil Kumar", "HCL001", "akhil@example.com", "Engineering"],
                        ["Other User", "HCL002", "other@example.com", "Operations"],
                    ]),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        self.assertEqual(roster.status_code, 200, roster.text)

        endpoint = (
            f"/api/containers/{child['id']}"
            "/grade/target/candidate/akhil%40example.com"
        )
        first = self.client.post(endpoint)

        self.assertEqual(first.status_code, 202, first.text)
        self.assertEqual(first.json()["candidate_names"], ["akhil@example.com.ipynb"])
        self.assertEqual(
            [item["candidate"] for item in self.worker.target_calls[-1][1]],
            ["akhil@example.com.ipynb"],
        )
        self.jobs.update(
            first.json()["id"],
            status="complete",
            summary=[{"Candidate": "akhil@example.com.ipynb", "Score": 40}],
        )

        second = self.client.post(endpoint)
        duplicate = self.client.post(endpoint)

        self.assertEqual(second.status_code, 202, second.text)
        self.assertNotEqual(second.json()["id"], first.json()["id"])
        self.assertEqual(len(self.worker.target_calls), 2)
        self.assertEqual(duplicate.status_code, 409, duplicate.text)
        self.assertIn("already being evaluated", duplicate.json()["detail"])

    def test_target_link_rejects_missing_or_ambiguous_candidate_notebooks(self):
        parent = self._create_root("Invalid target")
        child = self._create_subcontainer(parent["id"], "Week One")
        child = self._configure_container(child["id"], with_dataset=False)
        self.client.put(
            f"/api/containers/{parent['id']}/candidates",
            files={
                "file": (
                    "candidates.xlsx",
                    self._candidate_workbook(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        target = Path(self.temporary_directory.name) / "invalid-target"
        folder = target / "akhil@example.com"
        folder.mkdir(parents=True)

        response = self.client.post(
            f"/api/containers/{child['id']}/grade/target",
            data={"target_link": str(target)},
        )

        self.assertEqual(response.status_code, 400, response.text)
        self.assertIn("does not contain an .ipynb file", response.json()["detail"])
        self.assertEqual(self.worker.target_calls, [])

        notebook = b'{"cells":[],"metadata":{},"nbformat":4,"nbformat_minor":5}'
        (folder / "akhil@example.com_reference.ipynb").write_bytes(notebook)
        (folder / "unrelated.ipynb").write_bytes(notebook)
        extra = self.client.post(
            f"/api/containers/{child['id']}/grade/target",
            data={"target_link": str(target)},
        )
        self.assertEqual(extra.status_code, 400, extra.text)
        self.assertIn("not linked to the configured rubric", extra.json()["detail"])
        self.assertIn("unrelated.ipynb", extra.json()["detail"])
        self.assertEqual(self.worker.target_calls, [])

    def test_target_link_matches_each_rubric_to_its_hands_on_filename(self):
        parent = self._create_root("Multiple target rubrics")
        child = self._create_subcontainer(parent["id"], "Week Two")
        rubric = b"""\
name: First rubric
hands_on_file: regression.py
pass_percentage: 70
graph_tests: {enabled: false, max_points: 0}
hidden_tests:
  - {name: First answer, points: 10, expression: "answer == 42"}
rubric_library:
  - id: regression-rubric
    name: Regression rubric
    hands_on_file: regression.py
    pass_percentage: 70
    graph_tests: {enabled: false, max_points: 0}
    hidden_tests:
      - {name: Regression answer, points: 10, expression: "answer == 42"}
  - id: classification-rubric
    name: Classification rubric
    hands_on_file: classification.py
    pass_percentage: 80
    graph_tests: {enabled: false, max_points: 0}
    hidden_tests:
      - {name: Classification answer, points: 10, expression: "answer == 7"}
"""
        configured = self.client.put(
            f"/api/containers/{child['id']}/configuration",
            data={"max_candidates": "3", "worker_count": "1"},
            files=[
                ("reference", ("regression.py", b"answer = 42\n", "text/x-python")),
                ("reference", ("classification.py", b"answer = 7\n", "text/x-python")),
                ("rubric", ("rubrics.yaml", rubric, "application/yaml")),
            ],
        )
        self.assertEqual(configured.status_code, 200, configured.text)
        roster = self.client.put(
            f"/api/containers/{parent['id']}/candidates",
            files={
                "file": (
                    "candidates.xlsx",
                    self._candidate_workbook(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        self.assertEqual(roster.status_code, 200, roster.text)
        notebook = (
            b'{"cells":[],"metadata":{},"nbformat":4,"nbformat_minor":5}'
        )
        target = Path(self.temporary_directory.name) / "multiple-rubric-target"
        folder = target / "akhil@example.com"
        folder.mkdir(parents=True)
        (folder / "akhil@example.com_regression.ipynb").write_bytes(notebook)
        (folder / "akhil@example.com_classification.ipynb").write_bytes(notebook)
        (folder / "unrelated.ipynb").write_bytes(notebook)

        unexpected = self.client.post(
            f"/api/containers/{child['id']}/grade/target",
            data={"target_link": str(target)},
        )

        self.assertEqual(unexpected.status_code, 400, unexpected.text)
        self.assertIn("no configured rubric", unexpected.json()["detail"])
        self.assertIn("unrelated.ipynb", unexpected.json()["detail"])
        (folder / "unrelated.ipynb").unlink()

        response = self.client.post(
            f"/api/containers/{child['id']}/grade/target",
            data={"target_link": str(target)},
        )

        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(response.json()["total"], 2)
        assignments = self.worker.target_calls[-1][1]
        self.assertEqual(
            [item["source_name"] for item in assignments],
            [
                "akhil@example.com_regression.ipynb",
                "akhil@example.com_classification.ipynb",
            ],
        )
        self.assertEqual(
            [item["rubric"]["name"] for item in assignments],
            ["Regression rubric", "Classification rubric"],
        )
        self.assertEqual(
            [item["reference"][0] for item in assignments],
            ["regression.py", "classification.py"],
        )

        (folder / "akhil@example.com_classification.ipynb").unlink()
        missing = self.client.post(
            f"/api/containers/{child['id']}/grade/target",
            data={"target_link": str(target)},
        )
        self.assertEqual(missing.status_code, 400, missing.text)
        self.assertIn(
            "akhil@example.com_classification.ipynb",
            missing.json()["detail"],
        )

    def test_invalid_artifacts_and_unknown_container_are_rejected(self):
        draft = self._create_draft("Malformed Reference")
        malformed = self.client.put(
            f"/api/containers/{draft['id']}/configuration",
            files=[
                ("reference", ("reference.py", b"def broken(:\n", "text/x-python")),
                ("rubric", ("rubric.yaml", VALID_RUBRIC, "application/yaml")),
            ],
        )
        unknown_id = "f" * 32
        missing_configuration = self.client.put(
            f"/api/containers/{unknown_id}/configuration",
            files=[
                ("reference", ("reference.py", b"answer = 42\n", "text/x-python")),
                ("rubric", ("rubric.yaml", VALID_RUBRIC, "application/yaml")),
            ],
        )
        missing_grade = self.client.post(
            f"/api/containers/{unknown_id}/grade",
            files=[
                ("candidates", ("candidate.py", b"answer = 42\n", "text/x-python"))
            ],
        )
        missing_jobs = self.client.get(f"/api/containers/{unknown_id}/jobs")

        self.assertEqual(malformed.status_code, 400, malformed.text)
        self.assertIn("invalid syntax", malformed.json()["detail"])
        unchanged_draft = self.client.get(f"/api/containers/{draft['id']}").json()
        self.assertFalse(unchanged_draft["configured"])
        self.assertEqual(unchanged_draft["revision"], 0)
        self.assertEqual(missing_configuration.status_code, 404)
        self.assertEqual(missing_grade.status_code, 404)
        self.assertEqual(missing_jobs.status_code, 404)

    def test_subcontainers_are_created_and_listed_only_under_their_parent(self):
        first_parent = self._create_root("First Product")
        second_parent = self._create_root("Second Product")
        first_child = self._create_subcontainer(first_parent["id"], "First Season")
        second_child = self._create_subcontainer(first_parent["id"], "Second Season")
        other_child = self._create_subcontainer(second_parent["id"], "Other Season")

        roots = self.client.get("/api/containers")
        first_children = self.client.get(
            f"/api/containers/{first_parent['id']}/subcontainers"
        )
        second_children = self.client.get(
            f"/api/containers/{second_parent['id']}/subcontainers"
        )

        self.assertEqual(roots.status_code, 200, roots.text)
        self.assertEqual(
            {item["id"] for item in roots.json()},
            {first_parent["id"], second_parent["id"]},
        )
        root_counts = {item["id"]: item["subcontainer_count"] for item in roots.json()}
        self.assertEqual(root_counts[first_parent["id"]], 2)
        self.assertEqual(root_counts[second_parent["id"]], 1)
        self.assertEqual(first_children.status_code, 200, first_children.text)
        self.assertEqual(
            {item["id"] for item in first_children.json()},
            {first_child["id"], second_child["id"]},
        )
        self.assertTrue(
            all(
                item["parent_id"] == first_parent["id"]
                for item in first_children.json()
            )
        )
        self.assertEqual(
            [item["id"] for item in second_children.json()],
            [other_child["id"]],
        )

        nested = self.client.post(
            f"/api/containers/{first_child['id']}/subcontainers",
            data={"name": "Not allowed", "description": "Nested child"},
        )
        unknown = self.client.get(f"/api/containers/{'f' * 32}/subcontainers")
        self.assertEqual(nested.status_code, 409, nested.text)
        self.assertEqual(
            nested.json()["detail"],
            "Sub-containers cannot contain other sub-containers",
        )
        self.assertEqual(unknown.status_code, 404, unknown.text)

    def test_new_root_cannot_be_configured_or_evaluated(self):
        root = self._create_root("Catalog only")

        configuration = self.client.put(
            f"/api/containers/{root['id']}/configuration",
            files=[
                ("reference", ("reference.py", b"answer = 42\n", "text/x-python")),
                ("rubric", ("rubric.yaml", VALID_RUBRIC, "application/yaml")),
            ],
        )
        grade = self.client.post(
            f"/api/containers/{root['id']}/grade",
            files=[
                ("candidates", ("candidate.py", b"answer = 42\n", "text/x-python"))
            ],
        )

        self.assertEqual(configuration.status_code, 409, configuration.text)
        self.assertEqual(
            configuration.json()["detail"],
            "Only sub-containers can be configured",
        )
        self.assertEqual(grade.status_code, 409, grade.text)
        self.assertEqual(
            grade.json()["detail"],
            "Only sub-containers can be evaluated",
        )
        self.assertEqual(self.worker.calls, [])
        self.assertEqual(self.jobs.list(root["id"]), [])

    def test_each_subcontainer_owns_its_configuration_revision_and_jobs(self):
        parent = self._create_root("Independent assessments")
        first = self._create_subcontainer(parent["id"], "Season One")
        second = self._create_subcontainer(parent["id"], "Season Two")

        first = self._configure_container(first["id"], with_dataset=True)
        first = self._configure_container(
            first["id"],
            with_dataset=False,
            reference=("updated.py", b"answer = 84\n", "text/x-python"),
        )
        second = self._configure_container(second["id"], with_dataset=False)
        response = self.client.post(
            f"/api/containers/{first['id']}/grade",
            files=[
                ("candidates", ("candidate.py", b"answer = 84\n", "text/x-python"))
            ],
        )

        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(first["revision"], 2)
        self.assertEqual(second["revision"], 1)
        self.assertEqual(first["parent_id"], parent["id"])
        self.assertEqual(second["parent_id"], parent["id"])
        self.assertEqual(
            [job["id"] for job in self.jobs.list(first["id"])],
            [response.json()["id"]],
        )
        self.assertEqual(self.jobs.list(second["id"]), [])

    def test_root_delete_cascades_children_and_jobs_but_blocks_running_descendant(self):
        parent = self._create_root("Delete cascade")
        first = self._create_subcontainer(parent["id"], "First child")
        second = self._create_subcontainer(parent["id"], "Second child")
        first = self._configure_container(first["id"])
        second = self._configure_container(second["id"], with_dataset=False)
        grade = self.client.post(
            f"/api/containers/{first['id']}/grade",
            files=[
                ("candidates", ("candidate.py", b"answer = 42\n", "text/x-python"))
            ],
        )
        self.assertEqual(grade.status_code, 202, grade.text)
        job_id = grade.json()["id"]

        blocked = self.client.delete(f"/api/containers/{parent['id']}")
        self.assertEqual(blocked.status_code, 409, blocked.text)
        self.assertIn("running job", blocked.json()["detail"].lower())
        self.assertIsNotNone(self.containers.get(parent["id"]))
        self.assertIsNotNone(self.containers.get(first["id"]))
        self.jobs.update(job_id, status="complete")

        deleted = self.client.delete(f"/api/containers/{parent['id']}")
        self.assertEqual(deleted.status_code, 204, deleted.text)
        self.assertIsNone(self.containers.get(parent["id"]))
        self.assertIsNone(self.containers.get(first["id"]))
        self.assertIsNone(self.containers.get(second["id"]))
        self.assertIsNone(self.jobs.get(job_id))

    def test_child_delete_is_isolated_from_parent_siblings_and_their_jobs(self):
        parent = self._create_root("Delete one child")
        first = self._configure_container(
            self._create_subcontainer(parent["id"], "Removable child")["id"]
        )
        second = self._configure_container(
            self._create_subcontainer(parent["id"], "Retained child")["id"]
        )
        first_grade = self.client.post(
            f"/api/containers/{first['id']}/grade",
            files=[
                ("candidates", ("first.py", b"answer = 42\n", "text/x-python"))
            ],
        )
        second_grade = self.client.post(
            f"/api/containers/{second['id']}/grade",
            files=[
                ("candidates", ("second.py", b"answer = 42\n", "text/x-python"))
            ],
        )
        self.assertEqual(first_grade.status_code, 202, first_grade.text)
        self.assertEqual(second_grade.status_code, 202, second_grade.text)
        first_job_id = first_grade.json()["id"]
        second_job_id = second_grade.json()["id"]
        self.jobs.update(first_job_id, status="complete")
        self.jobs.update(second_job_id, status="complete")

        deleted = self.client.delete(f"/api/containers/{first['id']}")

        self.assertEqual(deleted.status_code, 204, deleted.text)
        self.assertIsNone(self.containers.get(first["id"]))
        self.assertIsNone(self.jobs.get(first_job_id))
        self.assertIsNotNone(self.containers.get(parent["id"]))
        self.assertIsNotNone(self.containers.get(second["id"]))
        self.assertIsNotNone(self.jobs.get(second_job_id))
        self.assertEqual(
            self.client.get(f"/api/containers/{parent['id']}").json()[
                "subcontainer_count"
            ],
            1,
        )

    def test_configured_pre_hierarchy_container_remains_a_legacy_assessment(self):
        legacy_id = self.containers.new_id()
        timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.containers.create(
            {
                "id": legacy_id,
                "name": "Legacy assessment",
                "description": "Created before hierarchy metadata existed",
                "created_at": timestamp,
                "updated_at": timestamp,
                "reference_filename": "reference.py",
                "rubric_filename": "rubric.yaml",
                "dataset_filenames": [],
                "settings": {
                    "kernel_name": "python3",
                    "max_candidates": 3,
                    "worker_count": 1,
                },
                "recent_jobs": [],
                "revision": 1,
            },
            ("reference.py", b"answer = 42\n"),
            ("rubric.yaml", VALID_RUBRIC),
            {},
        )

        fetched = self.client.get(f"/api/containers/{legacy_id}")
        grade = self.client.post(
            f"/api/containers/{legacy_id}/grade",
            files=[
                ("candidates", ("candidate.py", b"answer = 42\n", "text/x-python"))
            ],
        )

        self.assertEqual(fetched.status_code, 200, fetched.text)
        self.assertTrue(fetched.json()["legacy_assessment"])
        self.assertTrue(fetched.json()["configured"])
        self.assertIsNone(fetched.json()["parent_id"])
        self.assertEqual(grade.status_code, 202, grade.text)
        self.assertEqual(grade.json()["container_id"], legacy_id)

    def test_parent_candidate_roster_requires_and_persists_exact_excel_columns(self):
        parent = self._create_root("Apex")
        child = self._create_subcontainer(parent["id"], "Week 1")

        empty = self.client.get(
            f"/api/containers/{parent['id']}/candidates"
        )
        uploaded = self.client.put(
            f"/api/containers/{parent['id']}/candidates",
            files={
                "file": (
                    "apex-candidates.xlsx",
                    self._candidate_workbook(
                        rows=[
                            ["Akhil Kumar", "HCL001", "akhil@example.com", "Engineering"],
                            ["Riya Singh", "HCL002", "riya@example.com", "Finance"],
                        ]
                    ),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        fetched = self.client.get(
            f"/api/containers/{parent['id']}/candidates"
        )

        self.assertEqual(empty.status_code, 200, empty.text)
        self.assertEqual(empty.json()["candidates"], [])
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        self.assertEqual(uploaded.json()["filename"], "apex-candidates.xlsx")
        self.assertEqual(
            uploaded.json()["candidates"],
            [
                {
                    "name": "Akhil Kumar",
                    "employee_id": "HCL001",
                    "email": "akhil@example.com",
                    "lob": "Engineering",
                },
                {
                    "name": "Riya Singh",
                    "employee_id": "HCL002",
                    "email": "riya@example.com",
                    "lob": "Finance",
                },
            ],
        )
        self.assertEqual(fetched.json(), uploaded.json())

        extra_column = self.client.put(
            f"/api/containers/{parent['id']}/candidates",
            files={
                "file": (
                    "invalid.xlsx",
                    self._candidate_workbook(
                        headers=["Name", "Employee ID", "Email", "LOB", "Location"],
                        rows=[["User", "HCL003", "user@example.com", "HR", "Noida"]],
                    ),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        child_upload = self.client.put(
            f"/api/containers/{child['id']}/candidates",
            files={"file": ("child.xlsx", self._candidate_workbook())},
        )

        self.assertEqual(extra_column.status_code, 400, extra_column.text)
        self.assertIn("exactly", extra_column.json()["detail"])
        self.assertEqual(child_upload.status_code, 409, child_upload.text)
        self.assertEqual(
            self.client.get(
                f"/api/containers/{parent['id']}/candidates"
            ).json(),
            uploaded.json(),
        )

        formatted_id = self.client.put(
            f"/api/containers/{parent['id']}/candidates",
            files={
                "file": (
                    "formatted-ids.xlsx",
                    self._candidate_workbook(
                        rows=[["Numeric User", "000123", "numeric@example.com", "HR"]],
                        employee_id_width=6,
                    ),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        self.assertEqual(formatted_id.status_code, 200, formatted_id.text)
        self.assertEqual(
            formatted_id.json()["candidates"][0]["employee_id"], "000123"
        )

        scientific_id = self.client.put(
            f"/api/containers/{parent['id']}/candidates",
            files={
                "file": (
                    "scientific-ids.xlsx",
                    self._candidate_workbook(
                        rows=[
                            [
                                "Scientific User",
                                "123567899",
                                "scientific@example.com",
                                "Engineering",
                            ]
                        ],
                        scientific_employee_ids=True,
                    ),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        self.assertEqual(scientific_id.status_code, 200, scientific_id.text)
        self.assertEqual(
            scientific_id.json()["candidates"][0]["employee_id"], "123567899"
        )

        edited = self.client.put(
            f"/api/containers/{parent['id']}/candidates/rows",
            json={
                "candidates": [
                    {
                        "name": "Edited User",
                        "employee_id": "000045",
                        "email": "edited@example.com",
                        "lob": "Operations",
                    },
                    {
                        "name": "Added User",
                        "employee_id": "HCL900",
                        "email": "added@example.com",
                        "lob": "Engineering",
                    },
                ]
            },
        )
        downloaded = self.client.get(
            f"/api/containers/{parent['id']}/candidates/download"
        )
        reuploaded = self.client.put(
            f"/api/containers/{parent['id']}/candidates",
            files={
                "file": (
                    "downloaded-roster.xlsx",
                    downloaded.content,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )

        self.assertEqual(edited.status_code, 200, edited.text)
        self.assertEqual(edited.json()["candidates"][0]["employee_id"], "000045")
        self.assertEqual(downloaded.status_code, 200, downloaded.text)
        self.assertEqual(
            downloaded.headers["content-type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.assertIn("attachment", downloaded.headers["content-disposition"])
        self.assertEqual(reuploaded.status_code, 200, reuploaded.text)
        self.assertEqual(reuploaded.json()["candidates"], edited.json()["candidates"])

        incomplete_edit = self.client.put(
            f"/api/containers/{parent['id']}/candidates/rows",
            json={
                "candidates": [
                    {
                        "name": "Incomplete",
                        "employee_id": "",
                        "email": "incomplete@example.com",
                        "lob": "HR",
                    }
                ]
            },
        )
        self.assertEqual(incomplete_edit.status_code, 400, incomplete_edit.text)

    def test_submission_check_matches_candidate_emails_to_configured_folders(self):
        parent = self._create_root("Apex")
        child = self._create_subcontainer(parent["id"], "Week 1")
        submission_directory = Path(self.temporary_directory.name) / "submissions"
        submission_directory.mkdir()
        (submission_directory / "AKHIL@example.com").mkdir()
        (submission_directory / "unrelated@example.com").mkdir()
        self._configure_container(
            child["id"], folder_url_path=str(submission_directory)
        )
        uploaded = self.client.put(
            f"/api/containers/{parent['id']}/candidates",
            files={
                "file": (
                    "candidates.xlsx",
                    self._candidate_workbook(
                        rows=[
                            ["Akhil", "HCL001", "akhil@example.com", "Engineering"],
                            ["Riya", "HCL002", "riya@example.com", "Finance"],
                        ]
                    ),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)

        checked = self.client.post(
            f"/api/containers/{parent['id']}/subcontainers/{child['id']}/submissions/check"
        )

        self.assertEqual(checked.status_code, 200, checked.text)
        payload = checked.json()
        self.assertEqual(
            payload["results"],
            [
                {
                    "email": "akhil@example.com",
                    "submitted": True,
                    "updated_on": payload["checked_at"],
                },
                {
                    "email": "riya@example.com",
                    "submitted": False,
                    "updated_on": payload["checked_at"],
                },
            ],
        )
        saved = self.client.get(
            f"/api/containers/{parent['id']}/subcontainers/{child['id']}/submissions/status"
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json(), payload)
        (submission_directory / "AKHIL@example.com").rmdir()
        rechecked = self.client.post(
            f"/api/containers/{parent['id']}/subcontainers/{child['id']}/submissions/check"
        )
        self.assertEqual(rechecked.status_code, 200, rechecked.text)
        self.assertTrue(rechecked.json()["results"][0]["submitted"])
        self.assertEqual(
            rechecked.json()["results"][0]["updated_on"],
            payload["results"][0]["updated_on"],
        )
        downloaded = self.client.get(
            f"/api/containers/{parent['id']}/subcontainers/{child['id']}/submissions/download"
        )
        self.assertEqual(downloaded.status_code, 200, downloaded.text)
        self.assertIn("submission-management.xlsx", downloaded.headers["content-disposition"])
        with ZipFile(BytesIO(downloaded.content)) as workbook:
            sheet = workbook.read("xl/worksheets/sheet1.xml").decode("utf-8")
        for value in ("Submitted", "Updated On", "akhil@example.com", "Yes", "riya@example.com", "No"):
            self.assertIn(f">{value}<", sheet)

    def test_evaluation_report_download_uses_only_selected_column_order(self):
        parent = self._create_root("Apex")
        child = self._create_subcontainer(parent["id"], "Week 1")
        endpoint = (
            f"/api/containers/{parent['id']}/subcontainers/{child['id']}"
            "/evaluation-report/download"
        )

        downloaded = self.client.post(
            endpoint,
            json={
                "columns": ["comments", "name", "email_content"],
                "rows": [{
                    "name": "Akhil",
                    "comments": "Review the failed tests",
                    "email_content": "Subject: Evaluation feedback",
                }],
            },
        )

        self.assertEqual(downloaded.status_code, 200, downloaded.text)
        self.assertIn("evaluation-report.xlsx", downloaded.headers["content-disposition"])
        with ZipFile(BytesIO(downloaded.content)) as workbook:
            sheet = workbook.read("xl/worksheets/sheet1.xml").decode("utf-8")
        self.assertLess(sheet.index(">Comments<"), sheet.index(">Name<"))
        self.assertLess(sheet.index(">Name<"), sheet.index(">Email<"))
        self.assertNotIn(">Employee ID<", sheet)
        self.assertIn(">Review the failed tests<", sheet)

        invalid = self.client.post(
            endpoint,
            json={"columns": ["name", "name"], "rows": []},
        )
        self.assertEqual(invalid.status_code, 400, invalid.text)

    def test_active_dataset_delete_publishes_an_immutable_revision(self):
        configured = self._create_container("Dataset deletion", with_dataset=True)
        original_revision = configured["revision"]

        deleted = self.client.delete(
            f"/api/containers/{configured['id']}/datasets/input.csv"
        )

        self.assertEqual(deleted.status_code, 200, deleted.text)
        payload = deleted.json()
        self.assertEqual(payload["revision"], original_revision + 1)
        self.assertEqual(payload["dataset_filenames"], [])
        self.assertEqual(payload["artifacts"]["datasets"], [])
        old_dataset = (
            self.settings.container_storage_dir
            / configured["id"]
            / "revisions"
            / f"{original_revision:06d}"
            / "datasets"
            / "input.csv"
        )
        self.assertTrue(old_dataset.is_file())

    def test_dataset_upload_is_published_immediately(self):
        configured = self._create_container("Dataset upload", with_dataset=False)

        uploaded = self.client.post(
            f"/api/containers/{configured['id']}/datasets",
            files=[
                ("datasets", ("customers.csv", b"id,name\n1,Akhil\n", "text/csv")),
                ("datasets", ("regions.json", b'{"north": 1}', "application/json")),
            ],
        )

        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        payload = uploaded.json()
        self.assertEqual(payload["revision"], configured["revision"] + 1)
        self.assertEqual(payload["dataset_filenames"], ["customers.csv", "regions.json"])
        self.assertEqual(
            [item["filename"] for item in payload["artifacts"]["datasets"]],
            ["customers.csv", "regions.json"],
        )



if __name__ == "__main__":
    unittest.main()
