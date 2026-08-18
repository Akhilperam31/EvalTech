import { useRef, useState } from "react";

import { evaluationApi } from "./api";

const artifactName = (section, kind) => {
  const artifact = section?.artifacts?.[kind] || section?.[kind];
  if (typeof artifact === "string") return artifact;
  return artifact?.filename || section?.[`${kind}_filename`] || "";
};

const datasetNames = (section) => {
  const datasets = section?.artifacts?.datasets || section?.datasets || section?.dataset_filenames || [];
  return Array.isArray(datasets)
    ? datasets.map((item) => typeof item === "string" ? item : item?.filename || "").filter(Boolean)
    : [];
};

const referenceNames = (section) => {
  const references = section?.artifacts?.references || section?.references || [];
  const names = Array.isArray(references)
    ? references.map((item) => typeof item === "string" ? item : item?.filename || "").filter(Boolean)
    : [];
  const legacy = artifactName(section, "reference");
  return [...new Set([...names, legacy].filter(Boolean))];
};

const rubricDefinitionPayload = (definition) => ({
  id: definition.id,
  name: definition.name.trim(),
  description: definition.description.trim(),
  pass_percentage: Number(definition.passPercentage),
  timeout_seconds: Number(definition.timeoutSeconds),
  hands_on_file: definition.handsOnFile.trim(),
  dataset: definition.dataset?.trim() || "",
  graph_tests: {
    enabled: Boolean(definition.graphEnabled),
    max_points: definition.graphEnabled ? Number(definition.graphPoints) : 0,
    pass_threshold: Number(definition.graphThreshold),
  },
  hidden_tests: definition.criteria.map((item) => ({
    name: item.name.trim(),
    points: Number(item.points),
    expression: item.expression.trim(),
  })),
});

const validRubricDefinition = (definition) => {
  if (!definition) return null;
  const criteria = definition.criteria || [];
  const hiddenPoints = criteria.reduce((total, item) => total + Number(item.points || 0), 0);
  return Boolean(definition.name.trim()
    && definition.handsOnFile?.trim()
    && Number(definition.passPercentage) >= 0
    && Number(definition.passPercentage) <= 100
    && Number(definition.timeoutSeconds) >= 1
    && Number(definition.timeoutSeconds) <= 3600
    && Number(definition.graphThreshold) >= 0
    && Number(definition.graphThreshold) <= 1
    && criteria.length
    && criteria.every((item) => item.name.trim() && item.expression.trim() && Number(item.points) >= 0)
    && (definition.graphEnabled ? Number(definition.graphPoints) > 0 : hiddenPoints > 0));
};

const generatedRubricFile = (definition, definitions = [definition]) => {
  if (!validRubricDefinition(definition)) return null;
  const validDefinitions = definitions.filter(validRubricDefinition);
  const payload = {
    ...rubricDefinitionPayload(definition),
    active_rubric_id: definition.id,
    rubric_library: validDefinitions.map(rubricDefinitionPayload),
  };
  const safeName = definition.name.trim().toLocaleLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "evaluation-rubric";
  return new File([JSON.stringify(payload, null, 2)], `${safeName}.yaml`, { type: "application/x-yaml" });
};

const updateRubricDefinition = (setDraft, change) => {
  setDraft((current) => {
    const rubricDefinition = typeof change === "function"
      ? change(current.rubricDefinition)
      : { ...current.rubricDefinition, ...change };
    return {
      ...current,
      rubricDefinition,
    };
  });
};

const freshRubricDefinition = (section, handsOnFile = artifactName(section, "reference")) => ({
  id: `rubric-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
  name: `${section.name} rubric`,
  description: "",
  passPercentage: "70",
  timeoutSeconds: "120",
  graphEnabled: false,
  graphPoints: "20",
  graphThreshold: "0.45",
  handsOnFile: handsOnFile || "",
  dataset: "",
  criteria: [{ id: `criterion-${Date.now()}`, name: "", points: "10", expression: "" }],
});

function RubricEditor({ draft, setDraft, section, close, save }) {
  const importInput = useRef(null);
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState("");
  const definition = draft.rubricDefinition;
  if (!definition) return null;
  const handsOnFiles = [...new Set([...(draft.references || []).map((file) => file.name), ...referenceNames(section), definition.handsOnFile].filter(Boolean))];
  const datasets = [...new Set([...(draft.datasets || []).map((file) => file.name), ...datasetNames(section), definition.dataset].filter(Boolean))];

  const importRubric = async (file) => {
    if (!file) return;
    setImporting(true);
    setImportError("");
    try {
      const payload = await evaluationApi.parseRubric(file);
      const document = payload?.rubric || {};
      const library = Array.isArray(document.rubric_library) ? document.rubric_library : [];
      const imported = library.find((item) => item?.id === document.active_rubric_id) || document;
      const graph = imported.graph_tests || {};
      const hiddenTests = Array.isArray(imported.hidden_tests) ? imported.hidden_tests : [];
      updateRubricDefinition(setDraft, (current) => ({
        ...current,
        name: String(imported.name ?? current.name ?? "Custom rubric"),
        description: String(imported.description ?? current.description ?? ""),
        passPercentage: String(imported.pass_percentage ?? current.passPercentage ?? 70),
        timeoutSeconds: String(imported.timeout_seconds ?? current.timeoutSeconds ?? 120),
        handsOnFile: String(imported.hands_on_file || current.handsOnFile || ""),
        dataset: Object.hasOwn(imported, "dataset")
          ? String(imported.dataset || "")
          : String(current.dataset || ""),
        graphEnabled: Object.hasOwn(graph, "enabled")
          ? graph.enabled === true
          : current.graphEnabled,
        graphPoints: String(graph.max_points ?? current.graphPoints ?? 20),
        graphThreshold: String(graph.pass_threshold ?? current.graphThreshold ?? 0.45),
        criteria: hiddenTests.map((item, index) => ({
          id: `criterion-${Date.now()}-${index}`,
          name: String(item?.name || ""),
          points: String(item?.points ?? 0),
          expression: String(item?.expression || ""),
        })),
      }));
    } catch (error) {
      setImportError(error.message || "Unable to import this rubric YAML file.");
    } finally {
      setImporting(false);
      if (importInput.current) importInput.current.value = "";
    }
  };

  return <div className="rubric-editor-layer" role="presentation">
    <section className="rubric-editor-modal" role="dialog" aria-modal="true" aria-labelledby="rubric-editor-title">
      <header><div><small>RUBRIC CRITERIA</small><h3 id="rubric-editor-title">{definition.name || "New rubric"}</h3><p>Create the rules evaluated against the candidate notebook.</p></div><button type="button" onClick={close} aria-label="Close rubric editor">×</button></header>
      <div className="rubric-editor-body">
        <div className="rubric-editor-import">
          <div><strong>Import rubric YAML</strong><span>Upload a .yaml or .yml file to automatically fill every field below.</span></div>
          <input ref={importInput} type="file" accept=".yaml,.yml,application/x-yaml,text/yaml" onChange={(event) => void importRubric(event.target.files?.[0])} />
          <button type="button" disabled={importing} onClick={() => importInput.current?.click()}>{importing ? "Importing…" : "Upload YAML"}</button>
        </div>
        {importError ? <div className="rubric-editor-import-error" role="alert">{importError}</div> : null}
        <div className="program-rubric-metadata">
          <label><span>Rubric name</span><input autoFocus maxLength="120" value={definition.name} onChange={(event) => updateRubricDefinition(setDraft, { name: event.target.value })} /></label>
          <label><span>Description</span><input maxLength="500" value={definition.description} onChange={(event) => updateRubricDefinition(setDraft, { description: event.target.value })} /></label>
          <label><span>Pass percentage</span><input type="number" min="0" max="100" value={definition.passPercentage} onChange={(event) => updateRubricDefinition(setDraft, { passPercentage: event.target.value })} /></label>
          <label><span>Timeout (seconds)</span><input type="number" min="1" max="3600" value={definition.timeoutSeconds} onChange={(event) => updateRubricDefinition(setDraft, { timeoutSeconds: event.target.value })} /></label>
        </div>
        <div className="program-rubric-assets">
          <label><span>Hands On file</span><select value={definition.handsOnFile || ""} onChange={(event) => updateRubricDefinition(setDraft, { handsOnFile: event.target.value })}><option value="">Select Hands On file</option>{handsOnFiles.map((name) => <option key={name} value={name}>{name}</option>)}</select><small>Required for this rubric</small></label>
          <label><span>Dataset</span><select value={definition.dataset || ""} onChange={(event) => updateRubricDefinition(setDraft, { dataset: event.target.value })}><option value="">No dataset</option>{datasets.map((name) => <option key={name} value={name}>{name}</option>)}</select><small>Optional supporting dataset</small></label>
        </div>
        <div className="program-rubric-criteria-heading"><div><h5>Evaluation criteria</h5><p>Each expression must return true or false after the candidate notebook runs.</p></div><button type="button" onClick={() => updateRubricDefinition(setDraft, (value) => ({ ...value, criteria: [...value.criteria, { id: `criterion-${Date.now()}`, name: "", points: "10", expression: "" }] }))}>+ Add criterion</button></div>
        <div className="program-rubric-criteria">
          {definition.criteria.map((criterion, index) => <article key={criterion.id}>
            <div><strong>Criterion {index + 1}</strong>{definition.criteria.length > 1 ? <button type="button" onClick={() => updateRubricDefinition(setDraft, (value) => ({ ...value, criteria: value.criteria.filter((item) => item.id !== criterion.id) }))}>Remove</button> : null}</div>
            <label><span>Name</span><input maxLength="160" placeholder="Model is trained" value={criterion.name} onChange={(event) => updateRubricDefinition(setDraft, (value) => ({ ...value, criteria: value.criteria.map((item) => item.id === criterion.id ? { ...item, name: event.target.value } : item) }))} /></label>
            <label><span>Points</span><input type="number" min="0" step="0.5" value={criterion.points} onChange={(event) => updateRubricDefinition(setDraft, (value) => ({ ...value, criteria: value.criteria.map((item) => item.id === criterion.id ? { ...item, points: event.target.value } : item) }))} /></label>
            <label className="program-rubric-expression"><span>Validation expression</span><textarea rows="2" placeholder="hasattr(model, 'predict')" value={criterion.expression} onChange={(event) => updateRubricDefinition(setDraft, (value) => ({ ...value, criteria: value.criteria.map((item) => item.id === criterion.id ? { ...item, expression: event.target.value } : item) }))} /></label>
          </article>)}
        </div>
        <div className="program-rubric-graph">
          <label><input type="checkbox" checked={definition.graphEnabled} onChange={(event) => updateRubricDefinition(setDraft, { graphEnabled: event.target.checked })} /><span>Enable graph evaluation</span></label>
          {definition.graphEnabled ? <div><label><span>Graph points</span><input type="number" min="0" value={definition.graphPoints} onChange={(event) => updateRubricDefinition(setDraft, { graphPoints: event.target.value })} /></label><label><span>Similarity threshold</span><input type="number" min="0" max="1" step="0.05" value={definition.graphThreshold} onChange={(event) => updateRubricDefinition(setDraft, { graphThreshold: event.target.value })} /></label></div> : null}
        </div>
        <div className={`program-rubric-validity ${validRubricDefinition(definition) ? "is-ready" : ""}`}>{validRubricDefinition(definition) ? "Rubric is complete and ready to save." : "Complete every required field, criterion name, and validation expression."}</div>
      </div>
      <footer>
        <button type="button" disabled={!validRubricDefinition(definition)} onClick={save}>Save Rubric</button>
      </footer>
    </section>
  </div>;
}

export default function SectionConfiguration({ feature, section, draft, setDraft, publish, publishing, error, removeDataset, removingDataset = "", removeReference, removingReference = "", removeRubric, removingRubric = "", uploadDatasets, uploadingDatasets = false }) {
  if (feature === "Data") {
    const current = datasetNames(section);
    const selectedDatasets = draft.datasets || [];
    const datasets = [
      ...current.map((name) => ({ name, file: null })),
      ...selectedDatasets
        .filter((file) => !current.some((name) => name.toLocaleLowerCase() === file.name.toLocaleLowerCase()))
        .map((file) => ({ name: file.name, file })),
    ];
    return <section className="program-feature-panel program-data-feature" aria-labelledby="program-data-title">
      <header className="program-data-header">
        <div className="program-feature-heading"><div><h3 id="program-data-title">Data</h3><small>Optional supporting files for notebook execution. You can skip this section.</small></div></div>
        <span className="program-data-optional">Optional</span>
      </header>
      <div className="program-data-overview" aria-label="Dataset summary">
        <article><small>Active files</small><strong>{datasets.length}</strong></article>
        <article><small>File allowance</small><strong>20</strong><span>Maximum files per revision</span></article>
      </div>
      <label className="program-feature-upload program-data-upload">
        <input type="file" multiple disabled={uploadingDatasets} onChange={(event) => { const files = Array.from(event.target.files || []); event.target.value = ""; if (!files.length) return; if (section.configured) { void uploadDatasets(files); return; } setDraft((value) => { const existing = value.datasets || []; const keys = new Set(existing.map((file) => file.name.toLocaleLowerCase())); return { ...value, datasets: [...existing, ...files.filter((file) => { const key = file.name.toLocaleLowerCase(); if (keys.has(key)) return false; keys.add(key); return true; })] }; }); }} />
        <span className="program-data-upload-icon" aria-hidden="true">↑</span>
        <strong>{uploadingDatasets ? "Publishing datasets…" : "Upload supporting files"}</strong>
        <span>Select up to 20 optional files. They become part of this Subcontainer configuration.</span>
        <em>{uploadingDatasets ? "Please wait" : "Browse files"}</em>
      </label>
      <div className="program-data-lists is-single">
        <article className="program-feature-current">
          <div className="program-data-list-heading"><div><h4>Datasets</h4><p>Files available to this Subcontainer.</p></div><span>{datasets.length}</span></div>
          {datasets.length ? <ul className="program-active-files">{datasets.map(({ name, file }) => <li key={name}><i aria-hidden="true">FILE</i><strong title={name}>{name}</strong><span>Active</span><button type="button" disabled={!file && Boolean(removingDataset)} onClick={() => file ? setDraft((value) => ({ ...value, datasets: value.datasets.filter((item) => item !== file) })) : void removeDataset(name)} aria-label={`Delete dataset ${name}`}>{!file && removingDataset === name ? "Deleting…" : "Delete"}</button></li>)}</ul> : <div className="program-data-empty"><span aria-hidden="true">0</span><p>No datasets uploaded. Datasets are optional for this Subcontainer.</p></div>}
        </article>
      </div>
      {error ? <div className="program-configuration-error" role="alert">{error}</div> : null}
      <footer className="program-data-note"><span aria-hidden="true">i</span><p>No upload is required. If provided, files become available to evaluations immediately.</p></footer>
    </section>;
  }

  if (feature === "Hands on Files") {
    const publishedReferences = referenceNames(section);
    const selectedReferences = draft.references || [];
    const availableReferences = [
      ...publishedReferences.map((name) => ({ name, file: null })),
      ...selectedReferences
        .filter((file) => !publishedReferences.some((name) => name.toLocaleLowerCase() === file.name.toLocaleLowerCase()))
        .map((file) => ({ name: file.name, file })),
    ];
    return <section className="program-feature-panel program-hands-feature" aria-labelledby="program-hands-title">
      <header className="program-hands-header">
        <div className="program-feature-heading"><div><h3 id="program-hands-title">Hands on Files</h3><small>Manage the trusted reference solution used to evaluate candidate notebooks.</small></div></div>
        <span className="program-hands-required">Required</span>
      </header>
      <div className="program-hands-overview" aria-label="Reference file summary">
        <article><small>Hands On files</small><strong>{availableReferences.length}</strong><span>{availableReferences.length ? "Available for rubric selection" : "Required before evaluation"}</span></article>
        <article><small>Accepted formats</small><strong>.ipynb · .py</strong><span>Jupyter Notebook or Python source</span></article>
      </div>
      <label className="program-feature-upload program-hands-upload">
        <input type="file" accept=".ipynb,.py" multiple onChange={(event) => { const files = Array.from(event.target.files || []); event.target.value = ""; setDraft((value) => { const existing = value.references || []; const keys = new Set(existing.map((file) => file.name.toLocaleLowerCase())); return { ...value, references: [...existing, ...files.filter((file) => { const key = file.name.toLocaleLowerCase(); if (keys.has(key)) return false; keys.add(key); return true; })] }; }); }} />
        <span className="program-hands-upload-icon" aria-hidden="true">↑</span>
        <strong>{selectedReferences.length ? "Add more Hands On files" : "Choose Hands On files"}</strong>
        <span>Select one or more trusted .ipynb or .py files. Files appear immediately for rubric selection.</span>
        <em>Browse files</em>
      </label>
      <div className="program-hands-files">
        <div><h4>Hands On files</h4><span>{availableReferences.length}</span></div>
        {availableReferences.length ? <ul className="program-hands-selection-list">{availableReferences.map(({ name, file }) => <li key={name}><div><strong title={name}>{name}</strong><span>{file ? `${(file.size / 1024 / 1024).toFixed(2)} MB` : "Available"}</span></div><button type="button" disabled={!file && Boolean(removingReference)} onClick={() => file ? setDraft((value) => ({ ...value, references: value.references.filter((item) => item !== file) })) : void removeReference(name)}>{!file && removingReference === name ? "Deleting…" : file ? "Remove" : "Delete"}</button></li>)}</ul> : <p>No Hands On files uploaded.</p>}
      </div>
      {error ? <div className="program-configuration-error" role="alert">{error}</div> : null}
      <footer className="program-hands-note"><span aria-hidden="true">i</span><p>Each rubric can be linked to one of the available Hands On files from <strong>Eval Parameters</strong>.</p></footer>
    </section>;
  }

  const saveRubric = () => setDraft((current) => {
    const definition = current.rubricDefinition;
    if (!validRubricDefinition(definition)) return current;
    const existing = current.rubricDefinitions || [];
    const definitions = existing.some((item) => item.id === definition.id)
      ? existing.map((item) => item.id === definition.id ? definition : item)
      : [...existing, definition];
    return {
      ...current,
      rubricDefinitions: definitions,
      activeRubricId: definition.id,
      rubric: generatedRubricFile(definition, definitions),
      rubricDefinition: null,
      rubricEditorOpen: false,
    };
  });

  const editRubric = (definition) => setDraft((current) => ({
    ...current,
    rubricDefinition: {
      ...definition,
      criteria: definition.criteria.map((item) => ({ ...item })),
    },
    rubricEditorOpen: true,
  }));

  const removeDraftRubric = (rubricId) => {
    setDraft((current) => {
      const definitions = (current.rubricDefinitions || []).filter((item) => item.id !== rubricId);
      const active = definitions.find((item) => item.id === current.activeRubricId) || definitions.at(-1) || null;
      return {
        ...current,
        rubricDefinitions: definitions,
        activeRubricId: active?.id || "",
        rubric: active ? generatedRubricFile(active, definitions) : null,
        rubricDefinition: null,
        rubricEditorOpen: false,
      };
    });
  };

  const deleteRubric = (definition) => {
    if (!window.confirm(`Delete rubric “${definition.name || "Untitled rubric"}”?`)) return;
    const stored = (section?.rubric?.rubric_library || []).some(
      (item) => item?.id === definition.id
    );
    if (stored) {
      void removeRubric(definition.id, definition.name);
      return;
    }
    removeDraftRubric(definition.id);
  };

  const settings = section.settings || {};
  const hasConfigurationChanges = Boolean(
    draft.references?.length
    || draft.datasets?.length
    || draft.rubric
    || String(draft.maxCandidates) !== String(settings.max_candidates ?? 50)
    || String(draft.workerCount) !== String(settings.worker_count ?? 2)
    || draft.folderUrlPath.trim() !== String(settings.folder_url_path || "").trim()
  );
  const hasHandsOnFiles = Boolean(draft.references?.length || referenceNames(section).length);
  const hasRubric = Boolean(draft.rubric || section.rubric);
  const canSaveConfiguration = hasConfigurationChanges && hasHandsOnFiles && hasRubric;

  return <section className="program-feature-panel program-parameters-feature" aria-labelledby="program-parameters-title">
    <header className="program-parameters-header">
      <div className="program-feature-heading"><div><h3 id="program-parameters-title">Eval Parameters</h3><small>Configure scoring, execution capacity, and the submission folder used for this Subcontainer.</small></div></div>
      <div className="program-parameters-header-actions">
        <span className="program-parameters-required">Required</span>
        <button type="button" onClick={() => setDraft((value) => ({ ...value, rubricDefinition: freshRubricDefinition(section, value.references?.[0]?.name), rubricEditorOpen: true }))}>New Rubric</button>
      </div>
    </header>
    <div className="program-parameters-workspace">
      <section className="program-execution-card" aria-labelledby="program-execution-title">
        <div className="program-parameters-card-heading"><div><h4 id="program-execution-title">Execution settings</h4><p>Control evaluation capacity and submission discovery.</p></div></div>
        <div className="program-parameter-fields">
          <label><span>Candidate limit</span><small>Maximum candidates per evaluation</small><input type="number" min="1" max="50" value={draft.maxCandidates} onChange={(event) => setDraft((value) => ({ ...value, maxCandidates: event.target.value }))} /></label>
          <label><span>Worker count</span><small>Parallel evaluation workers</small><input type="number" min="1" max="8" value={draft.workerCount} onChange={(event) => setDraft((value) => ({ ...value, workerCount: event.target.value }))} /></label>
          <label className="program-folder-path"><span>Folder URL Path</span><small>Folder containing candidate email-named submission folders</small><input type="text" maxLength="2048" placeholder="https://example.com/folder or /shared/folder/path" value={draft.folderUrlPath} onChange={(event) => setDraft((value) => ({ ...value, folderUrlPath: event.target.value }))} /></label>
        </div>
      </section>
      <section className="program-rubric-card" aria-labelledby="program-rubric-title">
        <div className="program-parameters-card-heading"><div><h4 id="program-rubric-title">Rubrics</h4><p>Create and manage the rubric used for this Subcontainer.</p></div></div>
        <div className="program-rubric-table-wrap">
          <table>
            <thead><tr><th>Name of the rubric</th><th>Pass percentage</th><th>Hands On file</th><th>Dataset</th><th aria-label="Rubric actions">Actions</th></tr></thead>
            <tbody>{draft.rubricDefinitions?.length ? draft.rubricDefinitions.map((definition) => <tr key={definition.id}>
              <td><strong>{definition.name || "Untitled rubric"}</strong><small>{definition.criteria.length} criteria{definition.id === draft.activeRubricId ? " · Active" : ""}</small></td>
              <td>{definition.passPercentage || "—"}%</td>
              <td title={definition.handsOnFile || "Not selected"}>{definition.handsOnFile || "Not selected"}</td>
              <td title={definition.dataset || "None"}>{definition.dataset || "None"}</td>
              <td><div className="program-rubric-row-actions"><button type="button" disabled={Boolean(removingRubric)} onClick={() => editRubric(definition)}>View</button><button type="button" disabled={Boolean(removingRubric)} onClick={() => deleteRubric(definition)}><span>Delete</span>{removingRubric === definition.id ? "…" : null}</button></div></td>
            </tr>) : <tr><td colSpan="5"><div className="program-rubric-empty">No rubric created. Select New Rubric to begin.</div></td></tr>}</tbody>
          </table>
        </div>
      </section>
    </div>
    {error ? <div className="program-configuration-error" role="alert">{error}</div> : null}
    <div className="program-parameters-actions">
      <p>Saving validates all inputs before updating the active configuration.</p>
      <button type="button" disabled={publishing || !canSaveConfiguration} onClick={() => void publish()}>{publishing ? "Saving…" : "Save configuration"}</button>
    </div>
    {draft.rubricEditorOpen && draft.rubricDefinition ? <RubricEditor draft={draft} setDraft={setDraft} section={section} save={saveRubric} close={() => setDraft((value) => ({ ...value, rubricDefinition: null, rubricEditorOpen: false }))} /> : null}
  </section>;
}
