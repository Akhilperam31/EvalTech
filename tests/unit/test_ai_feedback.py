import json
import unittest
from unittest.mock import patch

from notebook_grader.services.ai_feedback import AIFeedbackService


class AIFeedbackServiceTests(unittest.TestCase):
    def test_structured_feedback_enriches_comments_and_email_without_changing_score(self):
        service = AIFeedbackService("test-key", "gpt-4o")
        report = {
            "Candidate": "akhil@example.com.ipynb",
            "Final Verdict": "Failed",
            "Score": 4,
            "Maximum": 10,
            "Percentage": 40,
            "Failure Reasons": "No missing values: Assertion failed",
            "Rubric": "Customer Churn EDA",
            "Submission File": "submission.ipynb",
            "Reference Solution": (
                "[1/1]\n========== HIDDEN TEST FAIL ==========\n"
                "Cell: No missing values\n--- Reference solution (correct) ---\n"
                "df = df.dropna()\n=========================================="
            ),
        }
        generated = {
            "comments": "Missing-value validation failed; review the cleaning step.",
            "email_subject": "Evaluation feedback",
            "use_cases": [{
                "use_case_name": "Customer Churn EDA",
                "graph_analysis": "The graph checks passed.",
                "errors_and_failed_tests": "No missing values failed.",
                "improvements": "Clean missing values before analysis.",
                "actual_code": "df.isna()",
                "reference_solution": "df = df.dropna()",
            }],
        }
        response = {
            "output": [{
                "type": "message",
                "content": [{"type": "output_text", "text": json.dumps(generated)}],
            }]
        }
        notebook = (
            b'{"cells":[{"cell_type":"code","execution_count":null,'
            b'"id":"clean","metadata":{},"outputs":[],"source":["df.isna()"]}],'
            b'"metadata":{},"nbformat":4,"nbformat_minor":5}'
        )

        with patch.object(service, "_post_json", return_value=response) as post:
            service.enrich(
                [report],
                [{
                    "Candidate": "akhil@example.com.ipynb",
                    "Source File": "submission.ipynb",
                    "Section": "Hidden test",
                    "Question": "No missing values",
                    "Status": "Fail",
                    "Score": 0,
                    "Max Score": 4,
                    "Details": "Assertion failed",
                    "Reference Solution": "df = df.dropna()",
                }],
                [{
                    "candidate": "akhil@example.com.ipynb",
                    "filename": "submission.ipynb",
                    "content": notebook,
                }],
                "Apex",
            )

        payload = post.call_args.args[0]
        self.assertEqual(payload["model"], "gpt-4o")
        self.assertFalse(payload["store"])
        self.assertEqual(payload["text"]["format"]["type"], "json_schema")
        use_case_properties = payload["text"]["format"]["schema"]["properties"][
            "use_cases"
        ]["items"]["properties"]
        self.assertNotIn("reference_solution", use_case_properties)
        self.assertIn("df.isna()", payload["input"][1]["content"])
        self.assertEqual(report["Score"], 4)
        self.assertEqual(report["Final Verdict"], "Failed")
        self.assertEqual(report["Comments"], generated["comments"])
        self.assertEqual(report["Email Subject"], "Evaluation feedback")
        self.assertIn("Customer Churn EDA has 1 test cases failed.", report["Email Body"])
        self.assertIn("Customer Churn EDA\n", report["Email Body"])
        self.assertIn("Correct reference solution", report["Email Body"])
        self.assertIn(
            "[1/1]\n========== HIDDEN TEST FAIL ==========\n"
            "Cell: No missing values\n--- Reference solution (correct) ---\n"
            "df = df.dropna()\n==========================================",
            report["Email Body"],
        )
        self.assertIn("**Note:** There is no need to resubmit the notebook", report["Email Body"])
        self.assertIn(
            "Regards,\n**Apex**\nAI & GenAI Talent Transformation\nCTO & Ecosystem",
            report["Email Body"],
        )

    def test_missing_key_keeps_deterministic_feedback_unchanged(self):
        service = AIFeedbackService(None)
        report = {"Candidate": "candidate.ipynb", "Email Body": "Existing"}

        service.enrich([report], [], [], "Apex")

        self.assertEqual(report, {"Candidate": "candidate.ipynb", "Email Body": "Existing"})

    def test_api_failure_still_replaces_legacy_email_with_use_case_layout(self):
        service = AIFeedbackService("test-key", "gpt-4o")
        report = {
            "Candidate": "akhil@example.com.ipynb",
            "Final Verdict": "Failed",
            "Percentage": 25,
            "Email Body": "Legacy email body",
            "File Reports": [
                {
                    "Rubric": "Customer Churn EDA",
                    "Submission File": "akhil_customer_churn.ipynb",
                    "Reference Solution": (
                        "[1/1]\n========== HIDDEN TEST FAIL ==========\n"
                        "CUSTOMER CHURN EXACT SOLUTION\n=========================================="
                    ),
                    "Test Breakdown": [{
                        "Test": "Required columns present",
                        "Type": "Hidden test",
                        "Status": "Fail",
                        "Details": "Assertion failed",
                    }],
                },
                {
                    "Rubric": "Diabetes Linear Regression",
                    "Submission File": "akhil_diabetes.ipynb",
                    "Reference Solution": (
                        "[1/1]\n========== HIDDEN TEST FAIL ==========\n"
                        "DIABETES EXACT SOLUTION\n=========================================="
                    ),
                    "Test Breakdown": [{
                        "Test": "Prediction shape",
                        "Type": "Hidden test",
                        "Status": "Fail",
                        "Details": "Expected 89 predictions",
                    }],
                },
            ],
        }
        details = [
            {
                "Candidate": "akhil@example.com.ipynb",
                "Source File": "akhil_customer_churn.ipynb",
                "Reference Solution": "required = {'customer_id', 'churn'}",
            },
            {
                "Candidate": "akhil@example.com.ipynb",
                "Source File": "akhil_diabetes.ipynb",
                "Reference Solution": "predictions = model.predict(X_test)",
            },
        ]

        with patch.object(service, "_post_json", side_effect=RuntimeError("offline")):
            service.enrich([report], details, [], "Apex")

        self.assertNotIn("Legacy email body", report["Email Body"])
        self.assertIn("Customer Churn EDA has 1 test cases failed.", report["Email Body"])
        self.assertIn("Diabetes Linear Regression has 1 test cases failed.", report["Email Body"])
        self.assertIn("Required columns present: Assertion failed", report["Email Body"])
        self.assertIn("Prediction shape: Expected 89 predictions", report["Email Body"])
        self.assertIn("CUSTOMER CHURN EXACT SOLUTION", report["Email Body"])
        self.assertIn("DIABETES EXACT SOLUTION", report["Email Body"])
        self.assertIn("Regards,\n**Apex**", report["Email Body"])
        self.assertIn("2 failed test case(s) across 2 use case(s)", report["Comments"])


if __name__ == "__main__":
    unittest.main()
