import copy
import json
import re
import shutil
import tempfile
from pathlib import Path

import nbformat
from testbook import testbook

from .rubric_loader import load_rubric_from_path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
SUPPORTED_SUBMISSION_SUFFIXES = (".ipynb", ".py")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _clean_error_text(text: str, limit: int = 220) -> str:
    cleaned = _ANSI_RE.sub("", str(text or ""))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:limit]


def is_supported_submission(filename: str) -> bool:
    name = (filename or "").lower()
    return name.endswith(SUPPORTED_SUBMISSION_SUFFIXES)


def python_script_to_notebook_bytes(script_bytes: bytes) -> bytes:
    """Wrap a .py script into a one-cell notebook so testbook can execute it."""
    source = script_bytes.decode("utf-8")
    lines = source.splitlines(keepends=True) or [""]
    notebook = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python", "version": "3"},
        },
        "cells": [
            {
                "cell_type": "code",
                "execution_count": None,
                "id": "py-script",
                "metadata": {},
                "outputs": [],
                "source": lines,
            }
        ],
    }
    return json.dumps(notebook).encode("utf-8")


def normalize_submission_bytes(content: bytes, filename: str) -> bytes:
    """Return notebook bytes for either an .ipynb upload or a .py script."""
    if (filename or "").lower().endswith(".py"):
        return python_script_to_notebook_bytes(content)
    return content


def cell_source_text(cell) -> str:
    source = cell.get("source", "") if cell else ""
    if isinstance(source, list):
        return "".join(source)
    return str(source or "")


def reference_solution_for_code_cell(reference_nb, code_cell_index: int, candidate_cell) -> str:
    """Match reference code by cell id, else by code-cell order."""
    if reference_nb is None:
        return ""
    ref_code_cells = [cell for cell in reference_nb.cells if cell.cell_type == "code"]
    candidate_id = (candidate_cell or {}).get("id")
    if candidate_id:
        for cell in ref_code_cells:
            if cell.get("id") == candidate_id:
                return cell_source_text(cell).strip()
    if 0 <= code_cell_index < len(ref_code_cells):
        return cell_source_text(ref_code_cells[code_cell_index]).strip()
    return ""


def _copy_assignment_data(temp_dir: Path) -> None:
    """Make bundled CSVs available next to the notebook during grading."""
    if not DATA_DIR.is_dir():
        return
    for path in DATA_DIR.iterdir():
        if path.is_file():
            shutil.copy2(path, Path(temp_dir) / path.name)


def _execute_notebook_bytes(notebook_bytes: bytes, timeout_seconds: int):
    """Execute notebook bytes with testbook; return (tb notebook, error_or_None)."""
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
                return copy.deepcopy(tb.nb), None
        except Exception as exc:
            return None, f"{type(exc).__name__}: {str(exc)[:300]}"


def load_reference_notebook(reference_bytes, reference_name, timeout_seconds=120):
    """
    Load the reference as an nbformat notebook.
    .ipynb files are used as uploaded (expected already executed for graph images).
    .py files are wrapped and executed so plot outputs can be captured when possible.
    """
    if (reference_name or "").lower().endswith(".py"):
        notebook_bytes = normalize_submission_bytes(reference_bytes, reference_name)
        executed, error = _execute_notebook_bytes(notebook_bytes, timeout_seconds)
        if executed is None:
            raise RuntimeError(error or "Failed to execute reference .py file")
        return executed
    return nbformat.reads(reference_bytes.decode("utf-8"), as_version=4)


def _detail_row(candidate_name, section, question, score, max_score, status, details, reference_solution=""):
    return {
        "Candidate": candidate_name,
        "Section": section,
        "Question": question,
        "Score": float(score),
        "Max Score": float(max_score),
        "Status": status,
        "Details": details,
        "Reference Solution": reference_solution or "",
    }


def _fail_remaining_hidden_tests(rows, hidden_tests, candidate_name, reason, reference_solution=""):
    for test in hidden_tests:
        rows.append(
            _detail_row(
                candidate_name,
                "Hidden test",
                test["name"],
                0.0,
                test["points"],
                "Execution Error",
                reason,
                reference_solution=reference_solution,
            )
        )


def grade_with_testbook(notebook_bytes, candidate_name, rubric=None, timeout=None, reference_nb=None):
    """
    Execute candidate cells one-by-one. On the first failing cell, stop execution,
    mark remaining hidden tests failed, and attach the matching reference cell source.
    Only after all cells succeed are YAML hidden-test expressions evaluated.
    """
    active_rubric = rubric or load_rubric_from_path()
    hidden_tests = active_rubric["hidden_tests"]
    timeout_seconds = timeout if timeout is not None else active_rubric["timeout_seconds"]
    rows = []
    notebook_bytes = normalize_submission_bytes(notebook_bytes, candidate_name)

    with tempfile.TemporaryDirectory(prefix="notebook-grader-") as temp_dir:
        notebook_path = Path(temp_dir) / "submission.ipynb"
        notebook_path.write_bytes(notebook_bytes)
        _copy_assignment_data(temp_dir)
        try:
            with testbook(
                str(notebook_path),
                execute=False,
                timeout=timeout_seconds,
                kernel_name="python3",
                resources={"metadata": {"path": temp_dir}},
            ) as tb:
                code_cell_index = -1
                for cell_index, cell in enumerate(tb.cells):
                    if cell.cell_type != "code":
                        continue
                    code_cell_index += 1
                    cell_id = cell.get("id") or f"code-{code_cell_index + 1}"
                    try:
                        tb.execute_cell(cell_index)
                    except Exception as exc:
                        error_text = _clean_error_text(f"{type(exc).__name__}: {exc}")
                        ref_solution = reference_solution_for_code_cell(
                            reference_nb, code_cell_index, cell
                        )
                        reason = (
                            f"Stopped at code cell {code_cell_index + 1} "
                            f"(id={cell_id}): {error_text}. "
                            "Later cells and hidden tests were not checked."
                        )
                        rows.append(
                            _detail_row(
                                candidate_name,
                                "Cell execution",
                                f"Code cell {code_cell_index + 1}",
                                0.0,
                                0.0,
                                "Execution Error",
                                reason,
                                reference_solution=ref_solution,
                            )
                        )
                        _fail_remaining_hidden_tests(
                            rows,
                            hidden_tests,
                            candidate_name,
                            reason,
                            reference_solution=ref_solution,
                        )
                        return rows, None, reason

                # All cells executed — run hidden tests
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
                        _detail_row(
                            candidate_name,
                            "Hidden test",
                            label,
                            points if passed else 0.0,
                            points,
                            "Pass" if passed else "Fail",
                            detail,
                        )
                    )
                executed_notebook = copy.deepcopy(tb.nb)
            return rows, executed_notebook, None
        except Exception as exc:
            reason = f"{type(exc).__name__}: {str(exc)[:300]}"
            _fail_remaining_hidden_tests(rows, hidden_tests, candidate_name, reason)
            return rows, None, reason
