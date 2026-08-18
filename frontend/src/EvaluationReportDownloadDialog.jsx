import { useState } from "react";

import { evaluationApi } from "./api";

const EXPORT_FIELDS = [
  { key: "name", label: "Name" },
  { key: "employee_id", label: "Employee ID" },
  { key: "candidate_email", label: "Email", hint: "Candidate address" },
  { key: "lob", label: "LOB" },
  { key: "submitted", label: "Submitted" },
  { key: "evaluation_status", label: "Evaluation Status" },
  { key: "evaluation_date_time", label: "Evaluation Date Time" },
  { key: "comments", label: "Comments" },
  { key: "test_break", label: "Test Break" },
  { key: "report", label: "Report" },
  { key: "reeval", label: "ReEval" },
  { key: "email_content", label: "Email", hint: "Generated email content" },
];

export default function EvaluationReportDownloadDialog({
  open,
  onClose,
  programId,
  sectionId,
  rows,
}) {
  const [fields, setFields] = useState(
    () => EXPORT_FIELDS.map((field) => ({ ...field, selected: true })),
  );
  const [draggedField, setDraggedField] = useState("");
  const [error, setError] = useState("");
  const [downloading, setDownloading] = useState(false);
  const selected = fields.filter((field) => field.selected);

  const close = () => {
    if (downloading) return;
    setError("");
    onClose();
  };

  const moveField = (sourceKey, targetKey) => {
    if (!sourceKey || sourceKey === targetKey) return;
    setFields((current) => {
      const sourceIndex = current.findIndex((field) => field.key === sourceKey);
      const targetIndex = current.findIndex((field) => field.key === targetKey);
      if (sourceIndex < 0 || targetIndex < 0) return current;
      const next = [...current];
      const [moved] = next.splice(sourceIndex, 1);
      next.splice(targetIndex, 0, moved);
      return next;
    });
  };

  const shiftField = (key, offset) => {
    setFields((current) => {
      const index = current.findIndex((field) => field.key === key);
      const target = index + offset;
      if (index < 0 || target < 0 || target >= current.length) return current;
      const next = [...current];
      [next[index], next[target]] = [next[target], next[index]];
      return next;
    });
  };

  const download = async () => {
    if (!selected.length || downloading) return;
    setDownloading(true);
    setError("");
    try {
      const blob = await evaluationApi.downloadEvaluationReport(programId, sectionId, {
        columns: selected.map((field) => field.key),
        rows,
      });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `evaluation_report_${sectionId}.xlsx`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      onClose();
    } catch (reason) {
      setError(reason.message || "Unable to download the evaluation report.");
    } finally {
      setDownloading(false);
    }
  };

  if (!open) return null;
  return (
    <div className="candidate-report-layer" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && close()}>
      <section className="candidate-report-dialog evaluation-export-dialog" role="dialog" aria-modal="true" aria-labelledby="evaluation-export-title">
        <header>
          <div><small>DOWNLOAD REPORT</small><h2 id="evaluation-export-title">Choose columns and order</h2></div>
          <button type="button" disabled={downloading} onClick={close} aria-label="Close download options">×</button>
        </header>
        <div className="evaluation-export-content">
          <div className="evaluation-export-toolbar">
            <p>Select multiple columns, then drag them into the required Excel order.</p>
            <div>
              <button type="button" onClick={() => setFields((current) => current.map((field) => ({ ...field, selected: true })))}>Select all</button>
              <button type="button" onClick={() => setFields((current) => current.map((field) => ({ ...field, selected: false })))}>Clear</button>
            </div>
          </div>
          <ol className="evaluation-export-fields">
            {fields.map((field, index) => (
              <li
                key={field.key}
                draggable
                className={draggedField === field.key ? "is-dragging" : ""}
                onDragStart={(event) => {
                  setDraggedField(field.key);
                  event.dataTransfer.effectAllowed = "move";
                  event.dataTransfer.setData("text/plain", field.key);
                }}
                onDragOver={(event) => {
                  event.preventDefault();
                  event.dataTransfer.dropEffect = "move";
                }}
                onDrop={(event) => {
                  event.preventDefault();
                  moveField(event.dataTransfer.getData("text/plain") || draggedField, field.key);
                  setDraggedField("");
                }}
                onDragEnd={() => setDraggedField("")}
              >
                <span className="evaluation-export-drag" aria-hidden="true">⋮⋮</span>
                <label>
                  <input
                    type="checkbox"
                    checked={field.selected}
                    onChange={() => setFields((current) => current.map((item) => (
                      item.key === field.key ? { ...item, selected: !item.selected } : item
                    )))}
                  />
                  <span>{field.label}{field.hint ? <small>{field.hint}</small> : null}</span>
                </label>
                <div className="evaluation-export-order">
                  <button type="button" disabled={index === 0} onClick={() => shiftField(field.key, -1)} aria-label={`Move ${field.label} up`}>↑</button>
                  <button type="button" disabled={index === fields.length - 1} onClick={() => shiftField(field.key, 1)} aria-label={`Move ${field.label} down`}>↓</button>
                </div>
              </li>
            ))}
          </ol>
          {error ? <p className="evaluation-export-error" role="alert">{error}</p> : null}
        </div>
        <footer>
          <button type="button" className="is-secondary" disabled={downloading} onClick={close}>Cancel</button>
          <button type="button" disabled={downloading || !selected.length} onClick={download}>{downloading ? "Preparing…" : `Download ${selected.length} columns`}</button>
        </footer>
      </section>
    </div>
  );
}
