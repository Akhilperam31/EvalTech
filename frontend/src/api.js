const runtimeBase = typeof window !== "undefined" ? window.API_BASE || "" : "";
const buildBase = import.meta.env?.VITE_API_BASE || "";
const API_BASE = String(runtimeBase || buildBase).replace(/\/$/, "");

const apiUrl = (path) => `${API_BASE}${path.startsWith("/") ? path : `/${path}`}`;

const errorMessage = (payload, status) => {
  const detail = payload?.detail ?? payload?.error;
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const messages = detail.map((item) => item?.msg || String(item)).filter(Boolean);
    if (messages.length) return messages.join("; ");
  }
  return `Request failed (${status})`;
};

async function request(path, options = {}) {
  const response = await fetch(apiUrl(path), {
    credentials: "same-origin",
    ...options,
  });
  if (!response.ok) {
    let payload = null;
    try {
      payload = await response.json();
    } catch {
      // The status fallback below remains useful for non-JSON proxy errors.
    }
    const error = new Error(errorMessage(payload, response.status));
    error.status = response.status;
    error.payload = payload;
    throw error;
  }
  if (response.status === 204) return null;
  return response.json();
}

async function requestBlob(path, options = {}) {
  const response = await fetch(apiUrl(path), {
    credentials: "same-origin",
    ...options,
  });
  if (!response.ok) {
    let payload = null;
    try {
      payload = await response.json();
    } catch {
      // Preserve the standard HTTP fallback for non-JSON proxy errors.
    }
    const error = new Error(errorMessage(payload, response.status));
    error.status = response.status;
    error.payload = payload;
    throw error;
  }
  return response.blob();
}

const identityForm = ({ name, description = "", isDefault }) => {
  const form = new FormData();
  form.append("name", name.trim());
  form.append("description", description.trim());
  if (typeof isDefault === "boolean") form.append("is_default", String(isDefault));
  return form;
};

const id = (value) => encodeURIComponent(value);

export const evaluationApi = Object.freeze({
  parseRubric(file, { signal } = {}) {
    const form = new FormData();
    form.append("file", file);
    return request("/api/rubrics/parse", {
      method: "POST",
      body: form,
      signal,
    });
  },

  listPrograms({ signal } = {}) {
    return request("/api/containers", { signal });
  },

  getContainer(containerId, { signal } = {}) {
    return request(`/api/containers/${id(containerId)}`, { signal });
  },

  createProgram(identity, { signal } = {}) {
    return request("/api/containers", {
      method: "POST",
      body: identityForm(identity),
      signal,
    });
  },

  updateContainer(containerId, identity, { signal } = {}) {
    return request(`/api/containers/${id(containerId)}`, {
      method: "PUT",
      body: identityForm(identity),
      signal,
    });
  },

  deleteContainer(containerId, { signal } = {}) {
    return request(`/api/containers/${id(containerId)}`, {
      method: "DELETE",
      signal,
    });
  },

  listSections(programId, { signal } = {}) {
    return request(`/api/containers/${id(programId)}/subcontainers`, { signal });
  },

  createSection(programId, identity, { signal } = {}) {
    return request(`/api/containers/${id(programId)}/subcontainers`, {
      method: "POST",
      body: identityForm(identity),
      signal,
    });
  },

  configureSection(containerId, configuration, { signal } = {}) {
    const form = new FormData();
    configuration.references.forEach((file) => form.append("reference", file));
    if (configuration.rubric) form.append("rubric", configuration.rubric);
    configuration.datasets.forEach((file) => form.append("datasets", file));
    form.append("max_candidates", String(configuration.maxCandidates));
    form.append("worker_count", String(configuration.workerCount));
    form.append("folder_url_path", configuration.folderUrlPath.trim());
    return request(`/api/containers/${id(containerId)}/configuration`, {
      method: "PUT",
      body: form,
      signal,
    });
  },

  deleteDataset(containerId, filename, { signal } = {}) {
    return request(
      `/api/containers/${id(containerId)}/datasets/${id(filename)}`,
      { method: "DELETE", signal },
    );
  },

  deleteReference(containerId, filename, { signal } = {}) {
    return request(
      `/api/containers/${id(containerId)}/references/${id(filename)}`,
      { method: "DELETE", signal },
    );
  },

  deleteRubric(containerId, rubricId, { signal } = {}) {
    return request(
      `/api/containers/${id(containerId)}/rubrics/${id(rubricId)}`,
      { method: "DELETE", signal },
    );
  },

  uploadDatasets(containerId, datasets, { signal } = {}) {
    const form = new FormData();
    datasets.forEach((file) => form.append("datasets", file));
    return request(`/api/containers/${id(containerId)}/datasets`, {
      method: "POST",
      body: form,
      signal,
    });
  },

  createEvaluation(containerId, candidates, { signal } = {}) {
    const form = new FormData();
    candidates.forEach((file) => form.append("candidates", file));
    return request(`/api/containers/${id(containerId)}/grade`, {
      method: "POST",
      body: form,
      signal,
    });
  },

  createTargetEvaluation(containerId, targetLink, { signal } = {}) {
    const form = new FormData();
    form.append("target_link", targetLink.trim());
    return request(`/api/containers/${id(containerId)}/grade/target`, {
      method: "POST",
      body: form,
      signal,
    });
  },

  reevaluateCandidate(containerId, candidateEmail, { signal } = {}) {
    return request(
      `/api/containers/${id(containerId)}/grade/target/candidate/${id(candidateEmail)}`,
      { method: "POST", signal },
    );
  },

  listJobs(containerId, { limit = 20, offset = 0, signal } = {}) {
    const query = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    return request(`/api/containers/${id(containerId)}/jobs?${query}`, { signal });
  },

  getCandidateReports(containerId, { signal } = {}) {
    return request(`/api/containers/${id(containerId)}/jobs/reports`, { signal });
  },

  getJob(containerId, jobId, { signal } = {}) {
    return request(`/api/containers/${id(containerId)}/jobs/${id(jobId)}`, { signal });
  },

  async getCandidateRoster(programId, { signal } = {}) {
    try {
      const payload = await request(`/api/containers/${id(programId)}/candidates`, { signal });
      if (Array.isArray(payload?.candidates)) return payload;
    } catch (error) {
      if (![404, 405].includes(error.status)) throw error;
    }
    return request(`/api/containers/${id(programId)}/candidate-roster`, { signal });
  },

  async replaceCandidateRoster(programId, file, { signal } = {}) {
    const form = new FormData();
    form.append("file", file);
    try {
      return await request(`/api/containers/${id(programId)}/candidates`, {
        method: "PUT",
        body: form,
        signal,
      });
    } catch (error) {
      if (![404, 405].includes(error.status)) throw error;
      const legacyForm = new FormData();
      legacyForm.append("file", file);
      return request(`/api/containers/${id(programId)}/candidate-roster`, {
        method: "PUT",
        body: legacyForm,
        signal,
      });
    }
  },

  updateCandidateRoster(programId, candidates, { signal } = {}) {
    return request(`/api/containers/${id(programId)}/candidates/rows`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ candidates }),
      signal,
    });
  },

  downloadCandidateRoster(programId, { signal } = {}) {
    return requestBlob(`/api/containers/${id(programId)}/candidates/download`, { signal });
  },

  checkCandidateSubmissions(programId, sectionId, { signal } = {}) {
    return request(
      `/api/containers/${id(programId)}/subcontainers/${id(sectionId)}/submissions/check`,
      { method: "POST", signal },
    );
  },

  getCandidateSubmissionStatus(programId, sectionId, { signal } = {}) {
    return request(
      `/api/containers/${id(programId)}/subcontainers/${id(sectionId)}/submissions/status`,
      { signal },
    );
  },

  downloadSubmissionTable(programId, sectionId, { signal } = {}) {
    return requestBlob(
      `/api/containers/${id(programId)}/subcontainers/${id(sectionId)}/submissions/download`,
      { signal },
    );
  },

  downloadEvaluationReport(programId, sectionId, payload, { signal } = {}) {
    return requestBlob(
      `/api/containers/${id(programId)}/subcontainers/${id(sectionId)}/evaluation-report/download`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        signal,
      },
    );
  },

});

export const isAbortError = (error) => error?.name === "AbortError";
