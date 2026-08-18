"""Grade a single candidate against an executed reference notebook."""

import nbformat

from .graph_grading import graph_rows
from .notebook_execution import (
    grade_with_testbook,
    markdown_heading_match,
    normalize_submission_bytes,
)


def heading_identity_row(candidate_name, reference_nb, candidate_bytes):
    if (candidate_name or "").lower().endswith(".py"):
        return {
            "Candidate": candidate_name, "Section": "Notebook identity",
            "Question": "Markdown headings", "Score": 0.0, "Max Score": 0.0,
            "Status": "Pass", "Details": "Heading check skipped for .py submission.",
            "Reference Solution": "",
        }
    try:
        candidate_nb = nbformat.reads(
            normalize_submission_bytes(candidate_bytes, candidate_name).decode("utf-8"),
            as_version=4,
        )
    except Exception as exc:
        return {
            "Candidate": candidate_name, "Section": "Notebook identity",
            "Question": "Markdown headings", "Score": 0.0, "Max Score": 0.0,
            "Status": "Fail",
            "Details": f"Could not read candidate notebook for heading check: {type(exc).__name__}",
            "Reference Solution": "",
        }
    report = markdown_heading_match(reference_nb, candidate_nb)
    return {
        "Candidate": candidate_name, "Section": "Notebook identity",
        "Question": "Markdown headings", "Score": 0.0, "Max Score": 0.0,
        "Status": "Pass",
        "Details": (
            report["details"]
            if report["matched"]
            else f"{report['details']} Grading continued using code and rubric checks."
        ),
        "Reference Solution": "",
    }


def grade_candidate(
    name,
    content,
    active_rubric,
    reference_nb,
    graph_config,
    assignment_data=None,
):
    """Execute and grade one candidate, returning name, report rows, and execution error."""
    identity_row = heading_identity_row(name, reference_nb, content)

    rows, executed_nb, error = grade_with_testbook(
        content,
        name,
        rubric=active_rubric,
        reference_nb=reference_nb,
        assignment_data=assignment_data,
    )
    for row in rows:
        row.setdefault("Reference Solution", "")
    try:
        uploaded_nb = nbformat.reads(
            normalize_submission_bytes(content, name).decode("utf-8"), as_version=4
        )
    except Exception:
        uploaded_nb = None

    detail_rows = [identity_row, *rows]
    if executed_nb is not None:
        graph_detail_rows = graph_rows(
            reference_nb, executed_nb, name, graph_config, uploaded_nb=uploaded_nb
        )
        for row in graph_detail_rows:
            row.setdefault("Reference Solution", "")
        detail_rows.extend(graph_detail_rows)
    elif graph_config.get("enabled", True) and float(graph_config.get("max_points", 0)) > 0:
        detail_rows.append({
            "Candidate": name, "Section": "Graph test", "Question": "Graph execution",
            "Score": 0.0, "Max Score": float(graph_config.get("max_points", 20)),
            "Status": "Execution Error",
            "Details": "Skipped — notebook stopped on a cell error before graph checks.",
            "Reference Solution": next(
                (row.get("Reference Solution") or "" for row in rows if row.get("Reference Solution")), ""
            ),
        })
    return name, detail_rows, error
