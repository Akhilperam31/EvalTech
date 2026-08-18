import { useEffect, useRef, useState } from "react";
import { evaluationApi, isAbortError } from "./api";
import EvaluationResults from "./EvaluationResults";

const supported = (file) => /\.(ipynb|py)$/i.test(file?.name || "");

export default function EvaluationWorkspace({ section, notify }) {
  const [candidates, setCandidates] = useState([]);
  const [job, setJob] = useState(null);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const inputRef = useRef(null);
  const requestEpoch = useRef(0);

  useEffect(() => {
    const controller = new AbortController();
    const epoch = ++requestEpoch.current;
    setCandidates([]);
    setJob(null);
    setError("");
    setLoading(true);
    const loadLatest = async () => {
      try {
        const jobs = await evaluationApi.listJobs(section.id, { limit: 1, signal: controller.signal });
        if (epoch !== requestEpoch.current) return;
        const latest = Array.isArray(jobs) ? jobs[0] : null;
        if (!latest) return;
        const fullJob = await evaluationApi.getJob(section.id, latest.id, { signal: controller.signal });
        if (epoch === requestEpoch.current) setJob(fullJob);
      } catch (reason) {
        if (epoch === requestEpoch.current && !isAbortError(reason)) {
          setError(reason.message || "Unable to load the latest evaluation.");
        }
      } finally {
        if (epoch === requestEpoch.current) setLoading(false);
      }
    };
    void loadLatest();
    return () => {
      ++requestEpoch.current;
      controller.abort();
    };
  }, [section.id]);

  useEffect(() => {
    if (!job?.id || job.status !== "running") return undefined;
    const controller = new AbortController();
    let active = true;
    let timer = null;
    const poll = async () => {
      try {
        const latest = await evaluationApi.getJob(section.id, job.id, { signal: controller.signal });
        if (!active) return;
        setJob(latest);
        if (latest.status === "running") timer = window.setTimeout(poll, 1000);
      } catch (reason) {
        if (!active || isAbortError(reason)) return;
        setError(reason.message || "Evaluation progress could not be refreshed.");
        timer = window.setTimeout(poll, 2500);
      }
    };
    timer = window.setTimeout(poll, 750);
    return () => {
      active = false;
      controller.abort();
      if (timer !== null) window.clearTimeout(timer);
    };
  }, [job?.id, job?.status, section.id]);

  const chooseCandidates = (event) => {
    const files = Array.from(event.target.files || []);
    const accepted = files.filter(supported);
    const unique = accepted.filter((file, index) =>
      accepted.findIndex((candidate) => candidate.name.toLocaleLowerCase() === file.name.toLocaleLowerCase()) === index
    );
    const limit = Number(section.settings?.max_candidates || 50);
    if (accepted.length !== files.length) {
      setError("Candidate files must be .ipynb or .py files.");
      setCandidates([]);
    } else if (unique.length !== accepted.length) {
      setError("Candidate filenames must be unique.");
      setCandidates([]);
    } else if (unique.length > limit) {
      setError(`This section allows a maximum of ${limit} candidates per run.`);
      setCandidates([]);
    } else {
      setError("");
      setCandidates(unique);
    }
  };

  const start = async () => {
    if (!candidates.length || submitting || job?.status === "running") return;
    const epoch = ++requestEpoch.current;
    setSubmitting(true);
    setError("");
    try {
      const created = await evaluationApi.createEvaluation(section.id, candidates);
      if (epoch !== requestEpoch.current) return;
      setJob(created);
      setCandidates([]);
      if (inputRef.current) inputRef.current.value = "";
      notify?.(`Evaluation started for ${section.name}`);
    } catch (reason) {
      if (epoch === requestEpoch.current && !isAbortError(reason)) {
        setError(reason.message || "Unable to start the evaluation.");
      }
    } finally {
      if (epoch === requestEpoch.current) setSubmitting(false);
    }
  };

  if (!section.configured) return <section className="evaluation-workspace is-unconfigured">
    <div className="evaluation-workspace-empty-icon" aria-hidden="true">NE</div>
    <h3>Configuration required</h3>
    <p>Add the reference solution, scoring rubric, and evaluation limits before running candidate notebooks.</p>
  </section>;

  const running = submitting || job?.status === "running";
  const progress = job?.total ? Math.round((Number(job.completed || 0) / Number(job.total)) * 100) : 0;
  return <section className="evaluation-workspace" aria-labelledby="new-evaluation-heading">
    <div className="evaluation-workspace-heading">
      <div><p>SECTION EVALUATION</p><h3 id="new-evaluation-heading">New Evaluation</h3><span>Upload candidate notebooks and run the active section configuration.</span></div>
      <span className="evaluation-workspace-revision">Revision {section.revision}</span>
    </div>
    <div className="evaluation-workspace-runner">
      <label className={`evaluation-workspace-upload ${error ? "has-error" : ""}`}>
        <input ref={inputRef} type="file" accept=".ipynb,.py" multiple disabled={running} onChange={chooseCandidates} />
        <span aria-hidden="true">HF</span>
        <strong>{candidates.length ? `${candidates.length} candidate file${candidates.length === 1 ? "" : "s"} selected` : "Choose candidate notebooks"}</strong>
        <small>.ipynb or .py · up to {section.settings?.max_candidates || 50} files</small>
      </label>
      <div className="evaluation-workspace-run-actions">
        <div>{candidates.slice(0, 4).map((file) => <span key={file.name} title={file.name}>{file.name}</span>)}{candidates.length > 4 ? <span>+{candidates.length - 4} more</span> : null}</div>
        <button type="button" disabled={!candidates.length || running} onClick={() => void start()}>{submitting ? "Starting…" : job?.status === "running" ? "Evaluation in progress" : "Start evaluation"}</button>
      </div>
    </div>
    {error ? <div className="evaluation-workspace-error" role="alert">{error}</div> : null}
    {loading ? <div className="evaluation-workspace-loading" role="status">Loading latest evaluation…</div> : null}
    {job?.status === "running" ? <div className="evaluation-workspace-progress" role="status">
      <div><strong>{job.current || "Preparing candidate execution"}</strong><span>{progress}%</span></div>
      <div><i style={{ width: `${progress}%` }} /></div>
      <small>{job.completed || 0} of {job.total || 0} candidates completed</small>
    </div> : null}
    {job?.status === "failed" ? <div className="evaluation-workspace-error" role="alert"><strong>Evaluation failed</strong><span>{job.error || "The grading job could not be completed."}</span></div> : null}
    {!loading && !job ? <div className="evaluation-workspace-no-results"><strong>No evaluation report yet</strong><p>Select candidate files to start the first run.</p></div> : null}
    <EvaluationResults job={job} />
  </section>;
}
