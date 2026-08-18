"""Transform grading detail rows into candidate summaries and email feedback."""

from pathlib import Path

from .notebook_execution import _format_reference_block, cell_source_text


COMBINED_MISTAKE_CELL_IDS = (
    "fill-missing", "remove-duplicates", "outliers", "binning", "univariate", "multivariate"
)


def join_reference_blocks(blocks: list[str]) -> str:
    if not blocks:
        return ""
    if len(blocks) == 1:
        return blocks[0]
    return "\n\n".join(
        f"[{index}/{len(blocks)}]\n{block}" for index, block in enumerate(blocks, start=1)
    )


def build_email_fields(
    candidate,
    percentage,
    verdict,
    error_cells,
    failure_reasons,
    ref_blocks,
    signature_name="Grading Team",
):
    """Build mail-merge fields for a candidate's grading result."""
    subject = f"Notebook grading feedback — {Path(str(candidate)).name}"
    has_issues = bool((error_cells or "").strip() or ref_blocks)
    if verdict == "Passed" and not has_issues:
        body = (
            f"Hi,\n\nYour submission ({Path(str(candidate)).name}) passed automated grading "
            f"with a score of {percentage}%.\n\nRegards,\n**{signature_name}**\n"
            "AI & GenAI Talent Transformation\nCTO & Ecosystem\n"
        )
        return subject, body

    lines = ["Hi,", ""]
    if verdict == "Passed":
        lines.append(
            f"Your submission ({Path(str(candidate)).name}) passed automated grading "
            f"(score: {percentage}%), but some checks still failed. Please review the feedback below."
        )
    else:
        lines.append(
            f"Your submission ({Path(str(candidate)).name}) did not pass automated grading "
            f"(score: {percentage}%)."
        )
    lines.append("")
    if error_cells:
        lines.append("Where it went wrong:")
        lines.extend(f"  • {cell.strip()}" for cell in error_cells.split("; ") if cell.strip())
        lines.append("")

    short_reasons = []
    for part in (failure_reasons or "").split("; "):
        reason = part.strip()
        if not reason:
            continue
        if reason.startswith(("Hidden tests skipped", "Graph tests skipped")):
            short_reasons.append(reason)
        elif reason.startswith(("HEADING MISTAKE", "CELL ERROR", "CELL NOT RUN")):
            short_reasons.append(reason)
        elif "Assertion failed" in reason or "Visual match" in reason:
            short_reasons.append(reason)
    if short_reasons:
        lines.append("Details:")
        lines.extend(f"  • {reason}" for reason in short_reasons[:8])
        if len(short_reasons) > 8:
            lines.append(f"  • … and {len(short_reasons) - 8} more")
        lines.append("")

    if ref_blocks:
        lines.extend([
            "Correct reference solution for the failed cell(s):",
            "",
            join_reference_blocks(ref_blocks),
            "",
            "Please fix the identified cells based on the reference solution provided above "
            "and re-run all cells in the notebook.",
            "",
            "**Note:** There is no need to resubmit the notebook, as the submission has "
            "already been evaluated.",
        ])
    elif "HEADING MISTAKE" in (error_cells or ""):
        lines.append(
            "Your notebook headings do not match the assignment. Please download the correct template "
            "and submit that notebook (hidden tests were not run on the wrong file)."
        )
    else:
        lines.append("See the grading report for more detail.")
    lines.extend([
        "",
        "Regards,",
        f"**{signature_name}**",
        "AI & GenAI Talent Transformation",
        "CTO & Ecosystem",
        "",
    ])
    return subject, "\n".join(lines)


def backfill_combined_mistake_refs(ref_blocks, reference_nb):
    if reference_nb is None:
        return ref_blocks
    existing = "\n".join(ref_blocks)
    by_id = {
        cell.get("id"): cell
        for cell in reference_nb.cells
        if cell.cell_type == "code" and cell.get("id")
    }
    enriched = list(ref_blocks)
    for cell_id in COMBINED_MISTAKE_CELL_IDS:
        cell = by_id.get(cell_id)
        if cell is None:
            continue
        source = cell_source_text(cell).strip()
        if not source or source in existing:
            continue
        enriched.append(_format_reference_block(
            "", source, kind="COMBINED MISTAKE", question=f"Cell `{cell_id}`",
            note="Included so every intentional combined mistake has reference code.",
        ))
        existing = f"{existing}\n{source}"
    return enriched


def _new_candidate(candidate):
    return {
        "Candidate": candidate, "Score": 0.0, "Maximum": 0.0, "Failed Items": 0,
        "Failure Reasons": [], "Error Cells": [], "Reference Solution": "",
        "Email Subject": "", "Email Body": "", "_ref_email": [], "_heading": [],
        "_cell_errors": [], "_hidden_real": [], "_hidden_skipped": False,
        "_graph_real": [], "_graph_skipped": False, "_other": [],
    }


def _collect_failure(item, row):
    status = row["Status"]
    section = row.get("Section") or ""
    question = row.get("Question") or ""
    details_text = row.get("Details") or status
    if status in {"Pass", "Skipped"}:
        return
    ref = (row.get("Reference Solution") or "").strip()
    actionable = {"Cell output check", "Cell execution", "Hidden test", "Notebook identity", "Graph test"}
    skipped_hidden = section == "Hidden test" and (
        "Skipped hidden tests" in details_text or details_text.startswith("Skipped")
    )
    skipped_graph = section == "Graph test" and "Skipped" in details_text
    if ref and section in actionable and not skipped_hidden and not skipped_graph:
        if section != "Notebook identity" and ref not in item["_ref_email"]:
            item["_ref_email"].append(ref)
    item["Failed Items"] += 1
    if section == "Notebook identity":
        item["_heading"].append(details_text)
        item["Error Cells"].append("HEADING MISTAKE")
    elif section in {"Cell output check", "Cell execution"}:
        item["_cell_errors"].append(details_text)
        exception = ""
        if "CELL ERROR (" in details_text:
            exception = details_text.split("CELL ERROR (", 1)[1].split(")", 1)[0]
        item["Error Cells"].append(f"{question} ({exception})" if exception else question)
    elif section == "Hidden test":
        if skipped_hidden:
            item["_hidden_skipped"] = True
        else:
            item["_hidden_real"].append(f"{question}: {details_text}")
            item["Error Cells"].append(question)
    elif section == "Graph test":
        if skipped_graph:
            item["_graph_skipped"] = True
        else:
            item["_graph_real"].append(f"{question}: {details_text}")
            item["Error Cells"].append(question)
    else:
        item["_other"].append(f"{question}: {details_text}")
        item["Error Cells"].append(question)


def _finalize_candidate(
    candidate,
    item,
    execution_errors,
    pass_percentage,
    reference_nb,
    signature_name,
):
    percentage = item["Score"] / item["Maximum"] * 100 if item["Maximum"] else 0
    item["Score"] = round(item["Score"], 2)
    item["Maximum"] = round(item["Maximum"], 2)
    item["Percentage"] = round(percentage, 2)
    item["Final Verdict"] = (
        "Passed" if percentage >= pass_percentage and candidate not in execution_errors else "Failed"
    )
    reasons = [*item.pop("_heading"), *item.pop("_cell_errors")]
    if item.pop("_hidden_skipped"):
        root = "heading or cell errors"
        if any("HEADING MISTAKE" in reason for reason in reasons):
            root = "heading mistake"
        elif any("CELL ERROR" in reason or "CELL NOT RUN" in reason for reason in reasons):
            root = "cell errors"
        reasons.append(f"Hidden tests skipped ({root} — not evaluated)")
    reasons.extend(item.pop("_hidden_real"))
    if item.pop("_graph_skipped"):
        reasons.append("Graph tests skipped (notebook blocked earlier)")
    reasons.extend(item.pop("_graph_real"))
    reasons.extend(item.pop("_other"))
    item["Failure Reasons"] = "; ".join(reasons) if reasons else ""
    item["Error Cells"] = "; ".join(dict.fromkeys(item["Error Cells"]))
    ref_blocks = item.pop("_ref_email")
    if "HEADING MISTAKE" in item["Error Cells"] and not ref_blocks:
        ref_blocks = [_format_reference_block(
            "",
            "# Use the official assignment notebook template\n"
            "# Keep the original markdown headings unchanged\n"
            "# Then complete the code cells and Run All before submitting",
            kind="HEADING MISTAKE", note="Wrong file submitted — hidden tests were not run.",
        )]
    if "combined_mistakes" in str(candidate).lower():
        ref_blocks = backfill_combined_mistake_refs(ref_blocks, reference_nb)
    item["Reference Solution"] = join_reference_blocks(ref_blocks)
    item["Email Subject"], item["Email Body"] = build_email_fields(
        candidate, item["Percentage"], item["Final Verdict"], item["Error Cells"],
        item["Failure Reasons"], ref_blocks, signature_name,
    )
    return item


def summarize(
    details,
    execution_errors,
    pass_percentage,
    reference_nb=None,
    signature_name="Grading Team",
):
    """Build one export-ready summary row per candidate."""
    grouped = {}
    for row in details:
        item = grouped.setdefault(row["Candidate"], _new_candidate(row["Candidate"]))
        item["Score"] += row["Score"]
        item["Maximum"] += row["Max Score"]
        _collect_failure(item, row)
    summary = [
        _finalize_candidate(
            candidate,
            item,
            execution_errors,
            pass_percentage,
            reference_nb,
            signature_name,
        )
        for candidate, item in grouped.items()
    ]
    return sorted(summary, key=lambda row: row["Candidate"].lower())
