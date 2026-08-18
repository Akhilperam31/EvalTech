import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { evaluationApi, isAbortError } from "./api";
import ProgramCandidates from "./ProgramCandidates";
import SectionConfiguration from "./SectionConfiguration";

const sectionFeatures = ["Info", "Data", "Hands on Files", "Eval Parameters"];

const routeFromLocation = () => {
  const child = window.location.pathname.match(/^\/containers\/([^/]+)\/subcontainers\/([^/]+)\/?$/);
  const parent = window.location.pathname.match(/^\/containers\/([^/]+)\/?$/);
  try {
    if (child) return { programId: decodeURIComponent(child[1]), sectionId: decodeURIComponent(child[2]) };
    if (parent) return { programId: decodeURIComponent(parent[1]), sectionId: "" };
  } catch {
    return null;
  }
  return null;
};

const programPath = (programId) => `/containers/${encodeURIComponent(programId)}`;
const sectionPath = (programId, sectionId) => `${programPath(programId)}/subcontainers/${encodeURIComponent(sectionId)}`;
const updatePath = (path, mode = "push") => {
  const current = `${window.location.pathname}${window.location.search}`;
  if (current === path) return;
  window.history[mode === "replace" ? "replaceState" : "pushState"]({}, "", path);
};

const storedRubricDefinition = (rubric, index) => ({
  id: rubric.id || `stored-rubric-${index + 1}`,
  name: rubric.name || `Rubric ${index + 1}`,
  description: rubric.description || "",
  passPercentage: String(rubric.pass_percentage ?? 70),
  timeoutSeconds: String(rubric.timeout_seconds ?? 120),
  graphEnabled: Boolean(rubric.graph_tests?.enabled),
  graphPoints: String(rubric.graph_tests?.max_points ?? 20),
  graphThreshold: String(rubric.graph_tests?.pass_threshold ?? 0.45),
  handsOnFile: rubric.hands_on_file || "",
  dataset: rubric.dataset || "",
  criteria: (rubric.hidden_tests || []).map((criterion, criterionIndex) => ({
    id: `${rubric.id || index}-criterion-${criterionIndex + 1}`,
    name: criterion.name || "",
    points: String(criterion.points ?? 0),
    expression: criterion.expression || "",
  })),
});

const emptyConfiguration = (section) => {
  const rubricDefinitions = Array.isArray(section?.rubric?.rubric_library)
    ? section.rubric.rubric_library.map(storedRubricDefinition)
    : [];
  return ({
  references: [],
  rubric: null,
  rubricDefinition: null,
  rubricDefinitions,
  activeRubricId: section?.rubric?.active_rubric_id || rubricDefinitions.at(-1)?.id || "",
  rubricEditorOpen: false,
  datasets: [],
  maxCandidates: String(section?.settings?.max_candidates || 50),
  workerCount: String(section?.settings?.worker_count || 2),
  folderUrlPath: String(section?.settings?.folder_url_path || ""),
  });
};

const identityDraft = (container) => ({
  name: container?.name || "",
  description: container?.description || "",
  isDefault: Boolean(container?.is_default),
});

function CreateProgramModal({ close, save }) {
  const [form, setForm] = useState({ name: "", description: "" });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const valid = form.name.trim() && form.description.trim();
  const submit = async (event) => {
    event.preventDefault();
    if (!valid || saving) return;
    setSaving(true); setError("");
    try { await save(form); } catch (reason) { setError(reason.message || "Unable to create the Program."); setSaving(false); }
  };
  return <div className="modal-layer" onMouseDown={(event) => event.target === event.currentTarget && !saving && close()}>
    <form className="modal program-create-modal" role="dialog" aria-modal="true" aria-labelledby="create-program-title" onSubmit={submit}>
      <div className="modal-head"><div><p>NEW PROGRAM</p><h2 id="create-program-title">Create a Program</h2></div><button type="button" disabled={saving} onClick={close} aria-label="Close">×</button></div>
      <label>Program name<input autoFocus maxLength="80" value={form.name} onChange={(event) => setForm((value) => ({ ...value, name: event.target.value }))} placeholder="Enter Program name" /></label>
      <label>Program description<textarea maxLength="500" value={form.description} onChange={(event) => setForm((value) => ({ ...value, description: event.target.value }))} placeholder="Describe the purpose of this Program" /></label>
      {error ? <div className="program-workspace-modal-error" role="alert">{error}</div> : null}
      <div className="modal-actions"><button type="button" disabled={saving} onClick={close}>Cancel</button><button type="submit" disabled={!valid || saving}>{saving ? "Saving…" : "Save Program"}</button></div>
    </form>
  </div>;
}

function CreateSectionModal({ close, save, programName }) {
  const [form, setForm] = useState({ name: "", description: "" });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const submit = async (event) => {
    event.preventDefault();
    if (!form.name.trim() || saving) return;
    setSaving(true); setError("");
    try { await save(form); } catch (reason) { setError(reason.message || "Unable to create the Section."); setSaving(false); }
  };
  return <div className="modal-layer" onMouseDown={(event) => event.target === event.currentTarget && !saving && close()}>
    <form className="modal program-create-modal" role="dialog" aria-modal="true" aria-labelledby="create-section-title" onSubmit={submit}>
      <div className="modal-head"><div><p>{programName}</p><h2 id="create-section-title">Create a Section</h2></div><button type="button" disabled={saving} onClick={close} aria-label="Close">×</button></div>
      <label>Section name<input autoFocus maxLength="80" value={form.name} onChange={(event) => setForm((value) => ({ ...value, name: event.target.value }))} placeholder="e.g. Week 2" /></label>
      <label>Section description<textarea maxLength="500" value={form.description} onChange={(event) => setForm((value) => ({ ...value, description: event.target.value }))} placeholder="Describe this Section" /></label>
      {error ? <div className="program-workspace-modal-error" role="alert">{error}</div> : null}
      <div className="modal-actions"><button type="button" disabled={saving} onClick={close}>Cancel</button><button type="submit" disabled={!form.name.trim() || saving}>{saving ? "Saving…" : "Save Section"}</button></div>
    </form>
  </div>;
}

function IdentityForm({ id, kind, draft, setDraft, submit }) {
  return <form id={id} className={`program-form ${kind === "Section" ? "subcontainer-form" : ""}`} onSubmit={(event) => { event.preventDefault(); void submit(); }}>
    <label>{kind} name<input required minLength="2" maxLength="80" value={draft.name} onChange={(event) => setDraft((value) => ({ ...value, name: event.target.value }))} /></label>
    <label>{kind} description<textarea maxLength="500" value={draft.description} onChange={(event) => setDraft((value) => ({ ...value, description: event.target.value }))} /></label>
    <label className="toggle-row"><span>Is this the default {kind}?</span><button type="button" role="switch" aria-checked={draft.isDefault} className={`switch ${draft.isDefault ? "on" : ""}`} onClick={() => setDraft((value) => ({ ...value, isDefault: !value.isDefault }))}><i /></button></label>
  </form>;
}

export default function ProgramsWorkspace({ notify }) {
  const initialRoute = useRef(routeFromLocation());
  const [programs, setPrograms] = useState([]);
  const [selectedProgramId, setSelectedProgramId] = useState(initialRoute.current?.programId || "");
  const [selectedProgram, setSelectedProgram] = useState(null);
  const [sections, setSections] = useState([]);
  const [selectedSectionId, setSelectedSectionId] = useState("");
  const [programView, setProgramView] = useState("candidates");
  const [feature, setFeature] = useState("Info");
  const [search, setSearch] = useState("");
  const [creatingProgram, setCreatingProgram] = useState(false);
  const [sectionProgramId, setSectionProgramId] = useState("");
  const [loadingPrograms, setLoadingPrograms] = useState(true);
  const [loadingProgram, setLoadingProgram] = useState(false);
  const [busyAction, setBusyAction] = useState("");
  const [workspaceError, setWorkspaceError] = useState("");
  const [programDraft, setProgramDraft] = useState(identityDraft(null));
  const [sectionDraft, setSectionDraft] = useState(identityDraft(null));
  const [configurationDraft, setConfigurationDraft] = useState(emptyConfiguration(null));
  const [configurationError, setConfigurationError] = useState("");
  const [publishing, setPublishing] = useState(false);
  const [removingDataset, setRemovingDataset] = useState("");
  const [removingReference, setRemovingReference] = useState("");
  const [removingRubric, setRemovingRubric] = useState("");
  const [uploadingDatasets, setUploadingDatasets] = useState(false);
  const selectedProgramRef = useRef(selectedProgramId);
  const selectedSectionRef = useRef(selectedSectionId);
  const sectionsRef = useRef(sections);
  const pendingSectionRef = useRef(initialRoute.current?.sectionId || "");
  const programsEpoch = useRef(0);
  const programEpoch = useRef(0);
  const mutationEpoch = useRef(0);

  const currentSection = sections.find((item) => item.id === selectedSectionId) || null;
  const visiblePrograms = useMemo(() => {
    const query = search.trim().toLocaleLowerCase();
    return query ? programs.filter((program) => `${program.name} ${program.description || ""}`.toLocaleLowerCase().includes(query)) : programs;
  }, [programs, search]);

  useEffect(() => { selectedProgramRef.current = selectedProgramId; }, [selectedProgramId]);
  useEffect(() => { selectedSectionRef.current = selectedSectionId; }, [selectedSectionId]);
  useEffect(() => { sectionsRef.current = sections; }, [sections]);
  useEffect(() => { setProgramDraft(identityDraft(selectedProgram)); }, [selectedProgram]);
  useEffect(() => {
    setSectionDraft(identityDraft(currentSection));
    setConfigurationDraft(emptyConfiguration(currentSection));
    setConfigurationError("");
  }, [currentSection?.id, currentSection?.revision]);

  const chooseParentView = useCallback((view, historyMode = "push") => {
    const programId = selectedProgramRef.current;
    if (!programId) return;
    selectedSectionRef.current = "";
    setSelectedSectionId("");
    setProgramView(view);
    setFeature("Info");
    updatePath(programPath(programId), historyMode);
  }, []);

  const chooseSection = useCallback((sectionId, nextFeature = "Info", historyMode = "push") => {
    const programId = selectedProgramRef.current;
    if (!programId || !sectionId) return;
    selectedSectionRef.current = sectionId;
    setSelectedSectionId(sectionId);
    setFeature(nextFeature);
    setConfigurationError("");
    updatePath(sectionPath(programId, sectionId), historyMode);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const epoch = ++programsEpoch.current;
    const load = async () => {
      setLoadingPrograms(true); setWorkspaceError("");
      try {
        const result = await evaluationApi.listPrograms({ signal: controller.signal });
        if (epoch !== programsEpoch.current) return;
        const loaded = Array.isArray(result) ? result : [];
        setPrograms(loaded);
        if (!loaded.length) {
          selectedProgramRef.current = "";
          selectedSectionRef.current = "";
          sectionsRef.current = [];
          setSelectedProgramId(""); setSelectedProgram(null); setSections([]);
          return;
        }
        const route = routeFromLocation();
        const requested = route?.programId;
        const selected = loaded.find((item) => item.id === requested) || loaded.find((item) => item.is_default) || loaded[0];
        pendingSectionRef.current = selected.id === requested ? route?.sectionId || "" : "";
        selectedProgramRef.current = selected.id;
        setSelectedProgramId(selected.id);
        if (!requested || requested !== selected.id) updatePath(programPath(selected.id), "replace");
      } catch (reason) {
        if (epoch === programsEpoch.current && !isAbortError(reason)) setWorkspaceError(reason.message || "Unable to load Programs.");
      } finally {
        if (epoch === programsEpoch.current) setLoadingPrograms(false);
      }
    };
    void load();
    return () => { ++programsEpoch.current; controller.abort(); };
  }, []);

  useEffect(() => {
    if (!selectedProgramId) return undefined;
    const controller = new AbortController();
    const epoch = ++programEpoch.current;
    setLoadingProgram(true); setWorkspaceError("");
    setSelectedProgram(programs.find((item) => item.id === selectedProgramId) || null);
    sectionsRef.current = [];
    selectedSectionRef.current = "";
    setSections([]); setSelectedSectionId("");
    const load = async () => {
      try {
        const [program, children] = await Promise.all([
          evaluationApi.getContainer(selectedProgramId, { signal: controller.signal }),
          evaluationApi.listSections(selectedProgramId, { signal: controller.signal }),
        ]);
        if (epoch !== programEpoch.current || selectedProgramId !== selectedProgramRef.current) return;
        const loadedSections = Array.isArray(children) ? children : [];
        setSelectedProgram(program);
        setPrograms((current) => current.map((item) => item.id === program.id ? program : item));
        setSections(loadedSections);
        sectionsRef.current = loadedSections;
        const requested = pendingSectionRef.current;
        pendingSectionRef.current = "";
        if (requested && loadedSections.some((item) => item.id === requested)) {
          selectedSectionRef.current = requested;
          setSelectedSectionId(requested); setFeature("Info");
        } else {
          selectedSectionRef.current = "";
          setSelectedSectionId(""); setProgramView("candidates");
        }
      } catch (reason) {
        if (epoch === programEpoch.current && !isAbortError(reason)) setWorkspaceError(reason.message || "Unable to open this Program.");
      } finally {
        if (epoch === programEpoch.current) setLoadingProgram(false);
      }
    };
    void load();
    return () => { ++programEpoch.current; controller.abort(); };
  }, [selectedProgramId]); // Programs are intentionally excluded to avoid refetching after list metadata refreshes.

  useEffect(() => {
    const popstate = () => {
      const route = routeFromLocation();
      if (!route) {
        selectedProgramRef.current = "";
        selectedSectionRef.current = "";
        sectionsRef.current = [];
        setSelectedProgramId(""); setSelectedProgram(null); setSections([]);
        return;
      }
      pendingSectionRef.current = route.sectionId;
      if (route.programId !== selectedProgramRef.current) {
        selectedProgramRef.current = route.programId;
        selectedSectionRef.current = route.sectionId;
        setSelectedProgramId(route.programId);
      } else if (route.sectionId && sectionsRef.current.some((item) => item.id === route.sectionId)) {
        selectedSectionRef.current = route.sectionId;
        setSelectedSectionId(route.sectionId); setFeature("Info");
      } else {
        selectedSectionRef.current = "";
        setSelectedSectionId(""); setProgramView("candidates");
      }
    };
    window.addEventListener("popstate", popstate);
    return () => window.removeEventListener("popstate", popstate);
  }, []);

  const selectProgram = (programId) => {
    if (programId === selectedProgramRef.current) { chooseParentView("candidates"); return; }
    pendingSectionRef.current = "";
    selectedProgramRef.current = programId;
    selectedSectionRef.current = "";
    sectionsRef.current = [];
    setSelectedProgramId(programId);
    setSelectedSectionId(""); setProgramView("candidates"); setFeature("Info");
    updatePath(programPath(programId));
  };

  const createProgram = async (form) => {
    const created = await evaluationApi.createProgram(form);
    setPrograms((current) => [created, ...current.filter((item) => item.id !== created.id)]);
    pendingSectionRef.current = "";
    setCreatingProgram(false);
    selectedProgramRef.current = created.id;
    selectedSectionRef.current = "";
    setSelectedProgramId(created.id);
    setProgramView("candidates");
    updatePath(programPath(created.id));
    notify?.(`${created.name} created`);
  };

  const createSection = async (form) => {
    const programId = sectionProgramId;
    const created = await evaluationApi.createSection(programId, form);
    setSectionProgramId("");
    notify?.(`${created.name} created`);
    if (programId === selectedProgramRef.current) {
      const nextSections = [...sectionsRef.current, created];
      sectionsRef.current = nextSections;
      setSections(nextSections);
      chooseSection(created.id, "Info");
    } else {
      pendingSectionRef.current = created.id;
      selectedProgramRef.current = programId;
      selectedSectionRef.current = created.id;
      setSelectedProgramId(programId);
      updatePath(sectionPath(programId, created.id));
    }
  };

  const updateIdentity = async (target, draft, kind) => {
    if (!target || !draft.name.trim() || busyAction) return;
    const scopeProgramId = selectedProgramRef.current;
    const epoch = ++mutationEpoch.current;
    setBusyAction(`update-${target.id}`); setWorkspaceError("");
    try {
      const updated = await evaluationApi.updateContainer(target.id, draft);
      if (epoch !== mutationEpoch.current) return;
      if (kind === "Program") {
        const refreshed = await evaluationApi.listPrograms();
        if (epoch !== mutationEpoch.current) return;
        setPrograms(Array.isArray(refreshed) ? refreshed : []);
        if (target.id === selectedProgramRef.current) setSelectedProgram(updated);
      } else {
        const refreshed = await evaluationApi.listSections(scopeProgramId);
        if (epoch !== mutationEpoch.current) return;
        if (scopeProgramId === selectedProgramRef.current) {
          const nextSections = Array.isArray(refreshed) ? refreshed : [];
          sectionsRef.current = nextSections;
          setSections(nextSections);
        }
      }
      notify?.(`${kind} changes saved successfully`);
    } catch (reason) {
      if (epoch === mutationEpoch.current && !isAbortError(reason)) {
        setWorkspaceError(reason.message || `Unable to update the ${kind}.`);
      }
    } finally {
      if (epoch === mutationEpoch.current) setBusyAction("");
    }
  };

  const deleteProgram = async () => {
    const program = selectedProgram;
    if (!program || busyAction || !window.confirm(`Delete Program “${program.name}” and all of its Sections and evaluation results? This cannot be undone.`)) return;
    const epoch = ++mutationEpoch.current;
    setBusyAction(`delete-${program.id}`); setWorkspaceError("");
    try {
      await evaluationApi.deleteContainer(program.id);
      if (epoch !== mutationEpoch.current) return;
      const remaining = programs.filter((item) => item.id !== program.id);
      setPrograms(remaining);
      if (selectedProgramRef.current !== program.id) {
        notify?.(`${program.name} deleted`);
        return;
      }
      sectionsRef.current = [];
      selectedSectionRef.current = "";
      setSections([]); setSelectedProgram(null);
      const next = remaining.find((item) => item.is_default) || remaining[0];
      if (next) {
        selectedProgramRef.current = next.id;
        setSelectedProgramId(next.id);
        updatePath(programPath(next.id), "replace");
      } else {
        selectedProgramRef.current = "";
        setSelectedProgramId("");
        updatePath("/", "replace");
      }
      notify?.(`${program.name} deleted`);
    } catch (reason) {
      if (epoch === mutationEpoch.current && !isAbortError(reason)) setWorkspaceError(reason.message || "Unable to delete the Program.");
    } finally {
      if (epoch === mutationEpoch.current) setBusyAction("");
    }
  };

  const deleteSection = async () => {
    const section = currentSection;
    const programId = selectedProgramRef.current;
    if (!section || busyAction || !window.confirm(`Delete Section “${section.name}” and all evaluation results? This cannot be undone.`)) return;
    const epoch = ++mutationEpoch.current;
    setBusyAction(`delete-${section.id}`); setWorkspaceError("");
    try {
      await evaluationApi.deleteContainer(section.id);
      if (epoch !== mutationEpoch.current) return;
      if (programId !== selectedProgramRef.current) {
        notify?.(`${section.name} deleted`);
        return;
      }
      const remaining = sectionsRef.current.filter((item) => item.id !== section.id);
      sectionsRef.current = remaining;
      selectedSectionRef.current = "";
      setSections(remaining);
      setSelectedSectionId(""); setProgramView("info");
      updatePath(programPath(programId), "replace");
      notify?.(`${section.name} deleted`);
    } catch (reason) {
      if (epoch === mutationEpoch.current && !isAbortError(reason)) setWorkspaceError(reason.message || "Unable to delete the Section.");
    } finally {
      if (epoch === mutationEpoch.current) setBusyAction("");
    }
  };

  const publishConfiguration = async () => {
    const sectionId = selectedSectionRef.current;
    const programId = selectedProgramRef.current;
    if (!sectionId || publishing) return;
    const activeSection = sectionsRef.current.find((item) => item.id === sectionId);
    if ((!activeSection?.configured && !configurationDraft.references.length) || configurationDraft.references.some((file) => !/\.(ipynb|py)$/i.test(file.name))) { setConfigurationError("Choose at least one .ipynb or .py reference solution in Hands on Files."); return; }
    if ((!activeSection?.configured && !configurationDraft.rubric) || (configurationDraft.rubric && !/\.(yaml|yml)$/i.test(configurationDraft.rubric.name))) { setConfigurationError("Create a valid scoring rubric."); return; }
    const maxCandidates = Number(configurationDraft.maxCandidates);
    const workerCount = Number(configurationDraft.workerCount);
    if (!Number.isInteger(maxCandidates) || maxCandidates < 1 || maxCandidates > 50) { setConfigurationError("Candidate limit must be between 1 and 50."); return; }
    if (!Number.isInteger(workerCount) || workerCount < 1 || workerCount > 8) { setConfigurationError("Worker count must be between 1 and 8."); return; }
    const epoch = ++mutationEpoch.current;
    setPublishing(true); setConfigurationError("");
    try {
      const updated = await evaluationApi.configureSection(sectionId, { ...configurationDraft, maxCandidates, workerCount });
      if (epoch !== mutationEpoch.current || sectionId !== selectedSectionRef.current || programId !== selectedProgramRef.current) return;
      const nextSections = sectionsRef.current.map((item) => item.id === updated.id ? updated : item);
      sectionsRef.current = nextSections;
      setSections(nextSections);
      setConfigurationDraft(emptyConfiguration(updated));
      setFeature("Eval Parameters");
      notify?.(`${updated.name} configuration saved`);
    } catch (reason) {
      if (epoch === mutationEpoch.current && !isAbortError(reason)) setConfigurationError(reason.message || "Unable to publish the configuration.");
    } finally {
      if (epoch === mutationEpoch.current) setPublishing(false);
    }
  };

  const deleteActiveDataset = async (filename) => {
    const sectionId = selectedSectionRef.current;
    const programId = selectedProgramRef.current;
    if (!sectionId || removingDataset || !window.confirm(`Delete dataset “${filename}”?`)) return;
    const epoch = ++mutationEpoch.current;
    setRemovingDataset(filename);
    setConfigurationError("");
    try {
      const updated = await evaluationApi.deleteDataset(sectionId, filename);
      if (epoch !== mutationEpoch.current || sectionId !== selectedSectionRef.current || programId !== selectedProgramRef.current) return;
      const nextSections = sectionsRef.current.map((item) => item.id === updated.id ? updated : item);
      sectionsRef.current = nextSections;
      setSections(nextSections);
      notify?.(`${filename} deleted`);
    } catch (reason) {
      if (epoch === mutationEpoch.current && !isAbortError(reason)) setConfigurationError(reason.message || "Unable to delete the dataset.");
    } finally {
      if (epoch === mutationEpoch.current) setRemovingDataset("");
    }
  };

  const deleteActiveReference = async (filename) => {
    const sectionId = selectedSectionRef.current;
    const programId = selectedProgramRef.current;
    if (!sectionId || removingReference || !window.confirm(`Delete Hands On file “${filename}”?`)) return;
    const epoch = ++mutationEpoch.current;
    setRemovingReference(filename);
    setConfigurationError("");
    try {
      const updated = await evaluationApi.deleteReference(sectionId, filename);
      if (epoch !== mutationEpoch.current || sectionId !== selectedSectionRef.current || programId !== selectedProgramRef.current) return;
      const nextSections = sectionsRef.current.map((item) => item.id === updated.id ? updated : item);
      sectionsRef.current = nextSections;
      setSections(nextSections);
      setConfigurationDraft(emptyConfiguration(updated));
      notify?.(`${filename} deleted`);
    } catch (reason) {
      if (epoch === mutationEpoch.current && !isAbortError(reason)) setConfigurationError(reason.message || "Unable to delete the Hands On file.");
    } finally {
      if (epoch === mutationEpoch.current) setRemovingReference("");
    }
  };

  const deleteActiveRubric = async (rubricId, rubricName) => {
    const sectionId = selectedSectionRef.current;
    const programId = selectedProgramRef.current;
    if (!sectionId || removingRubric) return;
    const epoch = ++mutationEpoch.current;
    setRemovingRubric(rubricId);
    setConfigurationError("");
    try {
      const updated = await evaluationApi.deleteRubric(sectionId, rubricId);
      if (epoch !== mutationEpoch.current || sectionId !== selectedSectionRef.current || programId !== selectedProgramRef.current) return;
      const nextSections = sectionsRef.current.map((item) => item.id === updated.id ? updated : item);
      sectionsRef.current = nextSections;
      setSections(nextSections);
      setConfigurationDraft(emptyConfiguration(updated));
      notify?.(`${rubricName || "Rubric"} deleted`);
    } catch (reason) {
      if (epoch === mutationEpoch.current && !isAbortError(reason)) setConfigurationError(reason.message || "Unable to delete the rubric.");
    } finally {
      if (epoch === mutationEpoch.current) setRemovingRubric("");
    }
  };

  const uploadActiveDatasets = async (files) => {
    const sectionId = selectedSectionRef.current;
    const programId = selectedProgramRef.current;
    if (!sectionId || uploadingDatasets || !files.length) return;
    const epoch = ++mutationEpoch.current;
    setUploadingDatasets(true);
    setConfigurationError("");
    try {
      const updated = await evaluationApi.uploadDatasets(sectionId, files);
      if (epoch !== mutationEpoch.current || sectionId !== selectedSectionRef.current || programId !== selectedProgramRef.current) return;
      const nextSections = sectionsRef.current.map((item) => item.id === updated.id ? updated : item);
      sectionsRef.current = nextSections;
      setSections(nextSections);
      notify?.(`${files.length} dataset${files.length === 1 ? "" : "s"} published`);
    } catch (reason) {
      if (epoch === mutationEpoch.current && !isAbortError(reason)) setConfigurationError(reason.message || "Unable to publish the datasets.");
    } finally {
      if (epoch === mutationEpoch.current) setUploadingDatasets(false);
    }
  };

  const detailTitle = currentSection ? feature : programView === "info" ? "Program Info" : "Candidates List";
  const identitySelected = (!currentSection && programView === "info") || (currentSection && feature === "Info");
  const identityBusy = Boolean(busyAction);

  return <>
    <section className="programs-page programs-only">
      <aside className="program-browser">
        <div className="program-browser-head"><h2>Programs</h2><button onClick={() => setCreatingProgram(true)} title="Create Program" aria-label="Create Program">+</button><button onClick={() => notify?.("Create a Program, add Sections, publish configuration, and run evaluations.")} aria-label="Program help">?</button></div>
        <label className="program-search"><span aria-hidden="true">⌕</span><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search a Program" /></label>
        <div className="program-list" aria-busy={loadingPrograms}>
          {loadingPrograms ? <div className="program-workspace-list-state">Loading Programs…</div> : null}
          {!loadingPrograms && !visiblePrograms.length ? <div className="program-workspace-list-state">{programs.length ? "No matching Programs" : "No Programs yet"}</div> : null}
          {visiblePrograms.map((program) => <div className="program-entry" key={program.id}>
            <div className={`program-row ${selectedProgramId === program.id ? "selected" : ""}`}>
              <button className="program-name" onClick={() => selectProgram(program.id)}><span>{program.name}</span>{program.is_default ? <small>Default</small> : null}</button>
              <button className="add-subcontainer-button" onClick={() => setSectionProgramId(program.id)} title="Create Section" aria-label={`Create Section in ${program.name}`}>+</button>
            </div>
            {selectedProgramId === program.id ? <nav aria-label={`${program.name} navigation`}>
              <button className={!selectedSectionId && programView === "candidates" ? "active" : ""} onClick={() => chooseParentView("candidates")}>Candidates List</button>
              <button className={!selectedSectionId && programView === "info" ? "active" : ""} onClick={() => chooseParentView("info")}>Program Info</button>
              {sections.map((item) => <div className="subcontainer-navigation" key={item.id}>
                <button className={selectedSectionId === item.id ? "active container-button" : "container-button"} onClick={() => chooseSection(item.id, "Info")}><span>{item.name}</span>{item.is_default ? <small>Default</small> : null}</button>
                {selectedSectionId === item.id ? <div>{sectionFeatures.map((name) => <button key={name} className={feature === name ? "active" : ""} onClick={() => setFeature(name)}>{name}</button>)}</div> : null}
              </div>)}
            </nav> : null}
          </div>)}
        </div>
      </aside>

      <div className="program-detail">
        {workspaceError ? <div className="program-workspace-error" role="alert"><span>{workspaceError}</span><button type="button" onClick={() => setWorkspaceError("")} aria-label="Dismiss error">×</button></div> : null}
        {!(currentSection && ["Data", "Hands on Files", "Eval Parameters"].includes(feature)) ? <div className="program-detail-head">
          <div><p>PROGRAMS{selectedProgram ? ` / ${selectedProgram.name}` : ""}{currentSection ? ` / ${currentSection.name}` : ""}</p><h2>{detailTitle}</h2></div>
          {identitySelected ? <div>
            <button className="delete-button" disabled={identityBusy} onClick={() => void (currentSection ? deleteSection() : deleteProgram())}>Delete {currentSection ? "Section" : "Program"}</button>
            <button className="update-button" type="submit" form={currentSection ? "section-identity-form" : "program-identity-form"} disabled={identityBusy}>{identityBusy ? "Updating…" : "Update"}</button>
          </div> : null}
        </div> : null}
        {loadingProgram ? <div className="program-workspace-detail-state" role="status">Loading Program workspace…</div> : null}
        {!loadingProgram && !selectedProgram ? <div className="program-workspace-detail-state"><strong>{programs.length ? "Select a Program" : "Create your first Program"}</strong><p>Programs organize Sections, configurations, evaluations, and candidate results.</p>{!programs.length ? <button type="button" onClick={() => setCreatingProgram(true)}>Create Program</button> : null}</div> : null}
        {!loadingProgram && selectedProgram && !currentSection && programView === "candidates" ? <ProgramCandidates programId={selectedProgram.id} /> : null}
        {!loadingProgram && selectedProgram && !currentSection && programView === "info" ? <IdentityForm id="program-identity-form" kind="Program" draft={programDraft} setDraft={setProgramDraft} submit={() => updateIdentity(selectedProgram, programDraft, "Program")} /> : null}
        {!loadingProgram && currentSection && feature === "Info" ? <IdentityForm id="section-identity-form" kind="Section" draft={sectionDraft} setDraft={setSectionDraft} submit={() => updateIdentity(currentSection, sectionDraft, "Section")} /> : null}
        {!loadingProgram && currentSection && ["Data", "Hands on Files", "Eval Parameters"].includes(feature) ? <SectionConfiguration key={`${currentSection.id}:${feature}`} feature={feature} section={currentSection} draft={configurationDraft} setDraft={setConfigurationDraft} publish={publishConfiguration} publishing={publishing} error={configurationError} removeDataset={deleteActiveDataset} removingDataset={removingDataset} removeReference={deleteActiveReference} removingReference={removingReference} removeRubric={deleteActiveRubric} removingRubric={removingRubric} uploadDatasets={uploadActiveDatasets} uploadingDatasets={uploadingDatasets} /> : null}
      </div>
    </section>
    {creatingProgram ? <CreateProgramModal close={() => setCreatingProgram(false)} save={createProgram} /> : null}
    {sectionProgramId ? <CreateSectionModal close={() => setSectionProgramId("")} save={createSection} programName={programs.find((program) => program.id === sectionProgramId)?.name || "Program"} /> : null}
  </>;
}
