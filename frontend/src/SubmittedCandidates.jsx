import { useEffect, useState } from "react";

import { evaluationApi, isAbortError } from "./api";
import EvaluationReportDownloadDialog from "./EvaluationReportDownloadDialog";

const text = (value) => String(value ?? "").trim();

const reportEmail = (candidateName) => text(candidateName)
  .replace(/\.(ipynb|py)$/i, "")
  .toLocaleLowerCase();

const reportFields = [
  "Candidate",
  "Final Verdict",
  "Email Subject",
  "Email Body",
  "Error Cells",
  "Failed Items",
  "Failure Reasons",
  "Graded At",
  "Maximum",
  "Percentage",
  "Reference Solution",
  "Score",
];

const reportPercentage = (report) => {
  const percentage = Number(report?.Percentage);
  if (Number.isFinite(percentage)) return percentage;
  const score = Number(report?.Score);
  const maximum = Number(report?.Maximum);
  return Number.isFinite(score) && Number.isFinite(maximum) && maximum > 0
    ? (score / maximum) * 100
    : null;
};

const averageUseCasePercentage = (report) => {
  if (!report) return null;
  const useCases = Array.isArray(report["File Reports"]) && report["File Reports"].length
    ? report["File Reports"]
    : [report];
  const percentages = useCases.map(reportPercentage).filter(Number.isFinite);
  if (!percentages.length) return null;
  return Math.round((percentages.reduce((total, value) => total + value, 0) / percentages.length) * 100) / 100;
};

const statusWithPercentage = (report) => {
  if (!report) return "Pending (—)";
  const status = report["Final Verdict"] || "Pending";
  const percentage = averageUseCasePercentage(report);
  if (percentage === null) return `${status} (—)`;
  return `${status} (${Number.isInteger(percentage) ? percentage : percentage.toFixed(2)}%)`;
};

const reportDateTime = (report) => {
  if (!report) return "—";
  if (report["Graded At"]) return report["Graded At"];
  const fileReports = Array.isArray(report["File Reports"]) ? report["File Reports"] : [];
  return fileReports.find((item) => item?.["Graded At"])?.["Graded At"] || "—";
};

const reportComments = (report) => {
  if (!report) return "—";
  if (report.Comments) return report.Comments;
  if (report["Failure Reasons"]) return report["Failure Reasons"];
  return report["Final Verdict"] === "Passed" ? "No issues identified" : "No comments available";
};

const fileReports = (report) => (Array.isArray(report?.["File Reports"])
  && report["File Reports"].length ? report["File Reports"] : report ? [report] : []);

const testBreakContent = (report) => fileReports(report).map((fileReport, index) => {
  const heading = fileReport.Rubric || fileReport["Submission File"] || `Use case ${index + 1}`;
  const tests = Array.isArray(fileReport["Test Breakdown"])
    ? fileReport["Test Breakdown"]
    : [];
  return [heading, ...tests.map((test) => (
    `${test.Test || "Unnamed test"} | ${test.Type || "Rubric test"} | `
    + `${test.Status || "Unknown"} | ${test.Score ?? 0}/${test.Maximum ?? 0} | `
    + `${test.Details || "—"}`
  ))].join("\n");
}).join("\n\n");

const reportContent = (report) => fileReports(report).map((fileReport, index) => [
  fileReport.Rubric || `Use case ${index + 1}`,
  `Submission File: ${fileReport["Submission File"] || "—"}`,
  `Final Verdict: ${fileReport["Final Verdict"] || "Pending"}`,
  `Score: ${fileReport.Score ?? "—"}/${fileReport.Maximum ?? "—"}`,
  `Percentage: ${fileReport.Percentage ?? "—"}%`,
  `Failed Items: ${fileReport["Failed Items"] ?? "—"}`,
  `Failure Reasons: ${fileReport["Failure Reasons"] || "—"}`,
  `Reference Solution:\n${fileReport["Reference Solution"] || "—"}`,
].join("\n")).join("\n\n");

export default function SubmittedCandidates({
  programId,
  sectionId,
  reports = [],
  onReevaluate,
  reevaluatingEmail = "",
  evaluationRunning = false,
  canReevaluate = true,
}) {
  const [candidates, setCandidates] = useState([]);
  const [checked, setChecked] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [selectedReport, setSelectedReport] = useState(null);
  const [selectedBreakdown, setSelectedBreakdown] = useState(null);
  const [selectedEmail, setSelectedEmail] = useState(null);
  const [selectedComments, setSelectedComments] = useState(null);
  const [downloadDialogOpen, setDownloadDialogOpen] = useState(false);
  const reportsByEmail = new Map(
    reports.map((report) => [reportEmail(report?.Candidate), report]),
  );
  const visibleReports = selectedReport
    ? (Array.isArray(selectedReport["File Reports"]) && selectedReport["File Reports"].length
      ? selectedReport["File Reports"]
      : [selectedReport])
    : [];

  const exportRows = candidates.map((candidate) => {
    const report = reportsByEmail.get(candidate.email.toLocaleLowerCase());
    return {
      name: candidate.name,
      employee_id: candidate.employeeId,
      candidate_email: candidate.email,
      lob: candidate.lob,
      submitted: "Yes",
      evaluation_status: statusWithPercentage(report),
      evaluation_date_time: reportDateTime(report),
      comments: reportComments(report),
      test_break: testBreakContent(report),
      report: reportContent(report),
      reeval: canReevaluate ? "Available" : "Unavailable",
      email_content: report
        ? `Subject: ${report["Email Subject"] || "Evaluation report"}\n\n${report["Email Body"] || ""}`
        : "Pending",
    };
  });

  useEffect(() => {
    const controller = new AbortController();
    let current = true;
    setCandidates([]);
    setChecked(false);
    setLoading(true);
    setError("");
    setSelectedReport(null);
    setSelectedBreakdown(null);
    setSelectedEmail(null);
    setSelectedComments(null);
    setDownloadDialogOpen(false);
    Promise.all([
      evaluationApi.getCandidateRoster(programId, { signal: controller.signal }),
      evaluationApi.getCandidateSubmissionStatus(programId, sectionId, { signal: controller.signal }),
    ])
      .then(([roster, status]) => {
        if (!current) return;
        const submitted = new Map(
          (status?.results || [])
            .filter((result) => result?.submitted === true)
            .map((result) => [text(result.email).toLocaleLowerCase(), result]),
        );
        setChecked(Boolean(status?.checked_at));
        setCandidates((roster?.candidates || []).flatMap((candidate) => {
          const result = submitted.get(text(candidate.email).toLocaleLowerCase());
          return result ? [{
            name: text(candidate.name),
            employeeId: text(candidate.employee_id),
            email: text(candidate.email),
            lob: text(candidate.lob),
          }] : [];
        }));
      })
      .catch((reason) => {
        if (current && !isAbortError(reason)) {
          setError(reason.message || "Unable to load submitted candidates.");
        }
      })
      .finally(() => current && setLoading(false));
    return () => {
      current = false;
      controller.abort();
    };
  }, [programId, sectionId]);

  useEffect(() => {
    if (!selectedReport && !selectedBreakdown && !selectedEmail && !selectedComments && !downloadDialogOpen) return undefined;
    const closeOnEscape = (event) => {
      if (event.key === "Escape") {
        setSelectedReport(null);
        setSelectedBreakdown(null);
        setSelectedEmail(null);
        setSelectedComments(null);
        setDownloadDialogOpen(false);
      }
    };
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [selectedReport, selectedBreakdown, selectedEmail, selectedComments, downloadDialogOpen]);

  return (
    <section className="main-evaluation-candidates" aria-labelledby="submitted-candidates-title">
      <header>
        <div><h2 id="submitted-candidates-title">EVALUATION REPORT</h2></div>
        <button type="button" className="evaluation-report-download" disabled={loading || !candidates.length} onClick={() => setDownloadDialogOpen(true)}>Download report</button>
      </header>
      {loading ? <div className="main-evaluation-candidate-state" role="status">Loading submitted candidates…</div> : null}
      {!loading && error ? <div className="main-evaluation-candidate-state is-error" role="alert">{error}</div> : null}
      {!loading && !error && !candidates.length ? <div className="main-evaluation-candidate-state">{checked ? "No candidates have submitted for this Subcontainer." : "Check submissions in Submission Management to populate this list."}</div> : null}
      {!loading && !error && candidates.length ? (
        <div className="main-evaluation-candidate-table">
          <table>
            <thead><tr><th>Name</th><th>Employee ID</th><th>Email</th><th>LOB</th><th>Submitted</th><th>Evaluation Status</th><th>Evaluation Date Time</th><th>Comments</th><th>Test Break</th><th>Report</th><th>ReEval</th><th>Email</th></tr></thead>
            <tbody>{candidates.map((candidate) => {
              const report = reportsByEmail.get(candidate.email.toLocaleLowerCase());
              const evaluationStatus = report?.["Final Verdict"] || "Pending";
              const reevaluating = reevaluatingEmail.toLocaleLowerCase() === candidate.email.toLocaleLowerCase();
              return <tr key={candidate.email.toLocaleLowerCase()}><td><strong>{candidate.name}</strong></td><td>{candidate.employeeId}</td><td>{candidate.email}</td><td><span>{candidate.lob}</span></td><td><b>Yes</b></td><td><span className={`candidate-evaluation-status is-${evaluationStatus.toLocaleLowerCase()}`}>{statusWithPercentage(report)}</span></td><td className="candidate-evaluation-date">{reportDateTime(report)}</td><td className="candidate-evaluation-comments">{report ? <button type="button" className="candidate-comments-button" onClick={() => setSelectedComments({ candidate, report })}>View</button> : <em>Pending</em>}</td><td>{report ? <button type="button" onClick={() => setSelectedBreakdown(report)}>View</button> : <em>Pending</em>}</td><td>{report ? <button type="button" onClick={() => setSelectedReport(report)}>View</button> : <em>Pending</em>}</td><td><button type="button" className="candidate-reevaluate-button" disabled={!canReevaluate || evaluationRunning || Boolean(reevaluatingEmail)} onClick={() => onReevaluate?.(candidate.email)}>{reevaluating ? "Starting…" : "ReEval"}</button></td><td>{report ? <button type="button" className="candidate-email-button" onClick={() => setSelectedEmail({ candidate, report })}>View</button> : <em>Pending</em>}</td></tr>;
            })}</tbody>
          </table>
        </div>
      ) : null}
      <EvaluationReportDownloadDialog
        open={downloadDialogOpen}
        onClose={() => setDownloadDialogOpen(false)}
        programId={programId}
        sectionId={sectionId}
        rows={exportRows}
      />
      {selectedComments ? <div className="candidate-report-layer" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && setSelectedComments(null)}>
        <section className="candidate-report-dialog candidate-comments-dialog" role="dialog" aria-modal="true" aria-labelledby="candidate-comments-title">
          <header><div><small>COMMENTS</small><h2 id="candidate-comments-title">{selectedComments.candidate.name || selectedComments.candidate.email}</h2></div><button type="button" onClick={() => setSelectedComments(null)} aria-label="Close comments">×</button></header>
          <div className="candidate-comments-content">{reportComments(selectedComments.report)}</div>
          <footer><button type="button" onClick={() => setSelectedComments(null)}>Close</button></footer>
        </section>
      </div> : null}
      {selectedEmail ? <div className="candidate-report-layer" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && setSelectedEmail(null)}>
        <section className="candidate-report-dialog candidate-email-dialog" role="dialog" aria-modal="true" aria-labelledby="candidate-email-title">
          <header><div><small>EMAIL CONTENT</small><h2 id="candidate-email-title">{selectedEmail.candidate.name || selectedEmail.candidate.email}</h2></div><button type="button" onClick={() => setSelectedEmail(null)} aria-label="Close email content">×</button></header>
          <div className="candidate-email-content">
            <article><span>To</span><div>{selectedEmail.candidate.email}</div></article>
            <article><span>Subject</span><div>{selectedEmail.report["Email Subject"] || "Evaluation report"}</div></article>
            <article className="is-message"><span>Email content</span><div>{selectedEmail.report["Email Body"] || "Email content is unavailable."}</div></article>
          </div>
          <footer><button type="button" onClick={() => setSelectedEmail(null)}>Close</button></footer>
        </section>
      </div> : null}
      {selectedBreakdown ? <div className="candidate-report-layer" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && setSelectedBreakdown(null)}>
        <section className="candidate-report-dialog candidate-breakdown-dialog" role="dialog" aria-modal="true" aria-labelledby="candidate-breakdown-title">
          <header><div><small>TEST BREAKDOWN</small><h2 id="candidate-breakdown-title">{selectedBreakdown.Candidate || "Candidate"}</h2></div><button type="button" onClick={() => setSelectedBreakdown(null)} aria-label="Close test breakdown">×</button></header>
          <div className="candidate-breakdown-content">{(Array.isArray(selectedBreakdown["File Reports"]) && selectedBreakdown["File Reports"].length ? selectedBreakdown["File Reports"] : [selectedBreakdown]).map((fileReport, fileIndex) => <section className="candidate-breakdown-file" key={`${fileReport["Submission File"] || "report"}:${fileIndex}`}>
            <header><div><span>Use case {fileIndex + 1}</span><h3>{fileReport["Submission File"] || `Submission ${fileIndex + 1}`}</h3></div>{fileReport.Rubric ? <small>{fileReport.Rubric}</small> : null}</header>
            {Array.isArray(fileReport["Test Breakdown"]) && fileReport["Test Breakdown"].length ? <div className="candidate-breakdown-table"><table><thead><tr><th>Test</th><th>Type</th><th>Status</th><th>Score</th><th>Maximum</th><th>Details</th></tr></thead><tbody>{fileReport["Test Breakdown"].map((test, testIndex) => <tr key={`${test.Test || "test"}:${testIndex}`}><td><strong>{test.Test || "Unnamed test"}</strong></td><td>{test.Type || "Rubric test"}</td><td><span className={String(test.Status || "").toLocaleLowerCase() === "pass" ? "is-pass" : "is-fail"}>{test.Status || "Unknown"}</span></td><td>{test.Score ?? 0}</td><td>{test.Maximum ?? 0}</td><td>{test.Details || "—"}</td></tr>)}</tbody></table></div> : <div className="candidate-breakdown-empty">Test-level details are unavailable for this earlier report.</div>}
          </section>)}</div>
          <footer><button type="button" onClick={() => setSelectedBreakdown(null)}>Close</button></footer>
        </section>
      </div> : null}
      {selectedReport ? <div className="candidate-report-layer" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && setSelectedReport(null)}>
        <section className="candidate-report-dialog" role="dialog" aria-modal="true" aria-labelledby="candidate-report-title">
          <header><div><small>CANDIDATE REPORT</small><h2 id="candidate-report-title">{selectedReport.Candidate || "Candidate"}</h2></div><button type="button" onClick={() => setSelectedReport(null)} aria-label="Close candidate report">×</button></header>
          <div className="candidate-report-content has-multiple">{visibleReports.map((report, index) => <section className="candidate-file-report" key={`${report["Submission File"] || "report"}:${index}`}>
            <header><div><span>Report {index + 1}</span><h3>{report["Submission File"] || `Submission ${index + 1}`}</h3></div>{report.Rubric ? <small>{report.Rubric}</small> : null}</header>
            <div className="candidate-report-fields">{reportFields.map((field) => <article className={["Email Body", "Failure Reasons", "Reference Solution"].includes(field) ? "is-wide" : ""} key={field}><span>{field}</span><div>{report[field] === undefined || report[field] === null || report[field] === "" ? "—" : field === "Percentage" ? `${report[field]}%` : String(report[field])}</div></article>)}</div>
          </section>)}</div>
          <footer><button type="button" onClick={() => setSelectedReport(null)}>Close</button></footer>
        </section>
      </div> : null}
    </section>
  );
}
