import { useState } from "react";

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

export default function EvaluationRubrics({ section }) {
  const rubrics = rubricRows(section);
  const activeRubricId = section?.rubric?.active_rubric_id || "";
  const [targets, setTargets] = useState({});
  const rubricOptions = rubrics.map((rubric, index) => ({
    id: rubric.id || `rubric-${index}`,
    name: rubric.name || `Rubric ${index + 1}`,
  }));
  const selectedRubricId = rubricOptions.find((rubric) => rubric.id === activeRubricId)?.id || rubricOptions[0]?.id || "";
  const selectedRubricName = rubricOptions.find((rubric) => rubric.id === selectedRubricId)?.name || "rubric";
  const selectedTarget = targets[selectedRubricId] || { mode: "files", files: [], link: "" };
  const updateTarget = (rubricId, change) => setTargets((current) => ({
    ...current,
    [rubricId]: {
      mode: "files",
      files: [],
      link: "",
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
            <p>Provide files or a target link for evaluation.</p>
          </div>
          <div className="main-evaluation-target-controls">
            <div className="main-evaluation-target">
              <div role="group" aria-label={`Evaluation target type for ${selectedRubricName}`}>
                <button type="button" className={selectedTarget.mode === "files" ? "active" : ""} onClick={() => updateTarget(selectedRubricId, { mode: "files" })}>Upload files</button>
                <button type="button" className={selectedTarget.mode === "link" ? "active" : ""} onClick={() => updateTarget(selectedRubricId, { mode: "link" })}>Target link</button>
              </div>
              {selectedTarget.mode === "files" ? <label><input type="file" accept=".ipynb,.py" multiple onChange={(event) => updateTarget(selectedRubricId, { files: Array.from(event.target.files || []) })} /><span>{selectedTarget.files.length ? `${selectedTarget.files.length} file${selectedTarget.files.length === 1 ? "" : "s"} selected` : "Choose files"}</span></label> : <input type="url" aria-label={`Target link for ${selectedRubricName}`} placeholder="https://files.example.com/submissions" value={selectedTarget.link} onChange={(event) => updateTarget(selectedRubricId, { link: event.target.value })} />}
            </div>
          </div>
        </section>
      </> : (
        <div className="main-evaluation-rubric-empty">
          <strong>No rubrics configured</strong>
          <span>Create a rubric in the selected Subcontainer’s Eval Parameters.</span>
        </div>
      )}
    </section>
  );
}
