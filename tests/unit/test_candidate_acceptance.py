import unittest
from unittest.mock import patch

import nbformat

from notebook_grader.services.candidate_grading import heading_identity_row
from notebook_grader.services.notebook_execution import (
    called_functions_in_notebook,
    grade_with_testbook,
)


def notebook_bytes(title="# Assignment", source="answer = 42"):
    notebook = nbformat.v4.new_notebook(
        cells=[
            nbformat.v4.new_markdown_cell(title),
            nbformat.v4.new_code_cell(source=source),
        ]
    )
    return nbformat.writes(notebook).encode("utf-8"), notebook


class CandidateAcceptanceTests(unittest.TestCase):
    def test_source_audit_detects_required_function_and_method_calls(self):
        _content, notebook = notebook_bytes(
            source=(
                "df = load_diabetes(as_frame=True).frame\n"
                "missing = df.isna().sum().sum()\n"
                "duplicates = df.duplicated().sum()\n"
                "joblib.dump(model, 'model.joblib')"
            )
        )

        self.assertEqual(
            called_functions_in_notebook(notebook),
            ["dump", "duplicated", "isna", "load_diabetes", "sum"],
        )

    def test_unexecuted_notebook_reaches_fresh_kernel_execution(self):
        content, _notebook = notebook_bytes()
        rubric = {
            "timeout_seconds": 10,
            "hidden_tests": [
                {"name": "Answer exists", "points": 100.0, "expression": "answer == 42"}
            ],
        }

        with patch(
            "notebook_grader.services.notebook_execution.testbook",
            side_effect=RuntimeError("kernel reached"),
        ) as mocked_kernel:
            rows, _executed, error = grade_with_testbook(
                content, "candidate.ipynb", rubric=rubric
            )

        mocked_kernel.assert_called_once()
        self.assertIn("kernel reached", error)
        self.assertNotIn("CELL NOT RUN", " ".join(row["Details"] for row in rows))

    def test_heading_difference_is_informational(self):
        _reference_bytes, reference = notebook_bytes("# Expected assignment")
        candidate_bytes, _candidate = notebook_bytes("# Renamed by candidate")

        row = heading_identity_row("candidate.ipynb", reference, candidate_bytes)

        self.assertEqual(row["Status"], "Pass")
        self.assertIn("Grading continued", row["Details"])
