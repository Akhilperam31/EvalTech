import copy
import shutil
import tempfile
from pathlib import Path

from testbook import testbook

from .rubric_loader import load_rubric_from_path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _copy_assignment_data(temp_dir: Path) -> None:
    """Make bundled CSVs available next to the notebook during grading."""
    if not DATA_DIR.is_dir():
        return
    for path in DATA_DIR.iterdir():
        if path.is_file():
            shutil.copy2(path, Path(temp_dir) / path.name)


def grade_with_testbook(notebook_bytes, candidate_name, rubric=None, timeout=None):
    active_rubric = rubric or load_rubric_from_path()
    hidden_tests = active_rubric["hidden_tests"]
    timeout_seconds = timeout if timeout is not None else active_rubric["timeout_seconds"]
    rows = []

    with tempfile.TemporaryDirectory(prefix="notebook-grader-") as temp_dir:
        notebook_path = Path(temp_dir) / "submission.ipynb"
        notebook_path.write_bytes(notebook_bytes)
        _copy_assignment_data(temp_dir)
        try:
            with testbook(
                str(notebook_path),
                execute=True,
                timeout=timeout_seconds,
                kernel_name="python3",
                resources={"metadata": {"path": temp_dir}},
            ) as tb:
                for test in hidden_tests:
                    label = test["name"]
                    points = test["points"]
                    expression = test["expression"]
                    try:
                        passed = bool(tb.value(f"bool({expression})"))
                        detail = "Passed" if passed else "Assertion failed"
                    except Exception as exc:
                        passed = False
                        detail = f"Unavailable or invalid result: {type(exc).__name__}"
                    rows.append(
                        {
                            "Candidate": candidate_name,
                            "Section": "Hidden test",
                            "Question": label,
                            "Score": float(points if passed else 0),
                            "Max Score": float(points),
                            "Status": "Pass" if passed else "Fail",
                            "Details": detail,
                        }
                    )
                executed_notebook = copy.deepcopy(tb.nb)
            return rows, executed_notebook, None
        except Exception as exc:
            for test in hidden_tests:
                rows.append(
                    {
                        "Candidate": candidate_name,
                        "Section": "Hidden test",
                        "Question": test["name"],
                        "Score": 0.0,
                        "Max Score": float(test["points"]),
                        "Status": "Execution Error",
                        "Details": f"{type(exc).__name__}: {str(exc)[:180]}",
                    }
                )
            return rows, None, f"{type(exc).__name__}: {str(exc)[:300]}"
