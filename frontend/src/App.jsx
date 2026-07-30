import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowUpDown,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Download,
  FileCheck2,
  FileText,
  FolderOpen,
  LoaderCircle,
  Search,
  Sparkles,
  Trash2,
  UploadCloud,
  Zap,
  XCircle,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { apiUrl } from "./api";

const toCsv = (rows) => {
  if (!rows.length) return "";
  const headers = Object.keys(rows[0]);
  const escape = (value) => `"${String(value ?? "").replaceAll('"', '""')}"`;
  return [headers.map(escape).join(","), ...rows.map((row) => headers.map((key) => escape(row[key])).join(","))].join("\n");
};

const downloadCsv = (rows, filename) => {
  const blob = new Blob([toCsv(rows)], { type: "text/csv;charset=utf-8" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = filename;
  link.click();
  URL.revokeObjectURL(link.href);
};

function UploadField({
  label,
  description,
  multiple = false,
  files,
  onChange,
  onClear,
  accept = ".ipynb",
  chooseLabel,
  hint,
}) {
  const inputRef = useRef(null);
  const [dragging, setDragging] = useState(false);
  const selectFiles = (selected) => {
    const accepted = Array.from(selected || []).filter((file) => {
      if (accept.includes("ipynb")) return file.name.endsWith(".ipynb");
      return file.name.endsWith(".yaml") || file.name.endsWith(".yml");
    });
    onChange(multiple ? accepted.slice(0, 50) : accepted.slice(0, 1));
  };
  return (
    <section className="upload-section">
      <div className="section-heading">
        <div>
          <h2>{label}</h2>
          <p>{description}</p>
        </div>
        {files.length > 0 && (
          <button className="icon-button" onClick={onClear} title={`Clear ${label.toLowerCase()}`}>
            <Trash2 size={17} />
          </button>
        )}
      </div>
      <button
        className={`drop-zone ${dragging ? "dragging" : ""}`}
        onClick={() => inputRef.current?.click()}
        onDragEnter={(event) => { event.preventDefault(); setDragging(true); }}
        onDragOver={(event) => event.preventDefault()}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          selectFiles(event.dataTransfer.files);
        }}
      >
        <span className="upload-icon"><UploadCloud size={23} /></span>
        <span>
          <strong>{chooseLabel || (multiple ? "Choose notebooks" : "Choose a notebook")}</strong>
          <small>{hint || `${accept} files only`}</small>
        </span>
        <FolderOpen size={18} />
      </button>
      <input
        ref={inputRef}
        type="file"
        accept={accept}
        multiple={multiple}
        hidden
        onChange={(event) => selectFiles(event.target.files)}
      />
      {files.length > 0 && (
        <div className="file-summary">
          <FileCheck2 size={17} />
          <span>{multiple ? `${files.length} files selected` : files[0].name}</span>
          <span className="file-size">{(files.reduce((sum, file) => sum + file.size, 0) / 1024 / 1024).toFixed(1)} MB</span>
        </div>
      )}
    </section>
  );
}

function App() {
  const [reference, setReference] = useState([]);
  const [candidates, setCandidates] = useState([]);
  const [rubricFiles, setRubricFiles] = useState([]);
  const [job, setJob] = useState(null);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [verdict, setVerdict] = useState("All verdicts");
  const [showDetails, setShowDetails] = useState(false);
  const [sort, setSort] = useState({ key: "Candidate", direction: "asc" });
  const [page, setPage] = useState(1);
  const pageSize = 15;

  useEffect(() => {
    if (!job?.id || ["complete", "failed"].includes(job.status)) return undefined;
    const timer = window.setInterval(async () => {
      try {
        const response = await fetch(apiUrl(`/api/jobs/${job.id}`));
        if (!response.ok) throw new Error("Could not read grading progress");
        setJob(await response.json());
      } catch (requestError) {
        setError(requestError.message);
      }
    }, 1200);
    return () => window.clearInterval(timer);
  }, [job?.id, job?.status]);

  const startGrading = async () => {
    if (!reference.length || !candidates.length || !rubricFiles.length) return;
    setError("");
    setJob(null);
    const form = new FormData();
    form.append("reference", reference[0]);
    candidates.forEach((file) => form.append("candidates", file));
    form.append("rubric", rubricFiles[0]);
    try {
      const response = await fetch(apiUrl("/api/grade"), { method: "POST", body: form });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail || "Could not start grading");
      setJob(payload);
    } catch (requestError) {
      setError(requestError.message);
    }
  };

  const filtered = useMemo(() => {
    const rows = job?.summary || [];
    return rows.filter((row) => {
      const matchesName = row.Candidate.toLowerCase().includes(query.toLowerCase());
      const matchesVerdict = verdict === "All verdicts" || row["Final Verdict"] === verdict;
      return matchesName && matchesVerdict;
    });
  }, [job?.summary, query, verdict]);

  const sorted = useMemo(() => [...filtered].sort((left, right) => {
    const a = left[sort.key];
    const b = right[sort.key];
    const result = typeof a === "number" ? a - b : String(a).localeCompare(String(b));
    return sort.direction === "asc" ? result : -result;
  }), [filtered, sort]);
  const totalPages = Math.max(1, Math.ceil(sorted.length / pageSize));
  const visibleRows = sorted.slice((page - 1) * pageSize, page * pageSize);

  useEffect(() => setPage(1), [query, verdict, job?.id]);

  const toggleSort = (key) => setSort((current) => ({
    key,
    direction: current.key === key && current.direction === "asc" ? "desc" : "asc",
  }));

  const passed = job?.summary?.filter((row) => row["Final Verdict"] === "Passed").length || 0;
  const failed = job?.summary?.filter((row) => row["Final Verdict"] === "Failed").length || 0;
  const averageScore = job?.summary?.length
    ? job.summary.reduce((sum, row) => sum + row.Percentage, 0) / job.summary.length
    : 0;
  const scoreBands = useMemo(() => {
    const bands = [
      { range: "0-49", min: 0, max: 49, candidates: 0 },
      { range: "50-69", min: 50, max: 69, candidates: 0 },
      { range: "70-84", min: 70, max: 84, candidates: 0 },
      { range: "85-100", min: 85, max: 100, candidates: 0 },
    ];
    (job?.summary || []).forEach((row) => {
      const band = bands.find((item) => row.Percentage >= item.min && row.Percentage <= item.max);
      if (band) band.candidates += 1;
    });
    return bands;
  }, [job?.summary]);
  const failurePatterns = useMemo(() => {
    const counts = {};
    (job?.details || []).filter((row) => row.Status !== "Pass").forEach((row) => {
      counts[row.Question] = (counts[row.Question] || 0) + 1;
    });
    return Object.entries(counts)
      .map(([name, count]) => ({ name, count }))
      .sort((a, b) => b.count - a.count)
      .slice(0, 6);
  }, [job?.details]);
  const outcomeData = [{ name: "Passed", value: passed }, { name: "Failed", value: failed }];
  const progress = job?.total ? Math.round((job.completed / job.total) * 100) : 0;
  const ready =
    reference.length === 1 &&
    candidates.length > 0 &&
    rubricFiles.length === 1 &&
    job?.status !== "running";

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand-mark"><FileText size={21} /></div>
        <div className="brand-copy"><strong>Notebook Grader</strong><span>Automated assessment workspace</span></div>
        <nav className="workflow-nav" aria-label="Grading workflow">
          <span className={reference.length ? "done" : "active"}><b>1</b> Setup</span>
          <i />
          <span className={job?.status === "running" ? "active" : job?.status === "complete" ? "done" : candidates.length ? "active" : ""}><b>2</b> Grade</span>
          <i />
          <span className={job?.status === "complete" ? "done" : job?.status === "running" ? "active" : ""}><b>3</b> Results</span>
        </nav>
        <div className="local-badge"><span /> Local processing</div>
      </header>

      <main>
        <div className={`page-title ${job?.status === "complete" ? "results-title" : ""}`}>
          <div>
            <p className="eyebrow"><Sparkles size={13} /> {job?.status === "complete" ? "Assessment analysis" : "Assessment run"}</p>
            <h1>{job?.status === "complete" ? "Candidate performance overview" : "Grade notebook submissions"}</h1>
            <p>{job?.status === "complete" ? "Batch-level results, failure patterns, and candidate outcomes in one workspace." : "Upload a reference, candidate notebooks, and a YAML rubric to run automated checks."}</p>
          </div>
          {job?.status === "complete" && (
            <div className="run-metadata">
              <div><span>Run date</span><strong>{job.report_date}</strong></div>
              <div><span>Rubric</span><strong>{job.rubric?.name || rubricFiles[0]?.name || "Custom rubric"}</strong></div>
            </div>
          )}
        </div>

        <div className="workspace-grid">
          <aside className="setup-panel">
            <div className="panel-label"><Zap size={13} /> Prepare batch</div>
            <UploadField
              label="Reference"
              description="Executed answer notebook"
              files={reference}
              onChange={(files) => setReference(files.slice(0, 1))}
              onClear={() => setReference([])}
            />
            <UploadField
              label="Candidates"
              description="Select up to 50 submissions"
              multiple
              files={candidates}
              onChange={setCandidates}
              onClear={() => setCandidates([])}
            />
            <UploadField
              label="Scoring rubric"
              description="Required. Upload the YAML rules for this use case."
              files={rubricFiles}
              onChange={(files) => setRubricFiles(files.slice(0, 1))}
              onClear={() => setRubricFiles([])}
              accept=".yaml,.yml,text/yaml,application/x-yaml"
              chooseLabel="Choose a YAML rubric"
              hint=".yaml / .yml only"
            />
            <div className="scoring-profile">
              <span>Active profile</span>
              <strong>{rubricFiles.length ? rubricFiles[0].name : "No rubric uploaded"}</strong>
              <small>{rubricFiles.length ? "Rules come from your uploaded YAML" : "Upload a .yaml file to enable grading"}</small>
            </div>            <button className="primary-button" disabled={!ready} onClick={startGrading}>
              {job?.status === "running" ? <LoaderCircle className="spin" size={18} /> : <CheckCircle2 size={18} />}
              {job?.status === "running" ? "Grading in progress" : `Grade ${candidates.length || ""} notebooks`}
            </button>
            <p className="privacy-note">Files stay on this machine. No LLM or paid API is used.</p>
          </aside>

          <section className="results-panel">
            {!job && !error && (
              <div className="empty-state">
                <div><FileCheck2 size={30} /></div>
                <h2>Results will appear here</h2>
                <p>Add notebooks and a YAML rubric, then start grading.</p>
              </div>
            )}
            {error && <div className="error-banner"><XCircle size={18} />{error}</div>}
            {job?.status === "running" && (
              <div className="progress-state">
                <div className="progress-heading">
                  <div>
                    <LoaderCircle className="spin" size={22} />
                    <span>
                      <strong>Running hidden tests</strong>
                      <small>{job.current || "Starting first candidate"}</small>
                    </span>
                  </div>
                  <b>{progress}%</b>
                </div>
                <div className="progress-track"><span style={{ width: `${progress}%` }} /></div>
                <p>{job.completed} of {job.total} notebooks completed</p>
              </div>
            )}
            {job?.status === "failed" && <div className="error-banner"><XCircle size={18} />{job.error || "The grading job failed"}</div>}
            {job?.status === "complete" && (
              <>
                <div className="completion-banner">
                  <span><CheckCircle2 size={20} /></span>
                  <div><strong>Batch grading complete</strong><small>{job.summary.length} notebooks processed locally on {job.report_date}</small></div>
                  <b>{passed}/{job.summary.length} passed</b>
                </div>
                {job.rubric && (
                  <p className="rubric-used">
                    Graded with <strong>{job.rubric.name}</strong>
                    {" "}· {job.rubric.hidden_test_count} hidden tests
                    {" "}· pass ≥ {job.rubric.pass_percentage}%
                  </p>
                )}
                <div className="metrics-row">
                  <div><span>Total</span><strong>{job.summary.length}</strong></div>
                  <div className="pass-metric"><span>Passed</span><strong>{passed}</strong></div>
                  <div className="fail-metric"><span>Failed</span><strong>{failed}</strong></div>
                  <div><span>Pass rate</span><strong>{job.summary.length ? Math.round((passed / job.summary.length) * 100) : 0}%</strong></div>
                  <div className="average-metric"><span>Average</span><strong>{averageScore.toFixed(1)}%</strong></div>
                </div>
                <div className="outcome-strip" aria-label={`${passed} passed and ${failed} failed`}>
                  <span className="outcome-pass" style={{ width: `${job.summary.length ? (passed / job.summary.length) * 100 : 0}%` }} />
                  <span className="outcome-fail" style={{ width: `${job.summary.length ? (failed / job.summary.length) * 100 : 0}%` }} />
                </div>
                <section className="analysis-grid" aria-label="Batch analysis">
                  <div className="analysis-block score-analysis">
                    <div className="analysis-heading"><div><span>Performance</span><h3>Score distribution</h3></div><small>Candidate count by score band</small></div>
                    <div className="chart-area">
                      <ResponsiveContainer width="100%" height="100%">
                        <BarChart data={scoreBands} margin={{ top: 8, right: 8, left: -24, bottom: 0 }}>
                          <CartesianGrid stroke="#edf0f4" vertical={false} />
                          <XAxis dataKey="range" axisLine={false} tickLine={false} tick={{ fontSize: 10, fill: "#77818d" }} />
                          <YAxis allowDecimals={false} axisLine={false} tickLine={false} tick={{ fontSize: 10, fill: "#77818d" }} />
                          <Tooltip cursor={{ fill: "#f5f2ff" }} contentStyle={{ border: "1px solid #ddd5f7", borderRadius: 5, fontSize: 11 }} />
                          <Bar dataKey="candidates" fill="#6438dc" radius={[3, 3, 0, 0]} />
                        </BarChart>
                      </ResponsiveContainer>
                    </div>
                  </div>
                  <div className="analysis-block outcome-analysis">
                    <div className="analysis-heading"><div><span>Outcome</span><h3>Verdict mix</h3></div></div>
                    <div className="donut-wrap">
                      <ResponsiveContainer width="100%" height="100%">
                        <PieChart>
                          <Pie data={outcomeData} dataKey="value" innerRadius={47} outerRadius={67} paddingAngle={3} stroke="none">
                            <Cell fill="#1677e8" /><Cell fill="#cf3ac6" />
                          </Pie>
                          <Tooltip contentStyle={{ border: "1px solid #ddd5f7", borderRadius: 5, fontSize: 11 }} />
                        </PieChart>
                      </ResponsiveContainer>
                      <div className="donut-center"><strong>{job.summary.length}</strong><span>Total</span></div>
                    </div>
                    <div className="chart-legend"><span><i className="legend-pass" />Passed <b>{passed}</b></span><span><i className="legend-fail" />Failed <b>{failed}</b></span></div>
                  </div>
                  <div className="analysis-block failure-analysis">
                    <div className="analysis-heading"><div><span>Diagnostics</span><h3>Common failure patterns</h3></div><small>Most frequently failed checks</small></div>
                    {failurePatterns.length ? (
                      <div className="failure-bars">
                        {failurePatterns.map((item) => (
                          <div key={item.name}><span title={item.name}>{item.name}</span><div><i style={{ width: `${(item.count / failurePatterns[0].count) * 100}%` }} /></div><b>{item.count}</b></div>
                        ))}
                      </div>
                    ) : <div className="no-failures"><CheckCircle2 size={20} /> No failed checks in this batch</div>}
                  </div>
                </section>
                <div className="results-toolbar">
                  <label className="search-control">
                    <Search size={17} />
                    <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search candidate" />
                  </label>
                  <label className="select-control">
                    <select value={verdict} onChange={(e) => setVerdict(e.target.value)}>
                      <option>All verdicts</option>
                      <option>Passed</option>
                      <option>Failed</option>
                    </select>
                    <ChevronDown size={16} />
                  </label>
                  <button
                    className="secondary-button"
                    onClick={() => downloadCsv(job.summary, `candidate_grading_results_${job.report_date}.csv`)}
                  >
                    <Download size={17} /> Export results
                  </button>
                </div>
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th><button className="sort-button" onClick={() => toggleSort("Candidate")}>Candidate <ArrowUpDown size={12} /></button></th>
                        <th><button className="sort-button" onClick={() => toggleSort("Score")}>Score <ArrowUpDown size={12} /></button></th>
                        <th><button className="sort-button" onClick={() => toggleSort("Percentage")}>Percentage <ArrowUpDown size={12} /></button></th>
                        <th><button className="sort-button" onClick={() => toggleSort("Final Verdict")}>Final verdict <ArrowUpDown size={12} /></button></th>
                        <th>Failure reasons</th>
                        <th>Error cells</th>
                      </tr>
                    </thead>
                    <tbody>
                      {visibleRows.map((row) => (
                        <tr key={row.Candidate}>
                          <td><FileText size={16} />{row.Candidate}</td>
                          <td>{row.Score} / {row.Maximum}</td>
                          <td><strong>{row.Percentage}%</strong></td>
                          <td>
                            <span className={`verdict ${row["Final Verdict"].toLowerCase()}`}>
                              {row["Final Verdict"] === "Passed" ? <CheckCircle2 size={15} /> : <XCircle size={15} />}
                              {row["Final Verdict"]}
                            </span>
                          </td>
                          <td className="reason-cell" title={row["Failure Reasons"]}>{row["Failure Reasons"] || "—"}</td>
                          <td className="error-cell" title={row["Error Cells"]}>{row["Error Cells"] || "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div className="table-footer">
                  <span>Showing {sorted.length ? (page - 1) * pageSize + 1 : 0}-{Math.min(page * pageSize, sorted.length)} of {sorted.length} candidates</span>
                  <div className="pagination">
                    <button className="page-button" disabled={page === 1} onClick={() => setPage((value) => value - 1)} title="Previous page"><ChevronLeft size={15} /></button>
                    <span>Page {page} of {totalPages}</span>
                    <button className="page-button" disabled={page === totalPages} onClick={() => setPage((value) => value + 1)} title="Next page"><ChevronRight size={15} /></button>
                  </div>
                  <button onClick={() => setShowDetails(!showDetails)}>
                    {showDetails ? "Hide" : "Show"} test breakdown
                  </button>
                </div>
                {showDetails && (
                  <div className="details-area">
                    <div className="details-heading">
                      <h3>Test breakdown</h3>
                      <button
                        className="secondary-button"
                        onClick={() => downloadCsv(job.details, `candidate_grading_details_${job.report_date}.csv`)}
                      >
                        <Download size={16} /> Export details
                      </button>
                    </div>
                    <div className="detail-list">
                      {job.details.slice(0, 100).map((row, index) => (
                        <div key={`${row.Candidate}-${row.Question}-${index}`}>
                          <span className={row.Status === "Pass" ? "dot-pass" : "dot-fail"} />
                          <strong>{row.Candidate}</strong>
                          <span>{row.Question}</span>
                          <b>{Number(row.Score).toFixed(1)} / {Number(row["Max Score"]).toFixed(1)}</b>
                        </div>
                      ))}
                    </div>
                    {job.details.length > 100 && (
                      <p className="detail-limit">Showing the first 100 checks. Export details for the full report.</p>
                    )}
                  </div>
                )}
              </>
            )}
          </section>
        </div>
      </main>
    </div>
  );
}

export default App;
