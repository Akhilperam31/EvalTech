import { useEffect, useRef, useState } from "react";
import { evaluationApi, isAbortError } from "./api";
import SubmittedCandidates from "./SubmittedCandidates";

const rubricRows = (section) => {
  const library = section?.rubric?.rubric_library;
  if (Array.isArray(library) && library.length) return library;
  return section?.rubric?.name ? [section.rubric] : [];
};

const criterionCount = (rubric) => (
  Array.isArray(rubric.hidden_tests)
    ? rubric.hidden_tests.length
    : Number(rubric.hidden_test_count || 0)
);

const reportKey = (row) => String(row?.Candidate || "")
  .trim()
  .replace(/\.(ipynb|py)$/i, "")
  .toLocaleLowerCase();

const mergeReports = (...collections) => {
  const seen = new Set();
  return collections.flat().filter((row) => {
    const key = reportKey(row);
    if (!key || seen.has(key)) return false;
    seen.add(key);
    return true;
  });
};

export default function EvaluationRubrics({ programId, section }) {
  const rubrics = rubricRows(section);
  const activeRubricId = section?.rubric?.active_rubric_id || "";
  const [targets, setTargets] = useState({});
  const [job, setJob] = useState(null);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [reevaluatingEmail, setReevaluatingEmail] = useState("");
  const [error, setError] = useState("");
  const [candidateReports, setCandidateReports] = useState([]);
  const requestEpoch = useRef(0);
  const rubricOptions = rubrics.map((rubric, index) => ({
    id: rubric.id || `rubric-${index}`,
    name: rubric.name || `Rubric ${index + 1}`,
  }));
  const selectedRubricId = rubricOptions.find((rubric) => rubric.id === activeRubricId)?.id || rubricOptions[0]?.id || "";
  const selectedTarget = targets[selectedRubricId] || { files: [] };
  const configuredFolderPath = String(section.settings?.folder_url_path || "").trim();
  const running = submitting || Boolean(reevaluatingEmail) || job?.status === "running";
  const targetReady = selectedTarget.files.length > 0 || Boolean(configuredFolderPath);

  useEffect(() => {
    const controller = new AbortController();
    const epoch = ++requestEpoch.current;
    setJob(null);
    setCandidateReports([]);
    setReevaluatingEmail("");
    setError("");
    setLoading(true);
    const loadLatest = async () => {
      try {
        const [jobs, reports] = await Promise.all([
          evaluationApi.listJobs(section.id, { limit: 1, signal: controller.signal }),
          evaluationApi.getCandidateReports(section.id, { signal: controller.signal }),
        ]);
        if (epoch !== requestEpoch.current) return;
        setCandidateReports(Array.isArray(reports) ? reports : []);
        const latest = Array.isArray(jobs) ? jobs[0] : null;
        if (!latest) return;
        const complete = await evaluationApi.getJob(section.id, latest.id, { signal: controller.signal });
        if (epoch === requestEpoch.current) setJob(complete);
      } catch (reason) {
        if (epoch === requestEpoch.current && !isAbortError(reason)) setError(reason.message || "Unable to load the latest evaluation.");
      } finally {
        if (epoch === requestEpoch.current) setLoading(false);
      }
    };
    void loadLatest();
    return () => { ++requestEpoch.current; controller.abort(); };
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
        if (latest.status === "complete") {
          setCandidateReports((current) => mergeReports(latest.summary || [], current));
        }
        if (latest.status === "running") timer = window.setTimeout(poll, 1000);
      } catch (reason) {
        if (!active || isAbortError(reason)) return;
        setError(reason.message || "Evaluation progress could not be refreshed.");
        timer = window.setTimeout(poll, 2500);
      }
    };
    timer = window.setTimeout(poll, 750);
    return () => { active = false; controller.abort(); if (timer !== null) window.clearTimeout(timer); };
  }, [job?.id, job?.status, section.id]);

  const chooseFiles = (files) => {
    const accepted = files.filter((file) => /\.ipynb$/i.test(file.name));
    const unique = accepted.filter((file, index) => accepted.findIndex((item) => item.name.toLocaleLowerCase() === file.name.toLocaleLowerCase()) === index);
    const limit = Number(section.settings?.max_candidates || 50);
    if (accepted.length !== files.length) {
      setError("Evaluation files must be .ipynb notebooks.");
      updateTarget(selectedRubricId, { files: [] });
    } else if (unique.length !== accepted.length) {
      setError("Evaluation filenames must be unique.");
      updateTarget(selectedRubricId, { files: [] });
    } else if (unique.length > limit) {
      setError(`This Subcontainer allows a maximum of ${limit} files per evaluation.`);
      updateTarget(selectedRubricId, { files: [] });
    } else {
      setError("");
      updateTarget(selectedRubricId, { files: unique });
    }
  };

  const submitEvaluation = async () => {
    if (!targetReady || running) return;
    const epoch = ++requestEpoch.current;
    setSubmitting(true);
    setError("");
    try {
      const created = selectedTarget.files.length
        ? await evaluationApi.createEvaluation(section.id, selectedTarget.files)
        : await evaluationApi.createTargetEvaluation(section.id, configuredFolderPath);
      if (epoch !== requestEpoch.current) return;
      setJob(created);
      if (created.status === "complete") {
        setCandidateReports((current) => mergeReports(created.summary || [], current));
      }
      updateTarget(selectedRubricId, { files: [] });
    } catch (reason) {
      if (epoch === requestEpoch.current && !isAbortError(reason)) setError(reason.message || "Unable to start the evaluation.");
    } finally {
      if (epoch === requestEpoch.current) setSubmitting(false);
    }
  };

  const reevaluateCandidate = async (email) => {
    if (!configuredFolderPath || running || reevaluatingEmail) return;
    const epoch = ++requestEpoch.current;
    setReevaluatingEmail(email);
    setError("");
    try {
      const created = await evaluationApi.reevaluateCandidate(section.id, email);
      if (epoch !== requestEpoch.current) return;
      setJob(created);
      if (created.status === "complete") {
        setCandidateReports((current) => mergeReports(created.summary || [], current));
      }
    } catch (reason) {
      if (epoch === requestEpoch.current && !isAbortError(reason)) {
        setError(reason.message || `Unable to re-evaluate ${email}.`);
      }
    } finally {
      if (epoch === requestEpoch.current) setReevaluatingEmail("");
    }
  };
  const updateTarget = (rubricId, change) => setTargets((current) => ({
    ...current,
    [rubricId]: {
      files: [],
      ...(current[rubricId] || {}),
      ...change,
    },
  }));

  return (
    <section className="main-evaluation-rubrics" aria-label={`Rubrics configured for ${section.name}`}>
      {rubrics.length ? <>
        <div className="main-evaluation-rubric-table">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Pass percentage</th>
                <th>Hands On file</th>
                <th>Dataset</th>
                <th>Criteria</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {rubrics.map((rubric, index) => {
                const id = rubric.id || `rubric-${index}`;
                const active = id === activeRubricId || (!activeRubricId && index === rubrics.length - 1);
                return (
                  <tr key={id}>
                    <td><strong>{rubric.name || `Rubric ${index + 1}`}</strong><small>{rubric.description || "No description"}</small></td>
                    <td>{rubric.pass_percentage ?? 70}%</td>
                    <td>{rubric.hands_on_file || "Not selected"}</td>
                    <td>{rubric.dataset || "None"}</td>
                    <td>{criterionCount(rubric)}</td>
                    <td><span className={active ? "is-active" : ""}>{active ? "Active" : "Available"}</span></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <section className="main-evaluation-target-panel" aria-labelledby="main-evaluation-target-title">
          <div>
            <h2 id="main-evaluation-target-title">Evaluation target</h2>
            <p>Upload notebooks, or submit without files to use the configured folder.</p>
          </div>
          <div className="main-evaluation-target-controls">
            <div className="main-evaluation-target">
              <label><input type="file" accept=".ipynb,application/x-ipynb+json" multiple disabled={running} onChange={(event) => chooseFiles(Array.from(event.target.files || []))} /><span>{selectedTarget.files.length ? `${selectedTarget.files.length} file${selectedTarget.files.length === 1 ? "" : "s"} selected` : configuredFolderPath ? "Choose notebooks (optional)" : "Choose notebooks"}</span></label>
            </div>
          </div>
          <button type="button" className="main-evaluation-target-submit" disabled={!targetReady || running} onClick={() => void submitEvaluation()}>{submitting ? "Starting…" : job?.status === "running" ? "Evaluating…" : "Submit"}</button>
        </section>
        {error ? <div className="evaluation-workspace-error" role="alert">{error}</div> : null}
        {loading ? <div className="evaluation-workspace-loading" role="status">Loading latest evaluation…</div> : null}
        {job?.status === "running" ? <div className="evaluation-workspace-progress" role="status"><div><strong>{job.current || "Preparing evaluation"}</strong><span>{job.total ? Math.round((Number(job.completed || 0) / Number(job.total)) * 100) : 0}%</span></div><div><i style={{ width: `${job.total ? Math.round((Number(job.completed || 0) / Number(job.total)) * 100) : 0}%` }} /></div><small>{job.completed || 0} of {job.total || 0} files completed</small></div> : null}
        {job?.status === "failed" ? <div className="evaluation-workspace-error" role="alert"><strong>Evaluation failed</strong><span>{job.error || "The evaluation could not be completed."}</span></div> : null}
        <SubmittedCandidates
          programId={programId}
          sectionId={section.id}
          reports={mergeReports(job?.status === "complete" ? job.summary || [] : [], candidateReports)}
          onReevaluate={reevaluateCandidate}
          reevaluatingEmail={reevaluatingEmail}
          evaluationRunning={running}
          canReevaluate={Boolean(configuredFolderPath)}
        />
      </> : (
        <div className="main-evaluation-rubric-empty">
          <strong>No rubrics configured</strong>
          <span>Create a rubric in the selected Subcontainer’s Eval Parameters.</span>
        </div>
      )}
    </section>
  );
}
