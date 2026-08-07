(() => {
  const API_BASE = (window.API_BASE || "").replace(/\/$/, "");
  const apiUrl = (path) => `${API_BASE}${path.startsWith("/") ? path : `/${path}`}`;
  const pageSize = 15;

  const icons = {
    check: `<svg xmlns="http://www.w3.org/2000/svg" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg>`,
    check20: `<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg>`,
    x: `<svg xmlns="http://www.w3.org/2000/svg" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><path d="m15 9-6 6"/><path d="m9 9 6 6"/></svg>`,
    x18: `<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><path d="m15 9-6 6"/><path d="m9 9 6 6"/></svg>`,
    file: `<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14.5 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7.5L14.5 2z"/><polyline points="14 2 14 8 20 8"/><line x1="16" x2="8" y1="13" y2="13"/><line x1="16" x2="8" y1="17" y2="17"/><line x1="10" x2="8" y1="9" y2="9"/></svg>`,
    search: `<svg xmlns="http://www.w3.org/2000/svg" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>`,
    chevronDown: `<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m6 9 6 6 6-6"/></svg>`,
    chevronLeft: `<svg xmlns="http://www.w3.org/2000/svg" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m15 18-6-6 6-6"/></svg>`,
    chevronRight: `<svg xmlns="http://www.w3.org/2000/svg" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m9 18 6-6-6-6"/></svg>`,
    download: `<svg xmlns="http://www.w3.org/2000/svg" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" x2="12" y1="15" y2="3"/></svg>`,
    download16: `<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" x2="12" y1="15" y2="3"/></svg>`,
    sort: `<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m21 16-4 4-4-4"/><path d="M17 20V4"/><path d="m3 8 4-4 4 4"/><path d="M7 4v16"/></svg>`,
    spinner: `<svg class="spin" xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a9 9 0 1 1-6.219-8.56"/></svg>`,
    check18: `<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg>`,
  };

  const state = {
    reference: [],
    candidates: [],
    rubricFiles: [],
    job: null,
    error: "",
    query: "",
    verdict: "All verdicts",
    showDetails: false,
    sort: { key: "Candidate", direction: "asc" },
    page: 1,
    pollTimer: null,
  };

  const els = {
    stepSetup: document.getElementById("step-setup"),
    stepGrade: document.getElementById("step-grade"),
    stepResults: document.getElementById("step-results"),
    pageTitle: document.getElementById("page-title"),
    eyebrowText: document.getElementById("eyebrow-text"),
    pageHeading: document.getElementById("page-heading"),
    pageSubheading: document.getElementById("page-subheading"),
    runMetadata: document.getElementById("run-metadata"),
    metaDate: document.getElementById("meta-date"),
    metaRubric: document.getElementById("meta-rubric"),
    profileName: document.getElementById("profile-name"),
    profileHint: document.getElementById("profile-hint"),
    gradeBtn: document.getElementById("grade-btn"),
    gradeBtnLabel: document.getElementById("grade-btn-label"),
    emptyState: document.getElementById("empty-state"),
    errorBanner: document.getElementById("error-banner"),
    progressState: document.getElementById("progress-state"),
    progressCurrent: document.getElementById("progress-current"),
    progressPct: document.getElementById("progress-pct"),
    progressBar: document.getElementById("progress-bar"),
    progressCount: document.getElementById("progress-count"),
    resultsContent: document.getElementById("results-content"),
  };

  const toCsv = (rows) => {
    if (!rows.length) return "";
    const headers = Array.from(
      rows.reduce((set, row) => {
        Object.keys(row || {}).forEach((key) => set.add(key));
        return set;
      }, new Set())
    );
    // Keep Reference Solution near the end for readability in Excel
    const preferred = [
      "Candidate",
      "Graded At",
      "Score",
      "Maximum",
      "Percentage",
      "Final Verdict",
      "Failed Items",
      "Failure Reasons",
      "Error Cells",
      "Reference Solution",
      "Email Subject",
      "Email Body",
      "Section",
      "Question",
      "Max Score",
      "Status",
      "Details",
    ];
    const ordered = [
      ...preferred.filter((key) => headers.includes(key)),
      ...headers.filter((key) => !preferred.includes(key)),
    ];
    const escape = (value) => `"${String(value ?? "").replaceAll('"', '""')}"`;
    return [ordered.map(escape).join(","), ...rows.map((row) => ordered.map((key) => escape(row[key])).join(","))].join("\n");
  };

  const downloadCsv = (rows, filename) => {
    const blob = new Blob([toCsv(rows)], { type: "text/csv;charset=utf-8" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = filename;
    link.click();
    URL.revokeObjectURL(link.href);
  };

  const mb = (files) => (files.reduce((sum, file) => sum + file.size, 0) / 1024 / 1024).toFixed(1);

  const setupUpload = (key, { multiple = false, acceptIpynb = true } = {}) => {
    const section = document.querySelector(`[data-upload="${key}"]`);
    const dropZone = section.querySelector(".drop-zone");
    const input = section.querySelector('input[type="file"]');
    const clearBtn = section.querySelector(".clear-btn");
    const summary = section.querySelector(".file-summary");
    const nameEl = summary.querySelector(".file-name");
    const sizeEl = summary.querySelector(".file-size");

    const selectFiles = (selected) => {
      const accepted = Array.from(selected || []).filter((file) => {
        if (acceptIpynb) {
          const name = file.name.toLowerCase();
          return name.endsWith(".ipynb") || name.endsWith(".py");
        }
        return file.name.endsWith(".yaml") || file.name.endsWith(".yml");
      });
      state[key === "rubric" ? "rubricFiles" : key] = multiple ? accepted.slice(0, 50) : accepted.slice(0, 1);
      if (key !== "candidates") state.page = 1;
      render();
    };

    dropZone.addEventListener("click", () => input.click());
    dropZone.addEventListener("dragenter", (event) => {
      event.preventDefault();
      dropZone.classList.add("dragging");
    });
    dropZone.addEventListener("dragover", (event) => event.preventDefault());
    dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragging"));
    dropZone.addEventListener("drop", (event) => {
      event.preventDefault();
      dropZone.classList.remove("dragging");
      selectFiles(event.dataTransfer.files);
    });
    input.addEventListener("change", (event) => {
      selectFiles(event.target.files);
      input.value = "";
    });
    clearBtn.addEventListener("click", () => {
      state[key === "rubric" ? "rubricFiles" : key] = [];
      render();
    });

    return { section, summary, nameEl, sizeEl, clearBtn };
  };

  const uploads = {
    reference: setupUpload("reference"),
    candidates: setupUpload("candidates", { multiple: true }),
    rubric: setupUpload("rubric", { acceptIpynb: false }),
  };

  const stopPolling = () => {
    if (state.pollTimer) {
      window.clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
  };

  const startPolling = () => {
    stopPolling();
    if (!state.job?.id || ["complete", "failed"].includes(state.job.status)) return;
    state.pollTimer = window.setInterval(async () => {
      try {
        const response = await fetch(apiUrl(`/api/jobs/${state.job.id}`));
        if (!response.ok) throw new Error("Could not read grading progress");
        state.job = await response.json();
        if (["complete", "failed"].includes(state.job.status)) stopPolling();
        render();
      } catch (requestError) {
        state.error = requestError.message;
        render();
      }
    }, 1200);
  };

  const startGrading = async () => {
    if (!state.reference.length || !state.candidates.length || !state.rubricFiles.length) return;
    state.error = "";
    state.job = null;
    state.showDetails = false;
    state.page = 1;
    const form = new FormData();
    form.append("reference", state.reference[0]);
    state.candidates.forEach((file) => form.append("candidates", file));
    form.append("rubric", state.rubricFiles[0]);
    try {
      const response = await fetch(apiUrl("/api/grade"), { method: "POST", body: form });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail || "Could not start grading");
      state.job = payload;
      startPolling();
      render();
    } catch (requestError) {
      state.error = requestError.message;
      render();
    }
  };

  els.gradeBtn.addEventListener("click", startGrading);

  const filteredRows = () => {
    const rows = state.job?.summary || [];
    return rows.filter((row) => {
      const matchesName = row.Candidate.toLowerCase().includes(state.query.toLowerCase());
      const matchesVerdict = state.verdict === "All verdicts" || row["Final Verdict"] === state.verdict;
      return matchesName && matchesVerdict;
    });
  };

  const sortedRows = () => {
    const filtered = filteredRows();
    return [...filtered].sort((left, right) => {
      const a = left[state.sort.key];
      const b = right[state.sort.key];
      const result = typeof a === "number" ? a - b : String(a).localeCompare(String(b));
      return state.sort.direction === "asc" ? result : -result;
    });
  };

  const scoreBands = (summary) => {
    const bands = [
      { range: "0-49", min: 0, max: 49, candidates: 0 },
      { range: "50-69", min: 50, max: 69, candidates: 0 },
      { range: "70-84", min: 70, max: 84, candidates: 0 },
      { range: "85-100", min: 85, max: 100, candidates: 0 },
    ];
    (summary || []).forEach((row) => {
      const band = bands.find((item) => row.Percentage >= item.min && row.Percentage <= item.max);
      if (band) band.candidates += 1;
    });
    return bands;
  };

  const failurePatterns = (details) => {
    const counts = {};
    (details || [])
      .filter((row) => row.Status !== "Pass")
      .forEach((row) => {
        counts[row.Question] = (counts[row.Question] || 0) + 1;
      });
    return Object.entries(counts)
      .map(([name, count]) => ({ name, count }))
      .sort((a, b) => b.count - a.count)
      .slice(0, 6);
  };

  const renderBarChart = (bands) => {
    const max = Math.max(1, ...bands.map((b) => b.candidates));
    const width = 320;
    const height = 175;
    const pad = { top: 8, right: 8, bottom: 24, left: 28 };
    const chartW = width - pad.left - pad.right;
    const chartH = height - pad.top - pad.bottom;
    const barGap = 18;
    const barW = (chartW - barGap * (bands.length - 1)) / bands.length;
    const ticks = Array.from(new Set([0, Math.ceil(max / 2), max]));

    const bars = bands
      .map((band, i) => {
        const h = (band.candidates / max) * chartH;
        const x = pad.left + i * (barW + barGap);
        const y = pad.top + chartH - h;
        return `
          <rect x="${x}" y="${y}" width="${barW}" height="${Math.max(h, 0)}" fill="#6438dc" rx="3" ry="3">
            <title>${band.range}: ${band.candidates}</title>
          </rect>
          <text x="${x + barW / 2}" y="${height - 6}" text-anchor="middle" fill="#77818d" font-size="10">${band.range}</text>
        `;
      })
      .join("");

    const grid = ticks
      .map((tick) => {
        const y = pad.top + chartH - (tick / max) * chartH;
        return `
          <line x1="${pad.left}" y1="${y}" x2="${width - pad.right}" y2="${y}" stroke="#edf0f4" />
          <text x="${pad.left - 6}" y="${y + 3}" text-anchor="end" fill="#77818d" font-size="10">${tick}</text>
        `;
      })
      .join("");

    return `<svg viewBox="0 0 ${width} ${height}" width="100%" height="100%" preserveAspectRatio="none">${grid}${bars}</svg>`;
  };

  const renderDonut = (passed, failed, total) => {
    const size = 142;
    const cx = size / 2;
    const cy = size / 2;
    const r = 57;
    const stroke = 20;
    const circumference = 2 * Math.PI * r;
    const passLen = total ? (passed / total) * circumference : 0;
    const failLen = total ? (failed / total) * circumference : 0;
    const gap = total && passed && failed ? 3 : 0;
    return `
      <svg viewBox="0 0 ${size} ${size}" width="100%" height="100%">
        <circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="#edf0f2" stroke-width="${stroke}" />
        <circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="#1677e8" stroke-width="${stroke}"
          stroke-dasharray="${Math.max(passLen - gap, 0)} ${circumference}"
          stroke-dashoffset="0" transform="rotate(-90 ${cx} ${cy})" stroke-linecap="butt" />
        <circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="#cf3ac6" stroke-width="${stroke}"
          stroke-dasharray="${Math.max(failLen - gap, 0)} ${circumference}"
          stroke-dashoffset="${-(passLen)}" transform="rotate(-90 ${cx} ${cy})" stroke-linecap="butt" />
      </svg>
    `;
  };

  const renderResults = () => {
    const job = state.job;
    if (!job || job.status !== "complete") {
      els.resultsContent.hidden = true;
      els.resultsContent.innerHTML = "";
      return;
    }

    const summary = job.summary || [];
    const passed = summary.filter((row) => row["Final Verdict"] === "Passed").length;
    const failed = summary.filter((row) => row["Final Verdict"] === "Failed").length;
    const averageScore = summary.length
      ? summary.reduce((sum, row) => sum + row.Percentage, 0) / summary.length
      : 0;
    const bands = scoreBands(summary);
    const patterns = failurePatterns(job.details);
    const sorted = sortedRows();
    const totalPages = Math.max(1, Math.ceil(sorted.length / pageSize));
    const page = Math.min(state.page, totalPages);
    state.page = page;
    const visibleRows = sorted.slice((page - 1) * pageSize, page * pageSize);
    const passPct = summary.length ? (passed / summary.length) * 100 : 0;
    const failPct = summary.length ? (failed / summary.length) * 100 : 0;

    els.resultsContent.hidden = false;
    els.resultsContent.innerHTML = `
      <div class="completion-banner">
        <span>${icons.check20}</span>
        <div><strong>Batch grading complete</strong><small>${summary.length} notebooks processed locally on ${job.report_date}</small></div>
        <b>${passed}/${summary.length} passed</b>
      </div>
      ${
        job.rubric
          ? `<p class="rubric-used">Graded with <strong>${job.rubric.name}</strong> · ${job.rubric.hidden_test_count} hidden tests · pass ≥ ${job.rubric.pass_percentage}%</p>`
          : ""
      }
      <div class="metrics-row">
        <div><span>Total</span><strong>${summary.length}</strong></div>
        <div class="pass-metric"><span>Passed</span><strong>${passed}</strong></div>
        <div class="fail-metric"><span>Failed</span><strong>${failed}</strong></div>
        <div><span>Pass rate</span><strong>${summary.length ? Math.round((passed / summary.length) * 100) : 0}%</strong></div>
        <div class="average-metric"><span>Average</span><strong>${averageScore.toFixed(1)}%</strong></div>
      </div>
      <div class="outcome-strip" aria-label="${passed} passed and ${failed} failed">
        <span class="outcome-pass" style="width: ${passPct}%"></span>
        <span class="outcome-fail" style="width: ${failPct}%"></span>
      </div>
      <section class="analysis-grid" aria-label="Batch analysis">
        <div class="analysis-block score-analysis">
          <div class="analysis-heading"><div><span>Performance</span><h3>Score distribution</h3></div><small>Candidate count by score band</small></div>
          <div class="chart-area">${renderBarChart(bands)}</div>
        </div>
        <div class="analysis-block outcome-analysis">
          <div class="analysis-heading"><div><span>Outcome</span><h3>Verdict mix</h3></div></div>
          <div class="donut-wrap">
            ${renderDonut(passed, failed, summary.length)}
            <div class="donut-center"><strong>${summary.length}</strong><span>Total</span></div>
          </div>
          <div class="chart-legend"><span><i class="legend-pass"></i>Passed <b>${passed}</b></span><span><i class="legend-fail"></i>Failed <b>${failed}</b></span></div>
        </div>
        <div class="analysis-block failure-analysis">
          <div class="analysis-heading"><div><span>Diagnostics</span><h3>Common failure patterns</h3></div><small>Most frequently failed checks</small></div>
          ${
            patterns.length
              ? `<div class="failure-bars">${patterns
                  .map(
                    (item) =>
                      `<div><span title="${item.name}">${item.name}</span><div><i style="width: ${(item.count / patterns[0].count) * 100}%"></i></div><b>${item.count}</b></div>`
                  )
                  .join("")}</div>`
              : `<div class="no-failures">${icons.check20} No failed checks in this batch</div>`
          }
        </div>
      </section>
      <div class="results-toolbar">
        <label class="search-control">
          ${icons.search}
          <input id="search-input" value="${state.query.replaceAll('"', "&quot;")}" placeholder="Search candidate" />
        </label>
        <label class="select-control">
          <select id="verdict-select">
            <option ${state.verdict === "All verdicts" ? "selected" : ""}>All verdicts</option>
            <option ${state.verdict === "Passed" ? "selected" : ""}>Passed</option>
            <option ${state.verdict === "Failed" ? "selected" : ""}>Failed</option>
          </select>
          ${icons.chevronDown}
        </label>
        <button class="secondary-button" type="button" id="export-summary">
          ${icons.download} Export results
        </button>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th><button class="sort-button" type="button" data-sort="Candidate">Candidate ${icons.sort}</button></th>
              <th><button class="sort-button" type="button" data-sort="Score">Score ${icons.sort}</button></th>
              <th><button class="sort-button" type="button" data-sort="Percentage">Percentage ${icons.sort}</button></th>
              <th><button class="sort-button" type="button" data-sort="Final Verdict">Final verdict ${icons.sort}</button></th>
              <th>Failure reasons</th>
              <th>Error cells</th>
              <th>Reference solution</th>
            </tr>
          </thead>
          <tbody>
            ${visibleRows
              .map(
                (row) => `
              <tr>
                <td>${icons.file}${row.Candidate}</td>
                <td>${row.Score} / ${row.Maximum}</td>
                <td><strong>${row.Percentage}%</strong></td>
                <td>
                  <span class="verdict ${row["Final Verdict"].toLowerCase()}">
                    ${row["Final Verdict"] === "Passed" ? icons.check : icons.x}
                    ${row["Final Verdict"]}
                  </span>
                </td>
                <td class="reason-cell" title="${(row["Failure Reasons"] || "").replaceAll('"', "&quot;")}">${row["Failure Reasons"] || "—"}</td>
                <td class="error-cell" title="${(row["Error Cells"] || "").replaceAll('"', "&quot;")}">${row["Error Cells"] || "—"}</td>
                <td class="reason-cell" title="${(row["Reference Solution"] || "").replaceAll('"', "&quot;")}">${row["Reference Solution"] ? String(row["Reference Solution"]).slice(0, 120) + (String(row["Reference Solution"]).length > 120 ? "…" : "") : "—"}</td>
              </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
      <div class="table-footer">
        <span>Showing ${sorted.length ? (page - 1) * pageSize + 1 : 0}-${Math.min(page * pageSize, sorted.length)} of ${sorted.length} candidates</span>
        <div class="pagination">
          <button class="page-button" type="button" id="prev-page" ${page === 1 ? "disabled" : ""} title="Previous page">${icons.chevronLeft}</button>
          <span>Page ${page} of ${totalPages}</span>
          <button class="page-button" type="button" id="next-page" ${page === totalPages ? "disabled" : ""} title="Next page">${icons.chevronRight}</button>
        </div>
        <button type="button" id="toggle-details">${state.showDetails ? "Hide" : "Show"} test breakdown</button>
      </div>
      ${
        state.showDetails
          ? `
        <div class="details-area">
          <div class="details-heading">
            <h3>Test breakdown</h3>
            <button class="secondary-button" type="button" id="export-details">
              ${icons.download16} Export details
            </button>
          </div>
          <div class="detail-list">
            ${(job.details || [])
              .slice(0, 100)
              .map(
                (row) => `
              <div>
                <span class="${row.Status === "Pass" ? "dot-pass" : "dot-fail"}"></span>
                <strong>${row.Candidate}</strong>
                <span>${row.Question}</span>
                <b>${Number(row.Score).toFixed(1)} / ${Number(row["Max Score"]).toFixed(1)}</b>
                ${
                  row["Reference Solution"]
                    ? `<small title="${String(row["Reference Solution"]).replaceAll('"', "&quot;")}">Ref: ${String(row["Reference Solution"]).slice(0, 80)}${String(row["Reference Solution"]).length > 80 ? "…" : ""}</small>`
                    : ""
                }
              </div>`
              )
              .join("")}
          </div>
          ${
            (job.details || []).length > 100
              ? `<p class="detail-limit">Showing the first 100 checks. Export details for the full report.</p>`
              : ""
          }
        </div>`
          : ""
      }
    `;

    const searchInput = document.getElementById("search-input");
    const verdictSelect = document.getElementById("verdict-select");
    searchInput.addEventListener("input", (event) => {
      state.query = event.target.value;
      state.page = 1;
      render();
      const again = document.getElementById("search-input");
      if (again) {
        again.focus();
        again.setSelectionRange(again.value.length, again.value.length);
      }
    });
    verdictSelect.addEventListener("change", (event) => {
      state.verdict = event.target.value;
      state.page = 1;
      render();
    });
    document.getElementById("export-summary").addEventListener("click", () => {
      const stamp = job.report_stamp || String(job.report_date || "").replaceAll(/[:\s]/g, "_");
      downloadCsv(job.summary, `candidate_grading_results_${stamp}.csv`);
    });
    document.querySelectorAll("[data-sort]").forEach((button) => {
      button.addEventListener("click", () => {
        const key = button.getAttribute("data-sort");
        state.sort =
          state.sort.key === key && state.sort.direction === "asc"
            ? { key, direction: "desc" }
            : { key, direction: "asc" };
        render();
      });
    });
    document.getElementById("prev-page").addEventListener("click", () => {
      state.page = Math.max(1, state.page - 1);
      render();
    });
    document.getElementById("next-page").addEventListener("click", () => {
      state.page += 1;
      render();
    });
    document.getElementById("toggle-details").addEventListener("click", () => {
      state.showDetails = !state.showDetails;
      render();
    });
    const exportDetails = document.getElementById("export-details");
    if (exportDetails) {
      exportDetails.addEventListener("click", () => {
        const stamp = job.report_stamp || String(job.report_date || "").replaceAll(/[:\s]/g, "_");
        downloadCsv(job.details, `candidate_grading_details_${stamp}.csv`);
      });
    }
  };

  const updateUploadSummary = (key, files, multiple) => {
    const ui = uploads[key];
    if (files.length > 0) {
      ui.clearBtn.hidden = false;
      ui.summary.hidden = false;
      ui.nameEl.textContent = multiple ? `${files.length} files selected` : files[0].name;
      ui.sizeEl.textContent = `${mb(files)} MB`;
    } else {
      ui.clearBtn.hidden = true;
      ui.summary.hidden = true;
      ui.nameEl.textContent = "";
      ui.sizeEl.textContent = "";
    }
  };

  const render = () => {
    updateUploadSummary("reference", state.reference, false);
    updateUploadSummary("candidates", state.candidates, true);
    updateUploadSummary("rubric", state.rubricFiles, false);

    els.profileName.textContent = state.rubricFiles.length ? state.rubricFiles[0].name : "No rubric uploaded";
    els.profileHint.textContent = state.rubricFiles.length
      ? "Rules come from your uploaded YAML"
      : "Upload a .yaml file to enable grading";

    const ready =
      state.reference.length === 1 &&
      state.candidates.length > 0 &&
      state.rubricFiles.length === 1 &&
      state.job?.status !== "running";

    els.gradeBtn.disabled = !ready;
    if (state.job?.status === "running") {
      els.gradeBtn.innerHTML = `${icons.spinner}<span id="grade-btn-label">Grading in progress</span>`;
    } else {
      els.gradeBtn.innerHTML = `${icons.check18}<span id="grade-btn-label">Grade ${state.candidates.length || ""} notebooks</span>`;
    }

    els.stepSetup.className = state.reference.length ? "done" : "active";
    if (state.job?.status === "running") els.stepGrade.className = "active";
    else if (state.job?.status === "complete") els.stepGrade.className = "done";
    else if (state.candidates.length) els.stepGrade.className = "active";
    else els.stepGrade.className = "";

    if (state.job?.status === "complete") els.stepResults.className = "done";
    else if (state.job?.status === "running") els.stepResults.className = "active";
    else els.stepResults.className = "";

    const complete = state.job?.status === "complete";
    els.pageTitle.classList.toggle("results-title", complete);
    els.eyebrowText.textContent = complete ? "Assessment analysis" : "Assessment run";
    els.pageHeading.textContent = complete ? "Candidate performance overview" : "Grade notebook submissions";
    els.pageSubheading.textContent = complete
      ? "Batch-level results, failure patterns, and candidate outcomes in one workspace."
      : "Upload a reference, candidate notebooks or .py scripts, and a YAML rubric to run automated checks.";

    if (complete) {
      els.runMetadata.hidden = false;
      els.metaDate.textContent = state.job.report_date;
      els.metaRubric.textContent =
        state.job.rubric?.name || state.rubricFiles[0]?.name || "Custom rubric";
    } else {
      els.runMetadata.hidden = true;
    }

    const showEmpty = !state.job && !state.error;
    els.emptyState.hidden = !showEmpty;

    if (state.error || state.job?.status === "failed") {
      els.errorBanner.hidden = false;
      const message = state.error || state.job?.error || "The grading job failed";
      els.errorBanner.innerHTML = `${icons.x18}${message}`;
    } else {
      els.errorBanner.hidden = true;
      els.errorBanner.innerHTML = "";
    }

    if (state.job?.status === "running") {
      const progress = state.job.total ? Math.round((state.job.completed / state.job.total) * 100) : 0;
      els.progressState.hidden = false;
      els.progressCurrent.textContent = state.job.current || "Starting first candidate";
      els.progressPct.textContent = `${progress}%`;
      els.progressBar.style.width = `${progress}%`;
      els.progressCount.textContent = `${state.job.completed} of ${state.job.total} notebooks completed`;
    } else {
      els.progressState.hidden = true;
    }

    renderResults();
  };

  render();
})();
