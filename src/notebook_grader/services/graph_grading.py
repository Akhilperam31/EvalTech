"""Plot extraction and visual grading for executed notebooks."""

import base64
import io

import numpy as np
from PIL import Image, ImageOps

from .notebook_execution import _format_reference_block, cell_source_text


def code_cells(notebook):
    return [cell for cell in notebook.cells if cell.cell_type == "code"]


def output_images(cell):
    """Decode PNG images embedded in a notebook cell's outputs."""
    images = []
    outputs = cell.get("outputs", []) if hasattr(cell, "get") else getattr(cell, "outputs", []) or []
    for output in outputs:
        output_type = output.get("output_type") if isinstance(output, dict) else getattr(output, "output_type", None)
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
    """Return a 0..1 similarity score using size, pixels, and correlation."""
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
    """Build report rows by comparing reference and candidate plot outputs."""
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
        if not ref_images:
            continue
        candidate_cell = candidate_by_id.get(ref_cell.get("id"))
        if candidate_cell is None and index - 1 < len(candidate_cells):
            candidate_cell = candidate_cells[index - 1]
        cand_images = output_images(candidate_cell or {})
        if not cand_images and uploaded_nb is not None:
            uploaded_cell = uploaded_by_id.get(ref_cell.get("id"))
            if uploaded_cell is None and index - 1 < len(uploaded_cells):
                uploaded_cell = uploaded_cells[index - 1]
            cand_images = output_images(uploaded_cell or {})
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
                max(image_similarity(ref, candidate) for candidate in candidate_images)
                for ref in ref_images
            ) / len(ref_images)
            similarity = 0.5 * count_score + 0.5 * visual_score

        source = cell_source_text(ref_cell).strip()
        ref_source = ""
        if similarity < pass_threshold and source:
            ref_source = _format_reference_block(
                "",
                source,
                kind="GRAPH FAIL",
                question=f"Graph output Q{index} (cell {ref_cell.get('id', index)})",
                note=(
                    f"Visual match {similarity:.0%}; graphs {len(candidate_images)}/{len(ref_images)}. "
                    "Your cell should produce similar plot output(s)."
                ),
            )
        rows.append({
            "Candidate": candidate_name,
            "Section": "Graph test",
            "Question": f"Graph output Q{index}",
            "Score": max_points * similarity,
            "Max Score": max_points,
            "Status": "Pass" if similarity >= pass_threshold else "Fail",
            "Details": (
                f"Visual match {similarity:.0%}; graphs {len(candidate_images)}/{len(ref_images)}; "
                f"cell {ref_cell.get('id', index)}"
            ),
            "Reference Solution": ref_source,
        })
    return rows
