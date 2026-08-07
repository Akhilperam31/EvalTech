import copy
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

import nbformat
from testbook import testbook

from .rubric_loader import load_rubric_from_path

os.environ.setdefault("MPLBACKEND", "Agg")

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
SUPPORTED_SUBMISSION_SUFFIXES = (".ipynb", ".py")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_PY_EXC_RE = re.compile(
    r"(NameError|ValueError|TypeError|KeyError|AttributeError|IndexError|"
    r"AssertionError|ZeroDivisionError|FileNotFoundError|ImportError|"
    r"ModuleNotFoundError|RuntimeError)\s*:\s*(.+?)(?:\s+File\s|\s+Cell\s|$)"
)


def _clean_error_text(text: str, limit: int = 220) -> str:
    cleaned = _ANSI_RE.sub("", str(text or ""))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    # Prefer the underlying Python exception inside testbook/IPython wrappers.
    matches = list(_PY_EXC_RE.finditer(cleaned))
    if matches:
        match = matches[-1]
        return f"{match.group(1)}: {match.group(2).strip()}"[:limit]

    undefined = re.search(r"name '([^']+)' is not defined", cleaned)
    if undefined:
        return f"NameError: name '{undefined.group(1)}' is not defined"[:limit]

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


_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


def extract_markdown_headings(notebook) -> list[str]:
    """Return markdown heading texts (# … ######) in notebook order."""
    headings = []
    if notebook is None:
        return headings
    for cell in getattr(notebook, "cells", []) or []:
        if getattr(cell, "cell_type", None) != "markdown" and cell.get("cell_type") != "markdown":
            continue
        for line in cell_source_text(cell).splitlines():
            match = _HEADING_RE.match(line.strip())
            if match:
                headings.append(match.group(2).strip())
    return headings


def nearest_section_heading(notebook, cell_index: int) -> str:
    """Nearest markdown heading above ``cell_index`` (for Error Cells / details)."""
    if notebook is None or cell_index < 0:
        return ""
    cells = getattr(notebook, "cells", []) or []
    for index in range(min(cell_index, len(cells) - 1), -1, -1):
        cell = cells[index]
        if getattr(cell, "cell_type", None) != "markdown" and cell.get("cell_type") != "markdown":
            continue
        found = None
        for line in cell_source_text(cell).splitlines():
            match = _HEADING_RE.match(line.strip())
            if match:
                found = match.group(2).strip()
        if found:
            return found
    return ""


def markdown_heading_match(reference_nb, candidate_nb) -> dict:
    """
    Compare markdown headings so a wrong / unrelated notebook is easy to spot.
    Returns match metadata; ``matched`` is False when titles differ or overlap is low.
    """
    ref_headings = extract_markdown_headings(reference_nb)
    cand_headings = extract_markdown_headings(candidate_nb)
    ref_set = {h.casefold() for h in ref_headings}
    cand_set = {h.casefold() for h in cand_headings}
    if not ref_set:
        return {
            "matched": True,
            "overlap": 1.0,
            "ref_title": "",
            "cand_title": cand_headings[0] if cand_headings else "",
            "ref_headings": ref_headings,
            "cand_headings": cand_headings,
            "details": "Reference has no markdown headings to compare.",
        }

    overlap = len(ref_set & cand_set) / len(ref_set) if ref_set else 0.0
    ref_title = ref_headings[0] if ref_headings else ""
    cand_title = cand_headings[0] if cand_headings else ""
    title_ok = bool(ref_title) and ref_title.casefold() == cand_title.casefold()
    matched = title_ok and overlap >= 0.5
    if not cand_headings:
        details = (
            f"HEADING MISTAKE: expected title “{ref_title}” "
            "but candidate has no markdown headings (wrong or empty notebook)."
        )
    elif not title_ok:
        details = (
            f"HEADING MISTAKE: reference title “{ref_title}” "
            f"vs candidate title “{cand_title}” "
            f"(heading overlap {overlap:.0%}) — wrong file."
        )
    elif not matched:
        details = (
            f"HEADING MISTAKE: headings poorly match reference “{ref_title}” "
            f"(overlap {overlap:.0%}; need ≥50%) — wrong or incomplete notebook."
        )
    else:
        details = f"Markdown headings match reference “{ref_title}” (overlap {overlap:.0%})."
    return {
        "matched": matched,
        "overlap": overlap,
        "ref_title": ref_title,
        "cand_title": cand_title,
        "ref_headings": ref_headings,
        "cand_headings": cand_headings,
        "details": details,
    }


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


def _snippet(code: str, max_lines: int = 35) -> str:
    """Trim long cell sources for readable Excel cells."""
    text = (code or "").strip()
    if not text:
        return ""
    lines = text.splitlines()
    if len(lines) <= max_lines:
        return text
    kept = "\n".join(lines[:max_lines])
    return f"{kept}\n… ({len(lines) - max_lines} more lines)"


def _format_reference_block(
    section: str,
    code: str,
    *,
    kind: str = "REFERENCE",
    error: str = "",
    question: str = "",
    candidate_code: str = "",
    note: str = "",
) -> str:
    """
    Beautified block for the Excel/CSV Reference Solution column.

    One block per error / unchecked cell so graders can see which snippet
    belongs to which failure (NameError, ValueError, heading mistake, …).
    """
    ref_code = _snippet(code)
    if not ref_code and not candidate_code:
        return ""

    title = kind.strip().upper() or "REFERENCE"
    if error:
        # Prefer short exception name in the banner
        exc_name = error.split(":", 1)[0].strip()
        if exc_name and exc_name not in title:
            title = f"{title}: {exc_name}"

    header_bits = [f"========== {title} =========="]
    if question:
        header_bits.append(f"Cell: {question}")
    elif section:
        header_bits.append(f"Section: {section}")
    if error and ":" in error:
        header_bits.append(f"Error: {error}")
    if note:
        header_bits.append(f"Note: {note}")

    parts = ["\n".join(header_bits), ""]

    cand = _snippet(candidate_code, max_lines=20)
    if cand:
        parts.append("--- Your code (snippet) ---")
        parts.append(cand)
        parts.append("")

    if ref_code:
        parts.append("--- Reference solution (correct) ---")
        parts.append(ref_code)

    parts.append("=" * 42)
    return "\n".join(parts)


def _error_from_stored_outputs(cell) -> str:
    """Return a cleaned error string if the cell already has an error output."""
    for output in cell.get("outputs") or []:
        if output.get("output_type") != "error":
            continue
        ename = output.get("ename") or "Error"
        evalue = output.get("evalue") or ""
        traceback = output.get("traceback") or []
        raw = f"{ename}: {evalue}"
        if traceback and not evalue:
            joined = " ".join(
                part if isinstance(part, str) else "".join(part) for part in traceback
            )
            raw = f"{ename}: {joined}"
        return _clean_error_text(raw)
    return ""


def inspect_candidate_cell_outputs(notebook, reference_nb=None):
    """
    Pre-check the uploaded notebook before re-execution / hidden tests.

    - Real error outputs (NameError, ValueError, …) → not trustworthy
    - Code cells never run (execution_count is None) → incomplete submission

    When the first bad cell is found, reference solutions for that cell and all
    remaining code cells are attached (for the Excel/CSV Reference Solution column).
    Hidden tests must not run if skip_reason is set.

    Returns (detail_rows, skip_reason_or_None).
    """
    rows = []
    problems = []
    if notebook is None:
        return rows, None

    code_entries = []
    code_cell_index = -1
    for cell_index, cell in enumerate(getattr(notebook, "cells", []) or []):
        if getattr(cell, "cell_type", None) != "code" and cell.get("cell_type") != "code":
            continue
        code_cell_index += 1
        code_entries.append((code_cell_index, cell_index, cell))

    first_block_at = None
    recorded_indexes = set()

    for code_cell_index, cell_index, cell in code_entries:
        cell_id = cell.get("id") or f"code-{code_cell_index + 1}"
        section = nearest_section_heading(notebook, cell_index)
        section_label = f" [{section}]" if section else ""
        question = (
            f"Code cell {code_cell_index + 1}: {section}"
            if section
            else f"Code cell {code_cell_index + 1}"
        )
        ref_code = reference_solution_for_code_cell(reference_nb, code_cell_index, cell)
        cand_code = cell_source_text(cell)

        stored_error = _error_from_stored_outputs(cell)
        if stored_error:
            reason = (
                f"CELL ERROR ({stored_error.split(':', 1)[0]}): "
                f"code cell {code_cell_index + 1}{section_label} "
                f"(id={cell_id}) — {stored_error}"
            )
            ref_solution = _format_reference_block(
                section,
                ref_code,
                kind="CELL ERROR",
                error=stored_error,
                question=question,
                candidate_code=cand_code,
            )
            rows.append(
                _detail_row(
                    "",
                    "Cell output check",
                    question,
                    0.0,
                    0.0,
                    "Execution Error",
                    reason,
                    reference_solution=ref_solution,
                )
            )
            problems.append(reason)
            recorded_indexes.add(code_cell_index)
            if first_block_at is None:
                first_block_at = code_cell_index
            continue

        if cell.get("execution_count") is None:
            reason = (
                f"CELL NOT RUN: code cell {code_cell_index + 1}{section_label} "
                f"(id={cell_id}) — execution_count is empty. Run all cells before submitting."
            )
            ref_solution = _format_reference_block(
                section,
                ref_code,
                kind="CELL NOT RUN",
                question=question,
                candidate_code=cand_code,
                note="This cell was never executed.",
            )
            rows.append(
                _detail_row(
                    "",
                    "Cell output check",
                    question,
                    0.0,
                    0.0,
                    "Execution Error",
                    reason,
                    reference_solution=ref_solution,
                )
            )
            problems.append(reason)
            recorded_indexes.add(code_cell_index)
            if first_block_at is None:
                first_block_at = code_cell_index

    # After the first bad cell: store reference answers for the rest (Excel/CSV)
    if first_block_at is not None:
        for code_cell_index, cell_index, cell in code_entries:
            if code_cell_index <= first_block_at or code_cell_index in recorded_indexes:
                continue
            section = nearest_section_heading(notebook, cell_index)
            question = (
                f"Code cell {code_cell_index + 1}: {section}"
                if section
                else f"Code cell {code_cell_index + 1}"
            )
            ref_solution = _format_reference_block(
                section,
                reference_solution_for_code_cell(reference_nb, code_cell_index, cell),
                kind="NOT CHECKED",
                question=question,
                candidate_code=cell_source_text(cell),
                note="Earlier cell had an error or was not run — hidden tests skipped.",
            )
            if not ref_solution:
                continue
            rows.append(
                _detail_row(
                    "",
                    "Reference (unchecked)",
                    question,
                    0.0,
                    0.0,
                    "Skipped",
                    (
                        "Not checked — an earlier cell had a real error or was not run. "
                        "Reference solution stored for Excel/CSV."
                    ),
                    reference_solution=ref_solution,
                )
            )

    if not problems:
        return rows, None

    skip_reason = (
        f"Skipped hidden tests: candidate notebook is not clean "
        f"({len(problems)} issue(s) in cell outputs / execution). "
        + " | ".join(problems[:3])
        + (" …" if len(problems) > 3 else "")
    )
    return rows, skip_reason


def _inject_ephemeral(tb, code: str):
    """Run code in the kernel via testbook.inject, then remove the added cell(s)."""
    before = len(tb.cells)
    try:
        tb.inject(code)
    finally:
        # inject() appends cells to the notebook; strip them so our cell loop is stable
        cells = tb.nb.get("cells") if hasattr(tb, "nb") else None
        if cells is not None:
            while len(cells) > before:
                cells.pop()
        else:
            while len(tb.cells) > before:
                tb.cells.pop()


def _attach_matplotlib_pngs_to_cell(tb, cell_index: int) -> int:
    """
    After a code cell runs, save open matplotlib figures as image/png outputs.

    testbook + Agg does not always record plt.show() into cell outputs; without this,
    graph grading scores 0 even for correct notebooks.
    """
    try:
        _inject_ephemeral(tb, "__grader_pngs = __grader_capture_figs()")
        pngs = tb.value("__grader_pngs")
    except Exception:
        return 0

    if not isinstance(pngs, list) or not pngs:
        return 0

    cell = tb.cells[cell_index]
    outputs = list(cell.get("outputs") or [])
    for b64 in pngs:
        if not isinstance(b64, str) or not b64:
            continue
        outputs.append(
            {
                "output_type": "display_data",
                "data": {"image/png": b64},
                "metadata": {},
            }
        )
    cell["outputs"] = outputs
    return len(pngs)


def grade_with_testbook(notebook_bytes, candidate_name, rubric=None, timeout=None, reference_nb=None):
    """
    Grade a candidate notebook.

    1. Pre-check stored cell outputs (errors / not-run cells). If anything is wrong,
       skip re-execution and skip hidden tests — error outputs cannot be correct.
    2. Otherwise re-execute cells; runtime failures also skip hidden tests.
    3. Only when every code cell succeeds are YAML hidden-test expressions evaluated.
    """
    active_rubric = rubric or load_rubric_from_path()
    hidden_tests = active_rubric["hidden_tests"]
    timeout_seconds = timeout if timeout is not None else active_rubric["timeout_seconds"]
    rows = []
    is_python_script = (candidate_name or "").lower().endswith(".py")
    notebook_bytes = normalize_submission_bytes(notebook_bytes, candidate_name)

    # --- Preflight on .ipynb cell outputs (skip for .py — never pre-executed) ---
    if not is_python_script:
        try:
            uploaded_nb = nbformat.reads(notebook_bytes.decode("utf-8"), as_version=4)
        except Exception as exc:
            reason = f"Could not read candidate notebook: {type(exc).__name__}: {exc}"
            _fail_remaining_hidden_tests(rows, hidden_tests, candidate_name, reason)
            return rows, None, reason

        preflight_rows, preflight_reason = inspect_candidate_cell_outputs(
            uploaded_nb, reference_nb=reference_nb
        )
        if preflight_reason:
            for row in preflight_rows:
                row["Candidate"] = candidate_name
            rows.extend(preflight_rows)
            _fail_remaining_hidden_tests(
                rows, hidden_tests, candidate_name, preflight_reason, reference_solution=""
            )
            return rows, None, preflight_reason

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
                # Install figure-capture helper once (Agg/testbook often skips plot outputs)
                try:
                    _inject_ephemeral(
                        tb,
                        """
def __grader_capture_figs():
    import base64
    import io
    from matplotlib import pyplot as plt

    encoded = []
    for num in list(plt.get_fignums()):
        fig = plt.figure(num)
        buf = io.BytesIO()
        try:
            fig.savefig(buf, format="png", bbox_inches="tight")
            encoded.append(base64.b64encode(buf.getvalue()).decode("ascii"))
        except Exception:
            pass
        finally:
            buf.close()
    plt.close("all")
    return encoded
""",
                    )
                except Exception:
                    pass

                code_cell_index = -1
                cell_errors = []
                error_indexes = set()
                code_meta = []  # (code_cell_index, cell_index, cell, section)
                # Snapshot length — never iterate cells appended by inject leftovers
                total_cells = len(tb.cells)
                for cell_index in range(total_cells):
                    cell = tb.cells[cell_index]
                    if cell.cell_type != "code":
                        continue
                    code_cell_index += 1
                    cell_id = cell.get("id") or f"code-{code_cell_index + 1}"
                    section = nearest_section_heading(tb.nb, cell_index)
                    code_meta.append((code_cell_index, cell_index, cell, section))
                    try:
                        tb.execute_cell(cell_index)
                        _attach_matplotlib_pngs_to_cell(tb, cell_index)
                    except Exception as exc:
                        error_text = _clean_error_text(f"{type(exc).__name__}: {exc}")
                        section_label = f" [{section}]" if section else ""
                        question = (
                            f"Code cell {code_cell_index + 1}: {section}"
                            if section
                            else f"Code cell {code_cell_index + 1}"
                        )
                        ref_solution = _format_reference_block(
                            section,
                            reference_solution_for_code_cell(
                                reference_nb, code_cell_index, cell
                            ),
                            kind="CELL ERROR",
                            error=error_text,
                            question=question,
                            candidate_code=cell_source_text(cell),
                        )
                        reason = (
                            f"CELL ERROR ({error_text.split(':', 1)[0]}): "
                            f"code cell {code_cell_index + 1}{section_label} "
                            f"(id={cell_id}) — {error_text}"
                        )
                        rows.append(
                            _detail_row(
                                candidate_name,
                                "Cell execution",
                                question,
                                0.0,
                                0.0,
                                "Execution Error",
                                reason,
                                reference_solution=ref_solution,
                            )
                        )
                        cell_errors.append(reason)
                        error_indexes.add(code_cell_index)

                if cell_errors:
                    first_error_at = min(error_indexes)
                    for code_i, _cell_i, cell, section in code_meta:
                        if code_i <= first_error_at or code_i in error_indexes:
                            continue
                        question = (
                            f"Code cell {code_i + 1}: {section}"
                            if section
                            else f"Code cell {code_i + 1}"
                        )
                        ref_solution = _format_reference_block(
                            section,
                            reference_solution_for_code_cell(reference_nb, code_i, cell),
                            kind="NOT CHECKED",
                            question=question,
                            candidate_code=cell_source_text(cell),
                            note="Earlier cell failed at runtime — hidden tests skipped.",
                        )
                        if not ref_solution:
                            continue
                        rows.append(
                            _detail_row(
                                candidate_name,
                                "Reference (unchecked)",
                                question,
                                0.0,
                                0.0,
                                "Skipped",
                                (
                                    "Not checked — an earlier cell failed at runtime. "
                                    "Reference solution stored for Excel/CSV."
                                ),
                                reference_solution=ref_solution,
                            )
                        )
                    summary_reason = (
                        f"{len(cell_errors)} code cell(s) failed during re-execution. "
                        "Hidden tests were not checked. "
                        + " | ".join(cell_errors[:3])
                        + (" …" if len(cell_errors) > 3 else "")
                    )
                    _fail_remaining_hidden_tests(
                        rows,
                        hidden_tests,
                        candidate_name,
                        summary_reason,
                        reference_solution="",
                    )
                    return rows, None, summary_reason

                # All cells executed cleanly — run hidden tests
                for test in hidden_tests:
                    label = test["name"]
                    points = test["points"]
                    expression = test["expression"]
                    raw_ref = reference_solution_for_hidden_test(reference_nb, test)
                    try:
                        passed = bool(tb.value(f"bool({expression})"))
                        detail = "Passed" if passed else "Assertion failed"
                    except Exception as exc:
                        passed = False
                        detail = f"Unavailable or invalid result: {type(exc).__name__}"
                    ref_for_test = ""
                    if not passed and raw_ref:
                        ref_for_test = _format_reference_block(
                            "",
                            raw_ref,
                            kind="HIDDEN TEST FAIL",
                            question=label,
                            note=detail,
                        )
                    rows.append(
                        _detail_row(
                            candidate_name,
                            "Hidden test",
                            label,
                            points if passed else 0.0,
                            points,
                            "Pass" if passed else "Fail",
                            detail,
                            reference_solution=ref_for_test,
                        )
                    )
                executed_notebook = copy.deepcopy(tb.nb)
            return rows, executed_notebook, None
        except Exception as exc:
            reason = f"{type(exc).__name__}: {str(exc)[:300]}"
            _fail_remaining_hidden_tests(rows, hidden_tests, candidate_name, reason)
            return rows, None, reason


# Map hidden-test names → reference code cell id(s) for Reference Solution in CSV.
# Values may be a single id string or a list of ids (joined in order).
_HIDDEN_TEST_CELL_IDS = {
    # Diabetes linear regression
    "Dataset shape": "load-data",
    "Target column": "split",
    "No missing values": "quality",
    "Feature and target sizes": "split",
    "Requested 80/20 split": "split",
    "Reproducible split": "split",
    "Linear regression model": "train",
    "Prediction shape": "evaluate",
    "Correct MAE": "evaluate",
    "Correct MSE": "evaluate",
    "Correct RMSE": "evaluate",
    "Correct R-squared": "evaluate",
    "Coefficient interpretation data": "coefficients",
    # Customer churn EDA
    "Dataset loaded with expected shape": "load-data",
    "Required columns present": "load-data",
    "Missing-value table built": "missing-table",
    "NA column lists identified": [
        "inspect-numeric-missing",
        "inspect-categorical-missing",
    ],
    "Missing values filled": "fill-missing",
    "Duplicates removed to 500 rows": "remove-duplicates",
    "Churn flag for correlation": "convert-types",
    "Before-outlier frame preserved": "outliers",
    "IQR outlier mask for monthly_charges": "outliers",
    "Rows kept after outlier capping": "outliers",
    "Age binning after outliers": "binning",
    "Multivariate correlation matrix": "multivariate",
    "Top correlations with churn ranked": "multivariate",
}


def _code_cells_by_id(reference_nb):
    return {
        cell.get("id"): cell
        for cell in reference_nb.cells
        if cell.cell_type == "code" and cell.get("id")
    }


def _source_for_cell_ids(reference_nb, cell_ids) -> str:
    by_id = _code_cells_by_id(reference_nb)
    chunks = []
    for cell_id in cell_ids:
        cell = by_id.get(cell_id)
        if cell is None:
            continue
        text = cell_source_text(cell).strip()
        if text:
            chunks.append(text)
    return "\n\n".join(chunks)


def reference_solution_for_hidden_test(reference_nb, test) -> str:
    """Best-effort reference cell source for a failing YAML hidden test."""
    if reference_nb is None:
        return ""
    name = (test or {}).get("name") or ""
    mapped = _HIDDEN_TEST_CELL_IDS.get(name)
    if mapped:
        cell_ids = mapped if isinstance(mapped, (list, tuple)) else [mapped]
        source = _source_for_cell_ids(reference_nb, cell_ids)
        if source:
            return source

    # Fallback: find first code cell that mentions a key variable from the expression
    expression = (test or {}).get("expression") or ""
    tokens = re.findall(r"\b([A-Za-z_][A-Za-z0-9_]{2,})\b", expression)
    skip = {
        "True",
        "False",
        "None",
        "and",
        "or",
        "not",
        "in",
        "is",
        "set",
        "list",
        "tuple",
        "int",
        "float",
        "str",
        "bool",
        "len",
        "map",
        "hasattr",
        "pd",
        "Series",
        "issubset",
        "columns",
        "shape",
        "unique",
        "sum",
        "max",
        "iloc",
        "cat",
        "categories",
        "notna",
    }
    keywords = [t for t in tokens if t not in skip]
    for cell in reference_nb.cells:
        if cell.cell_type != "code":
            continue
        text = cell_source_text(cell)
        if any(k in text for k in keywords[:6]):
            return text.strip()
    return ""
