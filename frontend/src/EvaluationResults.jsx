import { useMemo, useState } from "react";

const number = (value, digits = 1) => {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed.toFixed(digits) : "0.0";
};

const csv = (rows) => {
  if (!rows.length) return "";
  const headers = [...rows.reduce((keys, row) => {
    Object.keys(row || {}).forEach((key) => keys.add(key));
    return keys;
  }, new Set())];
  const cell = (value) => {
    const raw = String(value ?? "");
    const safe = /^[=+\-@\t\r]/.test(raw) ? `'${raw}` : raw;
    return `"${safe.replaceAll('"', '""')}"`;
  };
  return [headers.map(cell).join(","), ...rows.map((row) => headers.map((key) => cell(row[key])).join(","))].join("\n");
};

const download = (rows, filename) => {
  const url = URL.createObjectURL(new Blob([csv(rows)], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
};

export default function EvaluationResults({ job }) {
  const [query, setQuery] = useState("");
  const [verdict, setVerdict] = useState("All");
  const [detailsVisible, setDetailsVisible] = useState(false);
  const summary = Array.isArray(job?.summary) ? job.summary : [];
  const details = Array.isArray(job?.details) ? job.details : [];
  const visible = useMemo(() => {
    const normalized = query.trim().toLocaleLowerCase();
    return summary.filter((row) => {
      const matchesQuery = !normalized || String(row.Candidate || "").toLocaleLowerCase().includes(normalized);
      const matchesVerdict = verdict === "All" || row["Final Verdict"] === verdict;
      return matchesQuery && matchesVerdict;
    });
  }, [query, summary, verdict]);

  if (!job || job.status !== "complete") return null;
  const passed = summary.filter((row) => row["Final Verdict"] === "Passed").length;
  const failed = summary.length - passed;
  const average = summary.length
    ? summary.reduce((total, row) => total + Number(row.Percentage || 0), 0) / summary.length
    : 0;
  const stamp = String(job.report_stamp || job.report_date || job.id || "report").replaceAll(/[^a-zA-Z0-9_-]/g, "_");

  return <section className="evaluation-results" aria-labelledby="evaluation-results-title">
    <div className="evaluation-results-summary">
      <div><p>EVALUATION REPORT</p><h3 id="evaluation-results-title">Latest results</h3></div>
      <span>{passed}/{summary.length} passed</span>
    </div>
    <div className="evaluation-results-metrics">
      <article><small>Total</small><strong>{summary.length}</strong></article>
      <article><small>Passed</small><strong>{passed}</strong></article>
      <article><small>Failed</small><strong>{failed}</strong></article>
      <article><small>Pass rate</small><strong>{summary.length ? Math.round((passed / summary.length) * 100) : 0}%</strong></article>
      <article><small>Average</small><strong>{number(average)}%</strong></article>
    </div>
    <div className="evaluation-results-toolbar">
      <label><span aria-hidden="true">⌕</span><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search candidate" /></label>
      <select value={verdict} onChange={(event) => setVerdict(event.target.value)} aria-label="Filter verdict">
        <option>All</option><option>Passed</option><option>Failed</option>
      </select>
      <button type="button" onClick={() => download(summary, `candidate_results_${stamp}.csv`)}>Export results</button>
    </div>
    {visible.length ? <div className="evaluation-results-table-wrap">
      <table>
        <thead><tr><th>Candidate</th><th>Score</th><th>Percentage</th><th>Verdict</th><th>Failure reasons</th></tr></thead>
        <tbody>{visible.map((row, index) => <tr key={`${row.Candidate || "candidate"}:${index}`}>
          <td><strong>{row.Candidate || "Unnamed candidate"}</strong></td>
          <td>{row.Score ?? "—"} / {row.Maximum ?? "—"}</td>
          <td>{number(row.Percentage)}%</td>
          <td><span className={`evaluation-result-verdict ${row["Final Verdict"] === "Passed" ? "is-passed" : "is-failed"}`}>{row["Final Verdict"] || "Unknown"}</span></td>
          <td title={row["Failure Reasons"] || ""}>{row["Failure Reasons"] || "—"}</td>
        </tr>)}</tbody>
      </table>
    </div> : <div className="evaluation-results-empty">No candidates match the current filters.</div>}
    <div className="evaluation-results-footer">
      <span>Showing {visible.length} of {summary.length} candidates</span>
      {details.length ? <button type="button" onClick={() => setDetailsVisible((value) => !value)}>{detailsVisible ? "Hide" : "Show"} test breakdown</button> : null}
    </div>
    {detailsVisible ? <div className="evaluation-details">
      <div className="evaluation-details-heading"><h4>Test breakdown</h4><button type="button" onClick={() => download(details, `candidate_details_${stamp}.csv`)}>Export details</button></div>
      <div className="evaluation-details-list">{details.slice(0, 100).map((row, index) => <article key={`${row.Candidate}:${row.Question}:${index}`}>
        <span className={row.Status === "Pass" ? "is-passed" : "is-failed"} aria-hidden="true" />
        <strong>{row.Candidate || "Candidate"}</strong>
        <p>{row.Question || "Unnamed check"}</p>
        <b>{number(row.Score)} / {number(row["Max Score"])}</b>
      </article>)}</div>
      {details.length > 100 ? <small>Showing the first 100 checks. Export details for the complete report.</small> : null}
    </div> : null}
  </section>;
}
