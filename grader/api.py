import base64
import io
import os
import threading
import uuid
from datetime import date
from pathlib import Path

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
from .testbook_grader import grade_with_testbook, is_supported_submission, load_reference_notebook

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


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
    for output in cell.get("outputs", []):
        if output.output_type not in {"execute_result", "display_data"}:
            continue
        encoded = output.get("data", {}).get("image/png")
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


def graph_rows(reference_nb, candidate_nb, candidate_name, graph_config):
    if not graph_config.get("enabled", True):
        return []

    reference_graphs = []
    candidate_by_id = {cell.get("id"): cell for cell in code_cells(candidate_nb) if cell.get("id")}
    candidate_cells = code_cells(candidate_nb)
    for index, ref_cell in enumerate(code_cells(reference_nb), start=1):
        ref_images = output_images(ref_cell)
        if ref_images:
            candidate_cell = candidate_by_id.get(ref_cell.get("id"))
            if candidate_cell is None and index - 1 < len(candidate_cells):
                candidate_cell = candidate_cells[index - 1]
            reference_graphs.append((index, ref_cell, ref_images, output_images(candidate_cell or {})))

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
        rows.append(
            {
                "Candidate": candidate_name,
                "Section": "Graph test",
                "Question": f"Graph output Q{index}",
                "Score": max_points * similarity,
                "Max Score": max_points,
                "Status": "Pass" if similarity >= pass_threshold else "Fail",
                "Details": f"Visual match {similarity:.0%}; graphs {len(candidate_images)}/{len(ref_images)}; cell {ref_cell.get('id', index)}",
            }
        )
    return rows


def summarize(details, execution_errors, pass_percentage):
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
            },
        )
        item["Score"] += row["Score"]
        item["Maximum"] += row["Max Score"]
        if row["Status"] != "Pass":
            item["Failed Items"] += 1
            item["Failure Reasons"].append(f"{row['Question']}: {row.get('Details', row['Status'])}")
            item["Error Cells"].append(row["Question"])
            # Keep the first non-empty reference solution (first failing cell)
            if not item["Reference Solution"] and row.get("Reference Solution"):
                item["Reference Solution"] = row["Reference Solution"]

    summary = []
    for candidate, item in grouped.items():
        percentage = item["Score"] / item["Maximum"] * 100 if item["Maximum"] else 0
        item["Score"] = round(item["Score"], 2)
        item["Maximum"] = round(item["Maximum"], 2)
        item["Percentage"] = round(percentage, 2)
        item["Final Verdict"] = (
            "Passed" if percentage >= pass_percentage and candidate not in execution_errors else "Failed"
        )
        item["Failure Reasons"] = "; ".join(item["Failure Reasons"]) if item["Failure Reasons"] else ""
        item["Error Cells"] = "; ".join(item["Error Cells"]) if item["Error Cells"] else ""
        summary.append(item)
    return sorted(summary, key=lambda row: row["Candidate"].lower())


def execute_job(job_id, reference_name, reference_bytes, candidate_payloads, rubric):
    reference_nb = load_reference_notebook(
        reference_bytes, reference_name, timeout_seconds=rubric["timeout_seconds"]
    )
    reference_has_plots = any(output_images(cell) for cell in code_cells(reference_nb))
    active_rubric = prepare_rubric_for_reference(rubric, reference_has_plots)
    graph_config = active_rubric["graph_tests"]
    details = []
    execution_errors = {}

    with jobs_lock:
        jobs[job_id]["rubric"] = rubric_public_summary(active_rubric)

    for index, (name, content) in enumerate(candidate_payloads, start=1):
        rows, executed_nb, error = grade_with_testbook(
            content, name, rubric=active_rubric, reference_nb=reference_nb
        )
        # Ensure every detail row has the export column
        for row in rows:
            row.setdefault("Reference Solution", "")
        details.extend(rows)
        if executed_nb is not None:
            graph_detail_rows = graph_rows(reference_nb, executed_nb, name, graph_config)
            for row in graph_detail_rows:
                row.setdefault("Reference Solution", "")
            details.extend(graph_detail_rows)
        else:
            execution_errors[name] = error
            if graph_config.get("enabled", True) and float(graph_config.get("max_points", 0)) > 0:
                # Skip graph scoring when notebook did not finish executing
                details.append(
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
        with jobs_lock:
            jobs[job_id].update(completed=index, current=name)

    with jobs_lock:
        jobs[job_id].update(
            status="complete",
            current=None,
            summary=summarize(details, execution_errors, active_rubric["pass_percentage"]),
            details=details,
            report_date=date.today().isoformat(),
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
