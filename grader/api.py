import base64
import io
import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import nbformat
import numpy as np
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from PIL import Image, ImageOps

from .rubric_loader import (
    DEFAULT_RUBRIC_PATH,
    SAMPLE_TEMPLATE_PATH,
    RubricError,
    load_rubric_from_bytes,
    load_rubric_from_path,
    prepare_rubric_for_reference,
    rubric_public_summary,
)
from .testbook_grader import (
    _fail_remaining_hidden_tests,
    _format_reference_block,
    cell_source_text,
    grade_with_testbook,
    is_supported_submission,
    load_reference_notebook,
    markdown_heading_match,
    nearest_section_heading,
    normalize_submission_bytes,
    reference_solution_for_code_cell,
)

# Headless plotting + limit BLAS threads so parallel kernels don't oversubscribe CPUs.
os.environ.setdefault("MPLBACKEND", "Agg")
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("NUMEXPR_NUM_THREADS", "1")

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
DEFAULT_GRADE_WORKERS = 2
MAX_GRADE_WORKERS = 8


def _grade_workers(total: int) -> int:
    """How many candidates to grade at once (strict mode still re-runs each notebook)."""
    raw = os.getenv("GRADE_WORKERS", str(DEFAULT_GRADE_WORKERS))
    try:
        requested = int(raw)
    except ValueError:
        requested = DEFAULT_GRADE_WORKERS
    requested = max(1, min(requested, MAX_GRADE_WORKERS))
    return max(1, min(requested, total or 1))


def _cors_origins():
    raw = os.getenv(
        "FRONTEND_ORIGINS",
        "http://localhost:8000,http://127.0.0.1:8000,http://localhost:5173",
    )
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


app = FastAPI(title="Notebook Grader API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

jobs = {}
jobs_lock = threading.Lock()


def code_cells(notebook):
    return [cell for cell in notebook.cells if cell.cell_type == "code"]


def output_images(cell):
    images = []
    for output in cell.get("outputs", []) if hasattr(cell, "get") else getattr(cell, "outputs", []) or []:
        output_type = (
            output.get("output_type")
            if isinstance(output, dict)
            else getattr(output, "output_type", None)
        )
        if output_type not in {"execute_result", "display_data"}:
            continue
        data = output.get("data", {}) if isinstance(output, dict) else getattr(output, "data", {}) or {}
        encoded = data.get("image/png") if hasattr(data, "get") else None
        if not encoded:
            continue
        if isinstance(encoded, list):
            encoded = "".join(encoded)
        try:
            images.append(Image.open(io.BytesIO(base64.b64decode(encoded))).convert("RGB"))
        except Exception:
            continue
    return images


def image_similarity(reference, candidate):
    ref_size = np.array(reference.size, dtype=float)
    cand_size = np.array(candidate.size, dtype=float)
    size_score = float(np.minimum(ref_size, cand_size).prod() / np.maximum(ref_size, cand_size).prod())
    ref = np.asarray(ImageOps.autocontrast(ImageOps.grayscale(reference)).resize((64, 64)), dtype=float)
    cand = np.asarray(ImageOps.autocontrast(ImageOps.grayscale(candidate)).resize((64, 64)), dtype=float)
    pixel_score = 1.0 - float(np.mean(np.abs(ref - cand)) / 255.0)
    ref_centered = ref.ravel() - ref.mean()
    cand_centered = cand.ravel() - cand.mean()
    denominator = np.linalg.norm(ref_centered) * np.linalg.norm(cand_centered)
    correlation = float(np.dot(ref_centered, cand_centered) / denominator) if denominator else 0.0
    correlation_score = max(0.0, min(1.0, (correlation + 1.0) / 2.0))
    return 0.15 * size_score + 0.45 * pixel_score + 0.40 * correlation_score


def graph_rows(reference_nb, candidate_nb, candidate_name, graph_config, uploaded_nb=None):
    if not graph_config.get("enabled", True):
        return []

    reference_graphs = []
    candidate_by_id = {cell.get("id"): cell for cell in code_cells(candidate_nb) if cell.get("id")}
    candidate_cells = code_cells(candidate_nb)
    uploaded_by_id = {}
    uploaded_cells = []
    if uploaded_nb is not None:
        uploaded_by_id = {cell.get("id"): cell for cell in code_cells(uploaded_nb) if cell.get("id")}
        uploaded_cells = code_cells(uploaded_nb)

    for index, ref_cell in enumerate(code_cells(reference_nb), start=1):
        ref_images = output_images(ref_cell)
        if ref_images:
            candidate_cell = candidate_by_id.get(ref_cell.get("id"))
            if candidate_cell is None and index - 1 < len(candidate_cells):
                candidate_cell = candidate_cells[index - 1]
            cand_images = output_images(candidate_cell or {})
            # Fallback: use pre-executed plots from the upload if re-exec captured none
            if not cand_images and uploaded_nb is not None:
                up_cell = uploaded_by_id.get(ref_cell.get("id"))
                if up_cell is None and index - 1 < len(uploaded_cells):
                    up_cell = uploaded_cells[index - 1]
                cand_images = output_images(up_cell or {})
            reference_graphs.append((index, ref_cell, ref_images, cand_images))

    if not reference_graphs:
        return []

    max_points = float(graph_config.get("max_points", 20)) / len(reference_graphs)
    pass_threshold = float(graph_config.get("pass_threshold", 0.45))
    rows = []
    for index, ref_cell, ref_images, candidate_images in reference_graphs:
        if not candidate_images:
            similarity = 0.0
        else:
            count_score = min(len(ref_images), len(candidate_images)) / max(len(ref_images), len(candidate_images))
            visual_score = sum(
                max(image_similarity(ref, candidate) for candidate in candidate_images) for ref in ref_images
            ) / len(ref_images)
            similarity = 0.5 * count_score + 0.5 * visual_score

        ref_source = ""
        source = cell_source_text(ref_cell).strip()
        if similarity < pass_threshold and source:
            ref_source = _format_reference_block(
                "",
                source,
                kind="GRAPH FAIL",
                question=f"Graph output Q{index} (cell {ref_cell.get('id', index)})",
                note=(
                    f"Visual match {similarity:.0%}; "
                    f"graphs {len(candidate_images)}/{len(ref_images)}. "
                    "Your cell should produce similar plot output(s)."
                ),
            )

        rows.append(
            {
                "Candidate": candidate_name,
                "Section": "Graph test",
                "Question": f"Graph output Q{index}",
                "Score": max_points * similarity,
                "Max Score": max_points,
                "Status": "Pass" if similarity >= pass_threshold else "Fail",
                "Details": (
                    f"Visual match {similarity:.0%}; "
                    f"graphs {len(candidate_images)}/{len(ref_images)}; "
                    f"cell {ref_cell.get('id', index)}"
                ),
                "Reference Solution": ref_source,
            }
        )
    return rows


def _join_ref_blocks(blocks):
    if not blocks:
        return ""
    if len(blocks) == 1:
        return blocks[0]
    return "\n\n".join(f"[{i}/{len(blocks)}]\n{block}" for i, block in enumerate(blocks, start=1))


# Combined-mistake notebooks: always include reference for every intentional mistake cell.
_COMBINED_MISTAKE_CELL_IDS = (
    "fill-missing",
    "remove-duplicates",
    "outliers",
    "binning",
    "univariate",
    "multivariate",
)


def _build_email_fields(candidate, percentage, verdict, error_cells, failure_reasons, ref_blocks):
    """
    Mail-merge friendly fields for emailing candidates.
    Passed submissions that still have mistakes also get reference code.
    """
    subject = f"Notebook grading feedback — {Path(str(candidate)).name}"
    has_issues = bool((error_cells or "").strip() or ref_blocks)

    if verdict == "Passed" and not has_issues:
        body = (
            f"Hi,\n\n"
            f"Your submission ({Path(str(candidate)).name}) passed automated grading "
            f"with a score of {percentage}%.\n\n"
            f"Regards,\nGrading Team\n"
        )
        return subject, body

    lines = ["Hi,", ""]
    if verdict == "Passed":
        lines.append(
            f"Your submission ({Path(str(candidate)).name}) passed automated grading "
            f"(score: {percentage}%), but some checks still failed. "
            "Please review the feedback below."
        )
    else:
        lines.append(
            f"Your submission ({Path(str(candidate)).name}) did not pass automated grading "
            f"(score: {percentage}%)."
        )
    lines.append("")

    if error_cells:
        lines.append("Where it went wrong:")
        for cell in error_cells.split("; "):
            if cell.strip():
                lines.append(f"  • {cell.strip()}")
        lines.append("")

    # Short root-cause lines only (avoid dumping every skipped hidden test)
    short_reasons = []
    for part in (failure_reasons or "").split("; "):
        p = part.strip()
        if not p:
            continue
        if p.startswith("Hidden tests skipped") or p.startswith("Graph tests skipped"):
            short_reasons.append(p)
            continue
        if p.startswith("HEADING MISTAKE") or p.startswith("CELL ERROR") or p.startswith("CELL NOT RUN"):
            short_reasons.append(p)
            continue
        if "Assertion failed" in p or "Visual match" in p:
            short_reasons.append(p)
            continue
    if short_reasons:
        lines.append("Details:")
        for r in short_reasons[:8]:
            lines.append(f"  • {r}")
        if len(short_reasons) > 8:
            lines.append(f"  • … and {len(short_reasons) - 8} more")
        lines.append("")

    if ref_blocks:
        lines.append("Correct reference solution for the failed cell(s):")
        lines.append("")
        lines.append(_join_ref_blocks(ref_blocks))
        lines.append("")
        lines.append(
            "Please fix these cells using the reference above, re-run all notebook cells, "
            "and resubmit."
        )
    elif "HEADING MISTAKE" in (error_cells or ""):
        lines.append(
            "Your notebook headings do not match the assignment. "
            "Please download the correct template and submit that notebook "
            "(hidden tests were not run on the wrong file)."
        )
    else:
        lines.append("See the grading report for more detail.")

    lines.extend(["", "Regards,", "Grading Team", ""])
    return subject, "\n".join(lines)


def _backfill_combined_mistake_refs(ref_blocks, reference_nb):
    """Ensure combined_mistakes candidates get reference code for every intentional mistake."""
    if reference_nb is None:
        return ref_blocks
    existing = "\n".join(ref_blocks)
    by_id = {
        cell.get("id"): cell
        for cell in reference_nb.cells
        if cell.cell_type == "code" and cell.get("id")
    }
    enriched = list(ref_blocks)
    for cell_id in _COMBINED_MISTAKE_CELL_IDS:
        cell = by_id.get(cell_id)
        if cell is None:
            continue
        source = cell_source_text(cell).strip()
        if not source:
            continue
        # Skip if this cell source is already covered by a failure ref block
        if source in existing:
            continue
        block = _format_reference_block(
            "",
            source,
            kind="COMBINED MISTAKE",
            question=f"Cell `{cell_id}`",
            note="Included so every intentional combined mistake has reference code.",
        )
        enriched.append(block)
        existing = f"{existing}\n{source}"
    return enriched


def summarize(details, execution_errors, pass_percentage, reference_nb=None):
    """
    Build per-candidate summary for Excel/CSV (used to email candidates).

    Reference Solution / Email Body keep snippets for real failures
    (cell errors, heading mistake banner, hidden-test fails, graph fails).
    Passed candidates that still have mistakes also receive those references.
    Combined-mistake notebooks get reference code for every intentional mistake cell.
    """
    grouped = {}
    for row in details:
        item = grouped.setdefault(
            row["Candidate"],
            {
                "Candidate": row["Candidate"],
                "Score": 0.0,
                "Maximum": 0.0,
                "Failed Items": 0,
                "Failure Reasons": [],
                "Error Cells": [],
                "Reference Solution": "",
                "Email Subject": "",
                "Email Body": "",
                "_ref_email": [],
                "_heading": [],
                "_cell_errors": [],
                "_hidden_real": [],
                "_hidden_skipped": False,
                "_graph_real": [],
                "_graph_skipped": False,
                "_other": [],
            },
        )
        item["Score"] += row["Score"]
        item["Maximum"] += row["Max Score"]
        status = row["Status"]
        section = row.get("Section") or ""
        question = row.get("Question") or ""
        details_text = row.get("Details") or status

        if status == "Pass":
            continue

        ref = (row.get("Reference Solution") or "").strip()

        # Skipped = remaining unchecked cells after a blocker — do NOT put in email pack
        if status == "Skipped":
            continue

        # Only attach reference snippets for actionable failures (email-critical)
        if ref and section in {
            "Cell output check",
            "Cell execution",
            "Hidden test",
            "Notebook identity",
            "Graph test",
        }:
            # Skip collapsed "Skipped hidden tests" rows (empty ref anyway)
            if section == "Hidden test" and (
                "Skipped hidden tests" in details_text or details_text.startswith("Skipped")
            ):
                pass
            elif section == "Graph test" and "Skipped" in details_text:
                pass
            elif ref not in item["_ref_email"]:
                if section != "Notebook identity":
                    item["_ref_email"].append(ref)

        item["Failed Items"] += 1

        if section == "Notebook identity":
            item["_heading"].append(details_text)
            item["Error Cells"].append("HEADING MISTAKE")
        elif section in {"Cell output check", "Cell execution"}:
            item["_cell_errors"].append(details_text)
            exc = ""
            if "CELL ERROR (" in details_text:
                exc = details_text.split("CELL ERROR (", 1)[1].split(")", 1)[0]
            label = f"{question} ({exc})" if exc else question
            item["Error Cells"].append(label)
        elif section == "Hidden test":
            if "Skipped hidden tests" in details_text or details_text.startswith("Skipped"):
                item["_hidden_skipped"] = True
            else:
                item["_hidden_real"].append(f"{question}: {details_text}")
                item["Error Cells"].append(question)
        elif section == "Graph test":
            if "Skipped" in details_text:
                item["_graph_skipped"] = True
            else:
                item["_graph_real"].append(f"{question}: {details_text}")
                item["Error Cells"].append(question)
        else:
            item["_other"].append(f"{question}: {details_text}")
            item["Error Cells"].append(question)

    summary = []
    for candidate, item in grouped.items():
        percentage = item["Score"] / item["Maximum"] * 100 if item["Maximum"] else 0
        item["Score"] = round(item["Score"], 2)
        item["Maximum"] = round(item["Maximum"], 2)
        item["Percentage"] = round(percentage, 2)
        item["Final Verdict"] = (
            "Passed" if percentage >= pass_percentage and candidate not in execution_errors else "Failed"
        )

        reasons = []
        reasons.extend(item.pop("_heading"))
        reasons.extend(item.pop("_cell_errors"))
        if item.pop("_hidden_skipped"):
            root = "heading or cell errors"
            if any("HEADING MISTAKE" in r for r in reasons):
                root = "heading mistake"
            elif any("CELL ERROR" in r or "CELL NOT RUN" in r for r in reasons):
                root = "cell errors"
            reasons.append(f"Hidden tests skipped ({root} — not evaluated)")
        reasons.extend(item.pop("_hidden_real"))
        if item.pop("_graph_skipped"):
            reasons.append("Graph tests skipped (notebook blocked earlier)")
        reasons.extend(item.pop("_graph_real"))
        reasons.extend(item.pop("_other"))

        seen = set()
        error_cells = []
        for cell in item["Error Cells"]:
            if cell not in seen:
                seen.add(cell)
                error_cells.append(cell)

        item["Failure Reasons"] = "; ".join(reasons) if reasons else ""
        item["Error Cells"] = "; ".join(error_cells) if error_cells else ""

        ref_blocks = item.pop("_ref_email")
        # Heading mistake: one compact guidance block (no full notebook dump in email)
        if "HEADING MISTAKE" in item["Error Cells"] and not ref_blocks:
            ref_blocks = [
                _format_reference_block(
                    "",
                    "# Use the official assignment notebook template\n"
                    "# Keep the original markdown headings unchanged\n"
                    "# Then complete the code cells and Run All before submitting",
                    kind="HEADING MISTAKE",
                    note="Wrong file submitted — hidden tests were not run.",
                )
            ]

        # Combined notebooks: include reference for every intentional mistake cell
        if "combined_mistakes" in str(candidate).lower():
            ref_blocks = _backfill_combined_mistake_refs(ref_blocks, reference_nb)

        item["Reference Solution"] = _join_ref_blocks(ref_blocks)
        subject, body = _build_email_fields(
            candidate,
            item["Percentage"],
            item["Final Verdict"],
            item["Error Cells"],
            item["Failure Reasons"],
            ref_blocks,
        )
        item["Email Subject"] = subject
        item["Email Body"] = body
        summary.append(item)
    return sorted(summary, key=lambda row: row["Candidate"].lower())

def _heading_identity_row(candidate_name, reference_nb, candidate_bytes):
    """Flag when markdown headings show the wrong notebook was uploaded."""
    # .py scripts have no markdown — do not treat as HEADING MISTAKE
    if (candidate_name or "").lower().endswith(".py"):
        return {
            "Candidate": candidate_name,
            "Section": "Notebook identity",
            "Question": "Markdown headings",
            "Score": 0.0,
            "Max Score": 0.0,
            "Status": "Pass",
            "Details": "Heading check skipped for .py submission.",
            "Reference Solution": "",
        }

    try:
        candidate_nb = nbformat.reads(
            normalize_submission_bytes(candidate_bytes, candidate_name).decode("utf-8"),
            as_version=4,
        )
    except Exception as exc:
        return {
            "Candidate": candidate_name,
            "Section": "Notebook identity",
            "Question": "Markdown headings",
            "Score": 0.0,
            "Max Score": 0.0,
            "Status": "Fail",
            "Details": f"Could not read candidate notebook for heading check: {type(exc).__name__}",
            "Reference Solution": "",
        }

    report = markdown_heading_match(reference_nb, candidate_nb)
    return {
        "Candidate": candidate_name,
        "Section": "Notebook identity",
        "Question": "Markdown headings",
        "Score": 0.0,
        "Max Score": 0.0,
        "Status": "Pass" if report["matched"] else "Fail",
        "Details": report["details"],
        "Reference Solution": "",
    }


def _reference_rows_for_wrong_notebook(candidate_name, reference_nb):
    """Store all reference code answers in Excel when the wrong file was uploaded."""
    rows = []
    if reference_nb is None:
        return rows
    code_cell_index = -1
    for cell_index, cell in enumerate(reference_nb.cells):
        if cell.cell_type != "code":
            continue
        code_cell_index += 1
        section = nearest_section_heading(reference_nb, cell_index)
        question = (
            f"Code cell {code_cell_index + 1}: {section}"
            if section
            else f"Code cell {code_cell_index + 1}"
        )
        ref_solution = _format_reference_block(
            section,
            reference_solution_for_code_cell(reference_nb, code_cell_index, cell),
            kind="HEADING MISTAKE",
            question=question,
            note="Wrong notebook headings — this cell was not graded; correct answer below.",
        )
        if not ref_solution:
            continue
        rows.append(
            {
                "Candidate": candidate_name,
                "Section": "Reference (unchecked)",
                "Question": question,
                "Score": 0.0,
                "Max Score": 0.0,
                "Status": "Skipped",
                "Details": (
                    "Not checked — candidate markdown headings do not match the reference. "
                    "Wrong file; reference solution stored for Excel/CSV."
                ),
                "Reference Solution": ref_solution,
            }
        )
    return rows


def _grade_one_candidate(name, content, active_rubric, reference_nb, graph_config):
    """Strict-mode grade for a single candidate (full notebook re-execution)."""
    identity_row = _heading_identity_row(name, reference_nb, content)

    # Wrong headings → wrong file: do not re-execute or run hidden / graph tests
    if identity_row["Status"] != "Pass":
        reason = (
            "Skipped hidden tests: HEADING MISTAKE — candidate markdown headings "
            "do not match the reference (wrong or unrelated notebook). "
            + identity_row.get("Details", "")
        )
        detail_rows = [identity_row]
        detail_rows.extend(_reference_rows_for_wrong_notebook(name, reference_nb))
        _fail_remaining_hidden_tests(
            detail_rows,
            active_rubric["hidden_tests"],
            name,
            reason,
            reference_solution="",
        )
        if graph_config.get("enabled", True) and float(graph_config.get("max_points", 0)) > 0:
            detail_rows.append(
                {
                    "Candidate": name,
                    "Section": "Graph test",
                    "Question": "Graph execution",
                    "Score": 0.0,
                    "Max Score": float(graph_config.get("max_points", 20)),
                    "Status": "Execution Error",
                    "Details": "Skipped — wrong notebook headings (not the expected assignment file).",
                    "Reference Solution": "",
                }
            )
        return name, detail_rows, reason

    rows, executed_nb, error = grade_with_testbook(
        content, name, rubric=active_rubric, reference_nb=reference_nb
    )
    for row in rows:
        row.setdefault("Reference Solution", "")

    uploaded_nb = None
    try:
        uploaded_nb = nbformat.reads(
            normalize_submission_bytes(content, name).decode("utf-8"),
            as_version=4,
        )
    except Exception:
        uploaded_nb = None

    detail_rows = [identity_row, *rows]
    if executed_nb is not None:
        graph_detail_rows = graph_rows(
            reference_nb,
            executed_nb,
            name,
            graph_config,
            uploaded_nb=uploaded_nb,
        )
        for row in graph_detail_rows:
            row.setdefault("Reference Solution", "")
        detail_rows.extend(graph_detail_rows)
    elif graph_config.get("enabled", True) and float(graph_config.get("max_points", 0)) > 0:
        detail_rows.append(
            {
                "Candidate": name,
                "Section": "Graph test",
                "Question": "Graph execution",
                "Score": 0.0,
                "Max Score": float(graph_config.get("max_points", 20)),
                "Status": "Execution Error",
                "Details": "Skipped — notebook stopped on a cell error before graph checks.",
                "Reference Solution": next(
                    (r.get("Reference Solution") or "" for r in rows if r.get("Reference Solution")),
                    "",
                ),
            }
        )
    return name, detail_rows, error


def execute_job(job_id, reference_name, reference_bytes, candidate_payloads, rubric):
    reference_nb = load_reference_notebook(
        reference_bytes, reference_name, timeout_seconds=rubric["timeout_seconds"]
    )
    reference_has_plots = any(output_images(cell) for cell in code_cells(reference_nb))
    active_rubric = prepare_rubric_for_reference(rubric, reference_has_plots)
    graph_config = active_rubric["graph_tests"]
    workers = _grade_workers(len(candidate_payloads))
    results = {}
    completed = 0

    with jobs_lock:
        jobs[job_id]["rubric"] = rubric_public_summary(active_rubric)
        jobs[job_id]["workers"] = workers

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(
                _grade_one_candidate,
                name,
                content,
                active_rubric,
                reference_nb,
                graph_config,
            ): name
            for name, content in candidate_payloads
        }
        for future in as_completed(futures):
            name, detail_rows, error = future.result()
            results[name] = (detail_rows, error)
            completed += 1
            with jobs_lock:
                jobs[job_id].update(completed=completed, current=name)

    details = []
    execution_errors = {}
    for name, _content in candidate_payloads:
        detail_rows, error = results[name]
        details.extend(detail_rows)
        if error:
            execution_errors[name] = error

    now = datetime.now()
    report_date = now.strftime("%Y-%m-%d %H:%M")
    report_stamp = now.strftime("%Y-%m-%d_%H%M")
    summary = summarize(
        details,
        execution_errors,
        active_rubric["pass_percentage"],
        reference_nb=reference_nb,
    )
    for row in summary:
        row["Graded At"] = report_date

    with jobs_lock:
        jobs[job_id].update(
            status="complete",
            current=None,
            summary=summary,
            details=details,
            report_date=report_date,
            report_stamp=report_stamp,
        )


def run_job(job_id, reference_name, reference_bytes, candidate_payloads, rubric):
    try:
        execute_job(job_id, reference_name, reference_bytes, candidate_payloads, rubric)
    except Exception as exc:
        with jobs_lock:
            jobs[job_id].update(
                status="failed",
                current=None,
                error=f"{type(exc).__name__}: {str(exc)[:400]}",
            )


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/rubrics/default")
def get_default_rubric():
    try:
        rubric = load_rubric_from_path()
    except RubricError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {
        "summary": rubric_public_summary(rubric),
        "path": str(DEFAULT_RUBRIC_PATH.name),
    }


@app.get("/api/rubrics/default/download")
def download_default_rubric():
    if not DEFAULT_RUBRIC_PATH.exists():
        raise HTTPException(status_code=404, detail="Default rubric not found")
    return FileResponse(
        DEFAULT_RUBRIC_PATH,
        media_type="application/x-yaml",
        filename=DEFAULT_RUBRIC_PATH.name,
    )


@app.get("/api/rubrics/example/download")
def download_example_rubric():
    if not SAMPLE_TEMPLATE_PATH.exists():
        raise HTTPException(status_code=404, detail="Sample template not found")
    return FileResponse(
        SAMPLE_TEMPLATE_PATH,
        media_type="application/x-yaml",
        filename=SAMPLE_TEMPLATE_PATH.name,
    )


@app.post("/api/grade")
async def create_job(
    reference: UploadFile = File(...),
    candidates: list[UploadFile] = File(...),
    rubric: UploadFile = File(...),
):
    if not is_supported_submission(reference.filename or ""):
        raise HTTPException(status_code=400, detail="Reference must be a .ipynb or .py file")
    if any(not is_supported_submission(f.filename or "") for f in candidates):
        raise HTTPException(status_code=400, detail="Candidates must be .ipynb or .py files")
    if not rubric.filename or not rubric.filename.lower().endswith((".yaml", ".yml")):
        raise HTTPException(status_code=400, detail="A .yaml / .yml rubric upload is required")

    try:
        rubric_bytes = await rubric.read()
        active_rubric = load_rubric_from_bytes(rubric_bytes)
    except RubricError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    reference_bytes = await reference.read()
    candidate_payloads = [(item.filename, await item.read()) for item in candidates]
    job_id = uuid.uuid4().hex
    with jobs_lock:
        jobs[job_id] = {
            "id": job_id,
            "status": "running",
            "total": len(candidate_payloads),
            "completed": 0,
            "current": None,
            "summary": [],
            "details": [],
            "rubric": rubric_public_summary(active_rubric),
            "rubric_filename": rubric.filename,
        }
    threading.Thread(
        target=run_job,
        args=(job_id, reference.filename, reference_bytes, candidate_payloads, active_rubric),
        daemon=True,
    ).start()
    return jobs[job_id]


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    with jobs_lock:
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        return job.copy()


def _frontend_file(name: str) -> FileResponse:
    path = (FRONTEND_DIR / name).resolve()
    if FRONTEND_DIR.resolve() not in path.parents and path != FRONTEND_DIR.resolve():
        raise HTTPException(status_code=404, detail="Not found")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Frontend not found")
    return FileResponse(path)


@app.get("/")
def serve_index():
    return _frontend_file("index.html")


@app.get("/styles.css")
def serve_styles():
    return _frontend_file("styles.css")


@app.get("/app.js")
def serve_app_js():
    return _frontend_file("app.js")


@app.get("/ui-analysis-concept.html")
def serve_concept():
    return _frontend_file("ui-analysis-concept.html")
