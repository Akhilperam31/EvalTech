import unittest
from unittest.mock import patch

from notebook_grader.config.settings import Settings
from notebook_grader.repositories.job_repository import InMemoryJobRepository
from notebook_grader.services.grading_service import GradingService
from notebook_grader.services.reporting import build_email_fields


class TargetGradingServiceTests(unittest.TestCase):
    def test_feedback_uses_no_resubmission_note_and_container_signature(self):
        _subject, body = build_email_fields(
            "candidate.ipynb",
            60,
            "Failed",
            "Cell 3",
            "Assertion failed",
            ["Reference solution"],
            "Apex",
        )

        self.assertIn(
            "Please fix the identified cells based on the reference solution provided above "
            "and re-run all cells in the notebook.",
            body,
        )
        self.assertIn(
            "**Note:** There is no need to resubmit the notebook, as the submission has "
            "already been evaluated.",
            body,
        )
        self.assertIn(
            "Regards,\n**Apex**\nAI & GenAI Talent Transformation\nCTO & Ecosystem",
            body,
        )
        self.assertNotIn("re-run all notebook cells, and resubmit", body)

    def test_multiple_files_create_ordered_reports_inside_candidate_summary(self):
        repository = InMemoryJobRepository()
        repository.create("job", {"id": "job", "status": "running"})
        service = GradingService(
            repository,
            Settings(default_grade_workers=1, max_grade_workers=1),
        )
        rubrics = [
            {
                "name": name,
                "timeout_seconds": 30,
                "pass_percentage": 70.0,
                "graph_tests": {"enabled": False, "max_points": 0},
            }
            for name in ("Rubric One", "Rubric Two")
        ]
        assignments = [
            {
                "candidate": "candidate@example.com.ipynb",
                "source_name": source,
                "content": b"notebook",
                "rubric_index": index,
                "rubric": rubrics[index],
                "reference": (f"reference-{index}.py", b"answer = 1\n"),
            }
            for index, source in enumerate(("candidate_one.ipynb", "candidate_two.ipynb"))
        ]

        def grade(name, _content, rubric, *_arguments):
            return name, [{
                "Candidate": name,
                "Section": "Hidden test",
                "Question": rubric["name"],
                "Score": 100.0,
                "Max Score": 100.0,
                "Status": "Pass",
                "Details": "Passed",
                "Reference Solution": "",
            }], None

        try:
            with (
                patch("notebook_grader.services.grading_service.load_reference_notebook", return_value=object()),
                patch("notebook_grader.services.grading_service.code_cells", return_value=[]),
                patch("notebook_grader.services.grading_service.prepare_rubric_for_reference", side_effect=lambda rubric, _plots: rubric),
                patch("notebook_grader.services.grading_service.grade_candidate", side_effect=grade),
            ):
                service.execute_target("job", assignments, {}, 1, "Apex")
        finally:
            service.close()

        job = repository.get("job")
        self.assertEqual(len(job["summary"]), 1)
        reports = job["summary"][0]["File Reports"]
        self.assertEqual(
            [report["Submission File"] for report in reports],
            ["candidate_one.ipynb", "candidate_two.ipynb"],
        )
        self.assertEqual(
            [report["Rubric"] for report in reports],
            ["Rubric One", "Rubric Two"],
        )
        self.assertTrue(all(len(report["Test Breakdown"]) == 1 for report in reports))
        self.assertTrue(all(report["Test Breakdown"][0]["Test"].startswith("Rubric") for report in reports))
        self.assertTrue(all(report["Final Verdict"] == "Passed" for report in reports))
        self.assertTrue(all("**Apex**" in report["Email Body"] for report in reports))
        self.assertTrue(all("AI & GenAI Talent Transformation" in report["Email Body"] for report in reports))


if __name__ == "__main__":
    unittest.main()
