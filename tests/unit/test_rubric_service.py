import unittest

from notebook_grader.services.rubric_service import (
    DEFAULT_RUBRIC_PATH,
    RubricError,
    load_rubric_from_bytes,
    load_rubric_from_path,
)


def rubric_with(overrides: str) -> bytes:
    return f"""\
name: Validation rubric
pass_percentage: 70
timeout_seconds: 30
graph_tests:
  enabled: false
  max_points: 0
{overrides}
hidden_tests:
  - name: Answer exists
    points: 100
    expression: answer == 42
""".encode()


class RubricValidationTests(unittest.TestCase):
    def test_default_rubric_is_a_valid_downloadable_starter(self):
        rubric = load_rubric_from_path(DEFAULT_RUBRIC_PATH)
        expressions = " ".join(test["expression"] for test in rubric["hidden_tests"])

        self.assertEqual(rubric["hidden_points"], 80.0)
        self.assertEqual(rubric["total_points"], 100.0)
        self.assertEqual(rubric["name"], "Diabetes Linear Regression")
        self.assertIn("isna", expressions)
        self.assertIn("mean_squared_error", expressions)

    def test_preserves_rubric_asset_associations(self):
        rubric = load_rubric_from_bytes(
            rubric_with("hands_on_file: solution.ipynb\ndataset: input.csv\n")
        )

        self.assertEqual(rubric["hands_on_file"], "solution.ipynb")
        self.assertEqual(rubric["dataset"], "input.csv")

    def test_preserves_multiple_rubrics_and_active_selection(self):
        content = rubric_with("").decode().replace(
            "hidden_tests:",
            "active_rubric_id: rubric-two\nrubric_library:\n"
            "  - id: rubric-one\n"
            "    name: First rubric\n"
            "    hands_on_file: solution.py\n"
            "    hidden_tests:\n"
            "      - name: First rule\n"
            "        points: 100\n"
            "        expression: answer == 1\n"
            "  - id: rubric-two\n"
            "    name: Second rubric\n"
            "    hands_on_file: solution.py\n"
            "    hidden_tests:\n"
            "      - name: Second rule\n"
            "        points: 100\n"
            "        expression: answer == 2\n"
            "hidden_tests:",
        )

        rubric = load_rubric_from_bytes(content.encode())

        self.assertEqual(rubric["active_rubric_id"], "rubric-two")
        self.assertEqual(
            [item["id"] for item in rubric["rubric_library"]],
            ["rubric-one", "rubric-two"],
        )

    def test_rejects_non_finite_numbers(self):
        for value in (".nan", ".inf", "-.inf"):
            with self.subTest(value=value):
                content = rubric_with("").replace(
                    b"pass_percentage: 70", f"pass_percentage: {value}".encode()
                )
                with self.assertRaisesRegex(RubricError, "finite"):
                    load_rubric_from_bytes(content)

    def test_rejects_quoted_boolean_and_boolean_number(self):
        quoted_boolean = rubric_with("").replace(b"enabled: false", b'enabled: "false"')
        boolean_number = rubric_with("").replace(
            b"pass_percentage: 70", b"pass_percentage: true"
        )

        with self.assertRaisesRegex(RubricError, "must be a boolean"):
            load_rubric_from_bytes(quoted_boolean)
        with self.assertRaisesRegex(RubricError, "not a boolean"):
            load_rubric_from_bytes(boolean_number)


if __name__ == "__main__":
    unittest.main()
