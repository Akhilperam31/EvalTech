import { StrictMode, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { evaluationApi, isAbortError } from "./api";
import EvaluationRubrics from "./EvaluationRubrics";
import ProgramCandidates from "./ProgramCandidates";
import ProgramsWorkspace from "./ProgramsWorkspace";
import "./styles.css";

const icons = {
  home: "M3 11 12 3l9 8M5 10v10h14V10M9 20v-6h6v6",
  catalog: "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z",
  build: "M12 3v18M3 12h18",
  work: "M4 7h16v13H4zM8 7V4h8v3M4 12h16",
  help: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Zm-2-12a2.5 2.5 0 1 1 3 2.4c-1 .4-1 1-1 1.6m0 3h.01",
  arrow: "m9 18 6-6-6-6",
  menu: "M4 7h16M4 12h16M4 17h16",
  close: "m6 6 12 12M18 6 6 18",
  file: "M6 3h8l4 4v14H6zM14 3v5h4M9 13h6M9 17h4",
  collapse: "m14 18-6-6 6-6",
};

const navigation = [
  ["Home", "home"],
  ["Programs", "catalog"],
  ["Submission Management", "work"],
  ["Evaluation", "build"],
  ["Help center", "help"],
];

const activities = [
  { title: "Customer Support Copilot", type: "Completed", updated: "12 min ago", progress: 100 },
  { title: "Invoice Intelligence", type: "In review", updated: "Yesterday", progress: 68 },
  { title: "Knowledge Search Assistant", type: "In review", updated: "Aug 14", progress: 42 },
];

const pageFromPath = () =>
  window.location.pathname.startsWith("/containers") ? "Programs" : "Home";

function Icon({ name, size = 22 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true">
      <path d={icons[name]} />
    </svg>
  );
}

function Sidebar({ active, select, open, close, collapsed, toggle }) {
  return (
    <>
      <button className={`scrim ${open ? "show" : ""}`} onClick={close} aria-label="Close menu" />
      <aside className={`sidebar ${open ? "open" : ""} ${collapsed ? "collapsed" : ""}`}>
        <div className="brand">
          <button onClick={() => select("Home")} aria-label="EvalTech home">
            <span className="brand-mark">HCL<span>Tech</span></span>
            <small>EVALTECH</small>
          </button>
          <button className="close" onClick={close} aria-label="Close navigation">
            <Icon name="close" />
          </button>
        </div>
        <button
          className="collapse-toggle"
          onClick={toggle}
          aria-label={collapsed ? "Expand navigation" : "Collapse navigation"}
          title={collapsed ? "Expand navigation" : "Collapse navigation"}
        >
          <Icon name="collapse" size={18} />
        </button>
        <nav aria-label="Primary navigation">
          {navigation.map(([label, icon]) => (
            <button
              key={label}
              data-tooltip={label}
              className={active === label ? "active" : ""}
              onClick={() => select(label)}
              aria-current={active === label ? "page" : undefined}
            >
              <Icon name={icon} />
              <span>{label}</span>
            </button>
          ))}
        </nav>
        <button className="profile" type="button">
          <span className="avatar">PA</span>
          <span><strong>Peram Akhil</strong><small>Workspace admin</small></span>
        </button>
      </aside>
    </>
  );
}

function Action({ icon, title, copy, onClick }) {
  return (
    <button className="action" onClick={onClick}>
      <span className="action-icon"><Icon name={icon} /></span>
      <span><strong>{title}</strong><small>{copy}</small></span>
      <Icon name="arrow" size={18} />
    </button>
  );
}

function CreateModal({ close, save }) {
  const [name, setName] = useState("");

  return (
    <div
      className="modal-layer"
      role="presentation"
      onMouseDown={(event) => event.target === event.currentTarget && close()}
    >
      <section className="modal" role="dialog" aria-modal="true" aria-labelledby="modal-title">
        <div className="modal-head">
          <div><p>NEW EVALUATION</p><h2 id="modal-title">Evaluate a use case</h2></div>
          <button onClick={close} aria-label="Close"><Icon name="close" /></button>
        </div>
        <label>
          Use case name
          <input
            autoFocus
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="e.g. Finance document assistant"
          />
        </label>
        <label>
          Evaluation framework
          <select defaultValue="">
            <option value="" disabled>Select a framework</option>
            <option>Business value and feasibility</option>
            <option>Responsible AI and risk</option>
            <option>Technical quality</option>
            <option>Full assessment</option>
          </select>
        </label>
        <div className="modal-actions">
          <button onClick={close}>Cancel</button>
          <button disabled={!name.trim()} onClick={() => save(name)}>Start evaluation</button>
        </div>
      </section>
    </div>
  );
}

function App() {
  const [active, setActive] = useState(pageFromPath);
  const [open, setOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(
    () => localStorage.getItem("evaltech-sidebar") === "collapsed",
  );
  const [modal, setModal] = useState(false);
  const [filter, setFilter] = useState("All");
  const [notice, setNotice] = useState("");
  const [submissionPrograms, setSubmissionPrograms] = useState([]);
  const [submissionProgramId, setSubmissionProgramId] = useState("");
  const [submissionProgramsLoading, setSubmissionProgramsLoading] = useState(false);
  const [submissionProgramsError, setSubmissionProgramsError] = useState("");
  const [submissionSections, setSubmissionSections] = useState([]);
  const [submissionSectionId, setSubmissionSectionId] = useState("");
  const [submissionSectionsLoading, setSubmissionSectionsLoading] = useState(false);
  const [submissionSectionsError, setSubmissionSectionsError] = useState("");
  const [submissionCheck, setSubmissionCheck] = useState(null);
  const [submissionChecking, setSubmissionChecking] = useState(false);
  const [submissionCheckError, setSubmissionCheckError] = useState("");
  const submissionCheckEpoch = useRef(0);
  const isSubmissionWorkspace = ["Submission Management", "Evaluation"].includes(active);

  useEffect(() => {
    localStorage.setItem("evaltech-sidebar", collapsed ? "collapsed" : "expanded");
  }, [collapsed]);

  useEffect(() => {
    const syncPageToPath = () => setActive(pageFromPath());
    window.addEventListener("popstate", syncPageToPath);
    return () => window.removeEventListener("popstate", syncPageToPath);
  }, []);

  useEffect(() => {
    if (!["Submission Management", "Evaluation"].includes(active)) return undefined;
    const controller = new AbortController();
    let current = true;
    setSubmissionProgramsLoading(true);
    setSubmissionProgramsError("");
    evaluationApi.listPrograms({ signal: controller.signal })
      .then((programs) => {
        if (!current) return;
        const loaded = Array.isArray(programs) ? programs : [];
        setSubmissionPrograms(loaded);
        setSubmissionProgramId((selected) => {
          if (loaded.some((program) => program.id === selected)) return selected;
          return (loaded.find((program) => program.is_default) || loaded[0])?.id || "";
        });
      })
      .catch((reason) => {
        if (current && !isAbortError(reason)) {
          setSubmissionProgramsError(reason.message || "Unable to load Containers.");
        }
      })
      .finally(() => current && setSubmissionProgramsLoading(false));
    return () => {
      current = false;
      controller.abort();
    };
  }, [active]);

  useEffect(() => {
    if (!["Submission Management", "Evaluation"].includes(active) || !submissionProgramId) {
      setSubmissionSections([]);
      setSubmissionSectionId("");
      setSubmissionCheck(null);
      setSubmissionCheckError("");
      setSubmissionChecking(false);
      submissionCheckEpoch.current += 1;
      setSubmissionSectionsError("");
      return undefined;
    }
    const controller = new AbortController();
    let current = true;
    setSubmissionSectionsLoading(true);
    setSubmissionSectionsError("");
    setSubmissionSections([]);
    setSubmissionSectionId("");
    setSubmissionCheck(null);
    setSubmissionCheckError("");
    setSubmissionChecking(false);
    submissionCheckEpoch.current += 1;
    evaluationApi.listSections(submissionProgramId, { signal: controller.signal })
      .then((sections) => {
        if (!current) return;
        const loaded = Array.isArray(sections) ? sections : [];
        setSubmissionSections(loaded);
        setSubmissionSectionId("");
      })
      .catch((reason) => {
        if (current && !isAbortError(reason)) {
          setSubmissionSectionsError(reason.message || "Unable to load Subcontainers.");
        }
      })
      .finally(() => current && setSubmissionSectionsLoading(false));
    return () => {
      current = false;
      controller.abort();
    };
  }, [active, submissionProgramId]);

  useEffect(() => {
    if (active !== "Submission Management" || !submissionProgramId || !submissionSectionId) {
      return undefined;
    }
    const controller = new AbortController();
    const epoch = ++submissionCheckEpoch.current;
    setSubmissionCheck(null);
    setSubmissionCheckError("");
    evaluationApi.getCandidateSubmissionStatus(
      submissionProgramId,
      submissionSectionId,
      { signal: controller.signal },
    )
      .then((status) => {
        if (epoch === submissionCheckEpoch.current && status?.checked_at) {
          setSubmissionCheck(status);
        }
      })
      .catch((reason) => {
        if (epoch === submissionCheckEpoch.current && !isAbortError(reason)) {
          setSubmissionCheckError(reason.message || "Unable to load the saved submission status.");
        }
      });
    return () => controller.abort();
  }, [active, submissionProgramId, submissionSectionId]);

  const notify = (message) => {
    setNotice(message);
    window.setTimeout(() => setNotice(""), 3200);
  };

  const showRootPage = () => {
    if (window.location.pathname !== "/") window.history.pushState({}, "", "/");
  };

  const requestNewEvaluation = () => {
    showRootPage();
    setActive("Evaluation");
    setOpen(false);
  };

  const select = (page) => {
    if (page === "Evaluation") {
      requestNewEvaluation();
      return;
    }
    if (page !== "Programs") showRootPage();
    setActive(page);
    setOpen(false);
  };

  const save = (name) => {
    setModal(false);
    notify(`Evaluation started for ${name}`);
    requestNewEvaluation();
  };

  const checkCandidateSubmissions = async () => {
    if (!submissionProgramId || !submissionSectionId || submissionChecking) return;
    const epoch = ++submissionCheckEpoch.current;
    const programId = submissionProgramId;
    const sectionId = submissionSectionId;
    setSubmissionChecking(true);
    setSubmissionCheckError("");
    try {
      const result = await evaluationApi.checkCandidateSubmissions(programId, sectionId);
      if (epoch === submissionCheckEpoch.current) setSubmissionCheck(result);
    } catch (reason) {
      if (epoch === submissionCheckEpoch.current) {
        setSubmissionCheckError(reason.message || "Unable to check candidate submissions.");
      }
    } finally {
      if (epoch === submissionCheckEpoch.current) setSubmissionChecking(false);
    }
  };

  const results = activities.filter(
    (item) => filter === "All" || item.type === filter,
  );
  const selectedEvaluationSection = submissionSections.find(
    (section) => section.id === submissionSectionId,
  );

  return (
    <div className={`shell ${collapsed ? "nav-collapsed" : ""}`}>
      <Sidebar
        active={active}
        select={select}
        open={open}
        close={() => setOpen(false)}
        collapsed={collapsed}
        toggle={() => setCollapsed((value) => !value)}
      />
      <main>
        <header className={active === "Home" ? "home-header" : active === "Programs" || isSubmissionWorkspace ? "programs-header" : ""}>
          <button className="menu" onClick={() => setOpen(true)} aria-label="Open navigation">
            <Icon name="menu" />
          </button>
          {active !== "Home" && (
            <>
              <div className={isSubmissionWorkspace ? "submission-heading" : ""}>
                {active !== "Programs" && !isSubmissionWorkspace && <p>EVALTECH <span>/ {active.toUpperCase()}</span></p>}
                <h1>{active}</h1>
                {isSubmissionWorkspace ? <label className="submission-container-selector">
                  <select
                    value={submissionProgramId}
                    onChange={(event) => setSubmissionProgramId(event.target.value)}
                    disabled={submissionProgramsLoading || !submissionPrograms.length}
                    aria-label="Select Container"
                  >
                    {!submissionPrograms.length ? <option value="">{submissionProgramsLoading ? "Loading Containers…" : "No Containers available"}</option> : null}
                    {submissionPrograms.map((program) => <option key={program.id} value={program.id}>{program.name}</option>)}
                  </select>
                </label> : null}
                {isSubmissionWorkspace ? <label className="submission-container-selector submission-subcontainer-selector">
                  <select
                    value={submissionSectionId}
                    onChange={(event) => {
                      setSubmissionSectionId(event.target.value);
                      setSubmissionCheck(null);
                      setSubmissionCheckError("");
                      setSubmissionChecking(false);
                      submissionCheckEpoch.current += 1;
                    }}
                    disabled={submissionSectionsLoading || !submissionSections.length}
                    aria-label="Select Subcontainer"
                  >
                    <option value="">{submissionSectionsLoading ? "Loading Subcontainers…" : submissionSections.length ? "Select Subcontainer" : "No Subcontainers available"}</option>
                    {submissionSections.map((section) => <option key={section.id} value={section.id}>{section.name}</option>)}
                  </select>
                </label> : null}
                {active === "Submission Management" ? <button
                  type="button"
                  className="submission-selection-submit"
                  disabled={!submissionSectionId || submissionSectionsLoading || submissionChecking}
                  onClick={() => void checkCandidateSubmissions()}
                >{submissionChecking ? "Checking…" : "Submit"}</button> : null}
              </div>
            </>
          )}
        </header>
        <div className={`content ${active === "Home" ? "home-content" : ""} ${active === "Programs" ? "program-content" : ""} ${isSubmissionWorkspace ? "submission-content" : ""} ${active === "Evaluation" ? "evaluation-content" : ""}`}>
          {active === "Programs" ? (
            <ProgramsWorkspace notify={notify} />
          ) : isSubmissionWorkspace ? (
            <section className="submission-management-page">
              {submissionProgramsError ? <div className="submission-page-state is-error" role="alert">{submissionProgramsError}</div> : null}
              {!submissionProgramsError && submissionSectionsError ? <div className="submission-section-error" role="alert">{submissionSectionsError}</div> : null}
              {active === "Submission Management" && !submissionProgramsError && submissionCheckError ? <div className="submission-section-error" role="alert">{submissionCheckError}</div> : null}
              {!submissionProgramsError && submissionProgramsLoading ? <div className="submission-page-state" role="status">Loading Containers…</div> : null}
              {!submissionProgramsError && !submissionProgramsLoading && !submissionProgramId ? <div className="submission-page-state">Create a Container to continue.</div> : null}
              {!submissionProgramsError && !submissionProgramsLoading && submissionProgramId && submissionSectionsLoading ? <div className="submission-page-state" role="status">Loading Subcontainers…</div> : null}
              {!submissionProgramsError && !submissionProgramsLoading && submissionProgramId && !submissionSectionsLoading && !submissionSectionsError && !submissionSectionId ? <div className="submission-page-state">{submissionSections.length ? `Select a Subcontainer to display ${active === "Evaluation" ? "its rubrics" : "the candidate list"}.` : "Create a Subcontainer to continue."}</div> : null}
              {!submissionProgramsError && !submissionProgramsLoading && submissionProgramId && !submissionSectionsLoading && !submissionSectionsError && submissionSectionId && active === "Submission Management" ? <ProgramCandidates key={`${submissionProgramId}:${submissionSectionId}`} programId={submissionProgramId} sectionId={submissionSectionId} submissionMode submissionCheck={submissionCheck} /> : null}
              {!submissionProgramsError && !submissionProgramsLoading && submissionProgramId && !submissionSectionsLoading && !submissionSectionsError && selectedEvaluationSection && active === "Evaluation" ? <EvaluationRubrics programId={submissionProgramId} section={selectedEvaluationSection} /> : null}
            </section>
          ) : (
            <>
              <section className="hero">
                <div className="hero-copy">
                  <h2>Evaluate AI use cases with confidence</h2>
                  <div>
                    Assess business value, technical feasibility, risk and responsible AI readiness
                    through a consistent enterprise framework.
                  </div>
                </div>
                <div className="actions">
                  <Action
                    icon="catalog"
                    title="View programs"
                    copy="Review submitted use cases and decisions"
                    onClick={() => select("Programs")}
                  />
                  <Action
                    icon="build"
                    title="Start an evaluation"
                    copy="Assess a new or existing AI use case"
                    onClick={() => setModal(true)}
                  />
                </div>
              </section>
              {active !== "Home" && (
                <>
                  <section className="metrics" aria-label="Evaluation overview">
                    <article><span>Total evaluations</span><strong>12</strong><small>+3 this month</small></article>
                    <article><span>Awaiting decision</span><strong>05</strong><small>2 assigned to you</small></article>
                    <article><span>Approved use cases</span><strong>08</strong><small>67% approval rate</small></article>
                  </section>
                  <section className="recent">
                    <div className="section-head">
                      <div><p>EVALUATION WORKSPACE</p><h2>Recent evaluations</h2></div>
                      <div className="filters">
                        {["All", "In review", "Completed"].map((item) => (
                          <button
                            key={item}
                            className={filter === item ? "selected" : ""}
                            onClick={() => setFilter(item)}
                          >
                            {item}
                          </button>
                        ))}
                      </div>
                    </div>
                    <div className="activity-list">
                      {results.map((item) => (
                        <button className="activity" key={item.title}>
                          <span className="file-icon"><Icon name="file" /></span>
                          <span className="activity-title"><strong>{item.title}</strong><small>Updated {item.updated}</small></span>
                          <span className={`badge ${item.type === "Completed" ? "published" : "draft"}`}>{item.type}</span>
                          <span className="progress"><i style={{ width: `${item.progress}%` }} /></span>
                          <Icon name="arrow" size={17} />
                        </button>
                      ))}
                      {results.length === 0 && <div className="no-results">No evaluations match your search and filter.</div>}
                    </div>
                  </section>
                </>
              )}
            </>
          )}
        </div>
        {active !== "Home" && <footer><span>HCLTech</span> EvalTech &nbsp;•&nbsp; Supercharging Progress</footer>}
        {modal && <CreateModal close={() => setModal(false)} save={save} />}
        {notice && <div className="toast" role="status"><i /> {notice}</div>}
      </main>
    </div>
  );
}

createRoot(document.getElementById("root")).render(
  <StrictMode><App /></StrictMode>,
);
