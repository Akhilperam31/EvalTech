import { useEffect, useMemo, useRef, useState } from "react";
import { readSheet as readXlsxFile } from "read-excel-file/browser";
import { evaluationApi, isAbortError } from "./api";

const REQUIRED_HEADERS = ["Name", "Employee ID", "Email", "LOB"];
const cellText = (value) => String(value ?? "").trim();

const formatUpdatedAt = (value) => {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return cellText(value);
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
};

const normalizeRoster = (payload) => ({
  candidates: Array.isArray(payload?.candidates)
    ? payload.candidates.map((candidate, index) => ({
      id: `${candidate.employee_id || "candidate"}-${index}`,
      name: cellText(candidate.name),
      employeeId: cellText(candidate.employee_id),
      email: cellText(candidate.email),
      lob: cellText(candidate.lob),
    }))
    : [],
  fileName: cellText(payload?.filename),
});

function SubmissionStatusCells({ candidate, statuses }) {
  const result = statuses.get(candidate.email.trim().toLocaleLowerCase());
  const label = result ? result.submitted ? "Yes" : "No" : "Not checked";
  return <>
    <td><span className={`candidate-submitted-status ${result?.submitted === false ? "is-not-submitted" : ""} ${!result ? "is-pending" : ""}`}>{label}</span></td>
    <td className="candidate-updated-at">{result ? formatUpdatedAt(result.updated_on) : "—"}</td>
  </>;
}

const validateWorkbook = async (file) => {
  if (!file.name.toLocaleLowerCase().endsWith(".xlsx")) {
    throw new Error("Candidate roster must be an .xlsx file.");
  }
  const rows = await readXlsxFile(file);
  if (!rows.length) throw new Error("The Excel file is empty.");
  const headers = rows[0].map(cellText);
  if (
    headers.length !== REQUIRED_HEADERS.length ||
    REQUIRED_HEADERS.some((header, index) => headers[index] !== header)
  ) {
    throw new Error("Excel columns must be exactly: Name, Employee ID, Email, LOB.");
  }
  const candidates = rows.slice(1).filter((row) => row.some((cell) => cellText(cell)));
  if (!candidates.length) throw new Error("The Excel file must contain at least one candidate.");
  candidates.forEach((row, index) => {
    if (row.length !== REQUIRED_HEADERS.length || row.some((cell) => !cellText(cell))) {
      throw new Error(`Excel row ${index + 2} must contain Name, Employee ID, Email, and LOB.`);
    }
  });
};

const apiCandidate = (candidate) => ({
  name: cellText(candidate.name),
  employee_id: cellText(candidate.employeeId),
  email: cellText(candidate.email),
  lob: cellText(candidate.lob),
});

export default function SubmissionManagement({ programId, sectionId = "", submissionMode = false, submissionCheck = null }) {
  const inputRef = useRef(null);
  const [candidates, setCandidates] = useState([]);
  const [fileName, setFileName] = useState("");
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [lob, setLob] = useState("All");
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [editing, setEditing] = useState(false);
  const [draftCandidates, setDraftCandidates] = useState([]);
  const [saving, setSaving] = useState(false);
  const [downloading, setDownloading] = useState(false);

  const applyRoster = (payload) => {
    const roster = normalizeRoster(payload);
    setCandidates(roster.candidates);
    setFileName(roster.fileName);
    setEditing(false);
    setDraftCandidates([]);
  };

  useEffect(() => {
    const controller = new AbortController();
    let current = true;
    setLoading(true);
    setError("");
    setCandidates([]);
    setFileName("");
    setQuery("");
    setLob("All");
    setEditing(false);
    evaluationApi.getCandidateRoster(programId, { signal: controller.signal })
      .then((payload) => current && applyRoster(payload))
      .catch((reason) => {
        if (current && !isAbortError(reason)) {
          setError(
            [404, 405].includes(reason.status)
              ? "Candidate roster service is unavailable. Restart the API and refresh this page."
              : reason.message || "Unable to load the candidate roster.",
          );
        }
      })
      .finally(() => current && setLoading(false));
    return () => {
      current = false;
      controller.abort();
    };
  }, [programId]);

  const lobs = useMemo(
    () => [...new Set(candidates.map((item) => item.lob).filter(Boolean))].sort(),
    [candidates],
  );
  const visible = useMemo(() => {
    const normalizedQuery = query.trim().toLocaleLowerCase();
    return candidates.filter(
      (item) =>
        (lob === "All" || item.lob === lob) &&
        (!normalizedQuery || `${item.name} ${item.employeeId} ${item.email} ${item.lob}`
          .toLocaleLowerCase()
          .includes(normalizedQuery)),
    );
  }, [candidates, lob, query]);

  const upload = async (file) => {
    if (!file || uploading) return;
    setUploading(true);
    setError("");
    try {
      await validateWorkbook(file);
      applyRoster(await evaluationApi.replaceCandidateRoster(programId, file));
      setLob("All");
      setQuery("");
    } catch (reason) {
      setError(
        [404, 405].includes(reason.status)
          ? "Candidate upload service is unavailable. Restart the API and refresh this page."
          : reason.message || "Unable to upload this Excel file.",
      );
    } finally {
      setUploading(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  };

  const beginEditing = () => {
    setError("");
    setQuery("");
    setLob("All");
    setDraftCandidates(candidates.map((candidate) => ({ ...candidate })));
    setEditing(true);
  };

  const updateDraft = (index, field, value) => {
    setDraftCandidates((current) => current.map(
      (candidate, candidateIndex) => candidateIndex === index
        ? { ...candidate, [field]: value }
        : candidate,
    ));
  };

  const addCandidate = () => {
    setDraftCandidates((current) => [
      ...current,
      { id: `new-${Date.now()}-${current.length}`, name: "", employeeId: "", email: "", lob: "" },
    ]);
  };

  const saveChanges = async () => {
    if (saving) return;
    if (!draftCandidates.length) {
      setError("The candidate roster must contain at least one candidate.");
      return;
    }
    const incomplete = draftCandidates.findIndex((candidate) =>
      Object.values(apiCandidate(candidate)).some((value) => !value));
    if (incomplete >= 0) {
      setError(`Candidate row ${incomplete + 1} must contain Name, Employee ID, Email, and LOB.`);
      return;
    }
    setSaving(true);
    setError("");
    try {
      applyRoster(await evaluationApi.updateCandidateRoster(
        programId,
        draftCandidates.map(apiCandidate),
      ));
    } catch (reason) {
      setError(reason.message || "Unable to save candidate changes.");
    } finally {
      setSaving(false);
    }
  };

  const download = async () => {
    if (downloading) return;
    setDownloading(true);
    setError("");
    try {
      const blob = submissionMode
        ? await evaluationApi.downloadSubmissionTable(programId, sectionId)
        : await evaluationApi.downloadCandidateRoster(programId);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      const baseName = fileName.replace(/\.xlsx$/i, "") || "candidate-roster";
      anchor.href = url;
      anchor.download = submissionMode
        ? `${baseName}-submission-management.xlsx`
        : `${baseName}-current.xlsx`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
    } catch (reason) {
      setError(reason.message || "Unable to download the candidate roster.");
    } finally {
      setDownloading(false);
    }
  };

  const tableCandidates = editing ? draftCandidates : visible;
  const submissionStatuses = useMemo(
    () => new Map(
      (submissionCheck?.results || []).map((result) => [
        cellText(result.email).toLocaleLowerCase(),
        result,
      ]),
    ),
    [submissionCheck],
  );

  return (
    <section className={`submission-dashboard ${submissionMode ? "is-global-submission" : ""}`} aria-labelledby="candidate-dashboard-title">
      <div className="submission-title">
        <div>
          {!submissionMode ? <p>SUBMISSION MANAGEMENT</p> : null}
          <h2 id="candidate-dashboard-title">Candidates List</h2>
          {!submissionMode ? <span>Upload, maintain, and export the candidate roster for this Program.</span> : null}
        </div>
        {candidates.length > 0 && (
          <div className="candidate-title-actions">
            {editing ? <>
              <button type="button" className="candidate-action-secondary" disabled={saving} onClick={() => { setEditing(false); setDraftCandidates([]); setError(""); }}>Cancel</button>
              <button type="button" disabled={saving} onClick={() => void saveChanges()}>{saving ? "Saving…" : "Save changes"}</button>
            </> : <>
              <button type="button" className="candidate-action-secondary" onClick={beginEditing}>Edit candidates</button>
              <button type="button" className="candidate-action-secondary" disabled={downloading} onClick={() => void download()}>{downloading ? "Downloading…" : "Download Excel"}</button>
              {!submissionMode ? <button type="button" disabled={uploading} onClick={() => inputRef.current?.click()}>{uploading ? "Uploading…" : "Replace Excel file"}</button> : null}
            </>}
          </div>
        )}
      </div>
      <input
        ref={inputRef}
        className="file-input"
        type="file"
        accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        onChange={(event) => void upload(event.target.files?.[0])}
      />
      {error && candidates.length > 0 ? <div className="candidate-upload-error" role="alert">{error}</div> : null}
      {!candidates.length ? (
        <button
          type="button"
          className={`excel-dropzone ${error ? "has-error" : ""}`}
          onClick={() => !loading && inputRef.current?.click()}
          disabled={loading || uploading}
        >
          <span className="excel-icon">X</span>
          <strong>{loading ? "Loading candidate roster…" : uploading ? "Uploading Excel file…" : "Upload candidate Excel file"}</strong>
          <small>Required columns, in order: Name, Employee ID, Email, LOB</small>
          <em>Choose .xlsx file</em>
          {error && <b role="alert">{error}</b>}
        </button>
      ) : (
        <>
          <div className="candidate-stats">
            <article><small>Total candidates</small><strong>{editing ? draftCandidates.length : candidates.length}</strong></article>
            <article><small>Lines of business</small><strong>{lobs.length}</strong></article>
            {!submissionMode ? <article><small>Uploaded file</small><strong title={fileName}>{fileName}</strong></article> : null}
          </div>
          {editing ? (
            <div className="candidate-edit-toolbar">
              <span>Edit the values below. Employee IDs are always saved and exported as text.</span>
              <button type="button" onClick={addCandidate}>+ Add candidate</button>
            </div>
          ) : (
            <div className="candidate-toolbar">
              <label><span aria-hidden="true">⌕</span><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search candidates" /></label>
              <select aria-label="Filter by line of business" value={lob} onChange={(event) => setLob(event.target.value)}>
                <option>All</option>
                {lobs.map((item) => <option key={item}>{item}</option>)}
              </select>
              <span>{visible.length} result{visible.length === 1 ? "" : "s"}</span>
            </div>
          )}
          <div className={`candidate-table-wrap ${editing ? "is-editing" : ""}`}>
            <table>
              <thead><tr>{REQUIRED_HEADERS.map((header) => <th key={header}>{header}</th>)}{submissionMode ? <><th>Submitted</th><th>Updated On</th></> : null}{editing ? <th>Actions</th> : null}</tr></thead>
              <tbody>
                {tableCandidates.map((candidate, index) => editing ? (
                  <tr key={candidate.id}>
                    <td><input aria-label={`Candidate ${index + 1} name`} value={candidate.name} onChange={(event) => updateDraft(index, "name", event.target.value)} /></td>
                    <td><input aria-label={`Candidate ${index + 1} employee ID`} inputMode="text" value={candidate.employeeId} onChange={(event) => updateDraft(index, "employeeId", event.target.value)} /></td>
                    <td><input aria-label={`Candidate ${index + 1} email`} value={candidate.email} onChange={(event) => updateDraft(index, "email", event.target.value)} /></td>
                    <td><input aria-label={`Candidate ${index + 1} LOB`} value={candidate.lob} onChange={(event) => updateDraft(index, "lob", event.target.value)} /></td>
                    {submissionMode ? <SubmissionStatusCells candidate={candidate} statuses={submissionStatuses} /> : null}
                    <td><button type="button" className="candidate-remove-row" disabled={draftCandidates.length === 1} onClick={() => setDraftCandidates((current) => current.filter((_, candidateIndex) => candidateIndex !== index))} aria-label={`Remove candidate ${index + 1}`}>Remove</button></td>
                  </tr>
                ) : (
                  <tr key={candidate.id}>
                    <td><span className="candidate-avatar">{candidate.name.slice(0, 2).toUpperCase()}</span><strong>{candidate.name}</strong></td>
                    <td>{candidate.employeeId}</td>
                    <td>{candidate.email}</td>
                    <td><span className="lob-tag">{candidate.lob}</span></td>
                    {submissionMode ? <SubmissionStatusCells candidate={candidate} statuses={submissionStatuses} /> : null}
                  </tr>
                ))}
              </tbody>
            </table>
            {!editing && !visible.length ? <div className="table-empty">No candidates match your filters.</div> : null}
          </div>
        </>
      )}
    </section>
  );
}
