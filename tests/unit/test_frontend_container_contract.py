import hashlib
import json
from pathlib import Path
import re
import unittest


PROJECT_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_ROOT = PROJECT_ROOT / "frontend"
SOURCE_ROOT = FRONTEND_ROOT / "src"
REFERENCE_CSS_BYTES = 32625
REFERENCE_CSS_SHA256 = "c1b28c931b98daa5939549a93c70f002fc5a533d35646783e8f7bfd096fa7edb"


class FrontendContainerContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = (FRONTEND_ROOT / "index.html").read_text(encoding="utf-8")
        cls.package = json.loads(
            (FRONTEND_ROOT / "package.json").read_text(encoding="utf-8")
        )
        cls.main = (SOURCE_ROOT / "main.jsx").read_text(encoding="utf-8")
        cls.workspace = (SOURCE_ROOT / "ProgramsWorkspace.jsx").read_text(
            encoding="utf-8"
        )
        cls.api = (SOURCE_ROOT / "api.js").read_text(encoding="utf-8")
        cls.configuration = (SOURCE_ROOT / "SectionConfiguration.jsx").read_text(
            encoding="utf-8"
        )
        cls.evaluation = (SOURCE_ROOT / "EvaluationWorkspace.jsx").read_text(
            encoding="utf-8"
        )
        cls.main_evaluation_rubrics = (SOURCE_ROOT / "EvaluationRubrics.jsx").read_text(
            encoding="utf-8"
        )
        cls.results = (SOURCE_ROOT / "EvaluationResults.jsx").read_text(
            encoding="utf-8"
        )
        cls.candidates = (SOURCE_ROOT / "ProgramCandidates.jsx").read_text(
            encoding="utf-8"
        )
        cls.submission = (SOURCE_ROOT / "SubmissionManagement.jsx").read_text(
            encoding="utf-8"
        )
        cls.styles_bytes = (SOURCE_ROOT / "styles.css").read_bytes()
        cls.styles = cls.styles_bytes.decode("utf-8")

    def test_vite_entry_and_dependencies_match_the_supplied_react_frontend(self):
        self.assertIn('<div id="root"></div>', self.index)
        self.assertIn('<script type="module" src="/src/main.jsx"></script>', self.index)
        self.assertEqual(self.package["scripts"]["build"], "vite build")
        self.assertIn("react", self.package["dependencies"])
        self.assertIn("react-dom", self.package["dependencies"])
        self.assertIn("read-excel-file", self.package["dependencies"])
        self.assertIn("@vitejs/plugin-react", self.package["devDependencies"])

    def test_active_reference_stylesheet_is_preserved_exactly(self):
        reference_prefix = self.styles_bytes[:REFERENCE_CSS_BYTES]
        self.assertEqual(len(reference_prefix), REFERENCE_CSS_BYTES)
        self.assertEqual(
            hashlib.sha256(reference_prefix).hexdigest(),
            REFERENCE_CSS_SHA256,
        )
        self.assertIn("/* API-backed assessment features", self.styles)
        self.assertIn("width:250px", self.styles)
        self.assertIn("width:82px", self.styles)
        self.assertIn("--hcl-primary:#0a6db4", self.styles)
        self.assertIn("--hcl-primary-vivid:#0f5fdc", self.styles)

    def test_reference_shell_sidebar_home_and_profile_are_retained(self):
        for label in (
            '"Home"',
            '"Programs"',
            '"Submission Management"',
            '"Evaluation"',
            '"Help center"',
        ):
            self.assertIn(label, self.main)
        self.assertIn('className="brand-mark">HCL<span>Tech</span>', self.main)
        self.assertIn("EVALTECH", self.main)
        self.assertIn("Peram Akhil", self.main)
        self.assertIn("Evaluate AI use cases with confidence", self.main)
        self.assertIn("localStorage.getItem(\"evaltech-sidebar\")", self.main)

    def test_submission_management_selects_a_real_container_roster(self):
        self.assertIn('["Submission Management", "Evaluation"].includes(active)', self.main)
        self.assertIn("isSubmissionWorkspace", self.main)
        self.assertIn('aria-label="Select Container"', self.main)
        self.assertIn('aria-label="Select Subcontainer"', self.main)
        self.assertIn("evaluationApi.listPrograms", self.main)
        self.assertIn("evaluationApi.listSections", self.main)
        self.assertIn("setSubmissionProgramId", self.main)
        self.assertIn("setSubmissionSectionId", self.main)
        self.assertIn("submissionPrograms.map", self.main)
        self.assertIn("submissionSections.map", self.main)
        self.assertIn('"Select Subcontainer"', self.main)
        self.assertIn('active === "Evaluation" ? "its rubrics" : "the candidate list"', self.main)
        self.assertIn('className="submission-selection-submit"', self.main)
        self.assertIn("checkCandidateSubmissions", self.main)
        self.assertIn("getCandidateSubmissionStatus", self.main)
        self.assertIn('active === "Submission Management" ? <ProgramCandidates', self.main)
        self.assertIn("submissionCheck={submissionCheck}", self.main)
        self.assertIn("<ProgramCandidates", self.main)
        self.assertIn("programId={submissionProgramId}", self.main)
        self.assertIn("submissionMode", self.main)
        self.assertIn("submissionMode = false", self.candidates)
        self.assertIn("!submissionMode", self.submission)

    def test_main_evaluation_displays_subcontainer_rubrics_not_candidates(self):
        self.assertIn('active === "Evaluation" ? <EvaluationRubrics', self.main)
        self.assertIn('import EvaluationRubrics from "./EvaluationRubrics"', self.main)
        self.assertIn("rubric_library", self.main_evaluation_rubrics)
        for heading in ("Name", "Pass percentage", "Hands On file", "Dataset", "Criteria", "Status"):
            self.assertIn(f"<th>{heading}</th>", self.main_evaluation_rubrics)
        self.assertNotIn("<th>Evaluation target</th>", self.main_evaluation_rubrics)
        self.assertIn('className="main-evaluation-target-panel"', self.main_evaluation_rubrics)
        self.assertNotIn("<span>Rubric</span>", self.main_evaluation_rubrics)
        self.assertIn(">Upload files</button>", self.main_evaluation_rubrics)
        self.assertIn(">Target link</button>", self.main_evaluation_rubrics)
        self.assertIn('type="file" accept=".ipynb,.py" multiple', self.main_evaluation_rubrics)
        self.assertIn('type="url"', self.main_evaluation_rubrics)

    def test_programs_and_sections_are_loaded_from_the_grader_api(self):
        self.assertNotIn("evaltech-program-containers", self.workspace)
        self.assertNotIn("initialPrograms", self.workspace)
        for call in (
            "evaluationApi.listPrograms",
            "evaluationApi.getContainer",
            "evaluationApi.listSections",
            "evaluationApi.createProgram",
            "evaluationApi.createSection",
            "evaluationApi.updateContainer",
            "evaluationApi.deleteContainer",
        ):
            self.assertIn(call, self.workspace)
        self.assertIn(
            '["Info", "Data", "Hands on Files", "Eval Parameters", "New Evaluation"]',
            self.workspace,
        )
        self.assertIn('from "./EvaluationWorkspace"', self.workspace)

    def test_api_client_uses_encoded_hierarchy_scoped_routes(self):
        expected_routes = (
            'request("/api/containers"',
            "/api/containers/${id(containerId)}",
            "/api/containers/${id(programId)}/subcontainers",
            "/api/containers/${id(containerId)}/configuration",
            "/api/containers/${id(containerId)}/grade",
            "/api/containers/${id(containerId)}/jobs",
            "/api/containers/${id(programId)}/candidates",
        )
        for route in expected_routes:
            self.assertIn(route, self.api)
        self.assertIn("encodeURIComponent(value)", self.api)
        self.assertNotIn('request("/api/grade"', self.api)
        self.assertNotIn('request("/api/jobs"', self.api)
        self.assertIn("if (response.status === 204) return null", self.api)

    def test_configuration_is_one_atomic_reference_rubric_and_dataset_publish(self):
        self.assertIn('configuration.references.forEach((file) => form.append("reference", file))', self.api)
        self.assertIn('form.append("rubric", configuration.rubric)', self.api)
        self.assertIn('form.append("datasets", file)', self.api)
        self.assertIn('form.append("max_candidates"', self.api)
        self.assertIn('form.append("worker_count"', self.api)
        self.assertIn('form.append("folder_url_path"', self.api)
        self.assertIn("evaluationApi.configureSection", self.workspace)
        self.assertIn("setConfigurationDraft(emptyConfiguration(updated))", self.workspace)
        self.assertIn("configuration saved", self.workspace)

    def test_data_reference_and_rubric_screens_have_the_requested_semantics(self):
        self.assertIn("Optional supporting files", self.configuration)
        self.assertIn('type="file" multiple', self.configuration)
        self.assertNotIn('disabled={!section.configured || uploadingDatasets}', self.configuration)
        self.assertIn('if (section.configured)', self.configuration)
        self.assertIn('className="program-data-overview"', self.configuration)
        self.assertIn("Active files", self.configuration)
        self.assertIn(">Datasets<", self.configuration)
        self.assertNotIn("Ready to publish", self.configuration)
        self.assertNotIn("Clear all", self.configuration)
        self.assertIn("Delete dataset", self.configuration)
        self.assertIn("evaluationApi.deleteDataset", self.workspace)
        self.assertIn("evaluationApi.uploadDatasets", self.workspace)
        self.assertIn("They become part of this Subcontainer configuration", self.configuration)
        self.assertIn("/datasets/", self.api)
        self.assertIn("Eval Parameters", self.configuration)
        self.assertIn('accept=".ipynb,.py" multiple', self.configuration)
        self.assertIn('className="program-hands-files"', self.configuration)
        self.assertIn("availableReferences.map", self.configuration)
        self.assertIn("Choose Hands On files", self.configuration)
        self.assertIn('className="program-hands-overview"', self.configuration)
        self.assertNotIn("Published Hands On files", self.configuration)
        self.assertIn("Accepted formats", self.configuration)
        self.assertIn(">Remove</button>", self.configuration)
        self.assertNotIn('aria-hidden="true">HF', self.configuration)
        self.assertNotIn('accept=".yaml,.yml,text/yaml,application/x-yaml"', self.configuration)
        self.assertIn(">Rubrics<", self.configuration)
        self.assertIn("New Rubric", self.configuration)
        self.assertIn('className="program-parameters-header-actions"', self.configuration)
        for heading in ("Name of the rubric", "Pass percentage", "Hands On file", "Dataset"):
            self.assertIn(heading, self.configuration)
        self.assertIn(">View<", self.configuration)
        self.assertIn(">Delete<", self.configuration)
        self.assertIn('className="rubric-editor-modal"', self.configuration)
        self.assertIn("Evaluation criteria", self.configuration)
        self.assertIn("Validation expression", self.configuration)
        self.assertIn("+ Add criterion", self.configuration)
        self.assertIn("Save Rubric", self.configuration)
        self.assertIn("disabled={!validRubricDefinition(definition)}", self.configuration)
        self.assertIn("rubricDefinitions", self.configuration)
        self.assertIn("draft.rubricDefinitions.map", self.configuration)
        self.assertIn("[...existing, definition]", self.configuration)
        self.assertIn("Select Hands On file", self.configuration)
        self.assertIn("No dataset", self.configuration)
        self.assertIn("hands_on_file", self.configuration)
        self.assertIn("generatedRubricFile", self.configuration)
        self.assertIn("JSON.stringify(payload", self.configuration)
        self.assertIn('className="program-parameters-workspace"', self.configuration)
        self.assertIn("Execution settings", self.configuration)
        self.assertLess(
            self.configuration.index('className="program-execution-card"'),
            self.configuration.index('className="program-rubric-card"'),
        )
        self.assertNotIn("Configuration readiness", self.configuration)
        self.assertIn("Save configuration", self.configuration)
        self.assertNotIn('aria-hidden="true">EP', self.configuration)
        self.assertIn("Candidate limit", self.configuration)
        self.assertIn("Worker count", self.configuration)
        self.assertIn("Folder URL Path", self.configuration)
        self.assertIn("folderUrlPath", self.configuration)
        self.assertIn('placeholder="https://example.com/folder or /shared/folder/path"', self.configuration)
        self.assertIn("hasConfigurationChanges", self.configuration)
        self.assertIn("canSaveConfiguration", self.configuration)
        self.assertIn("disabled={publishing || !canSaveConfiguration}", self.configuration)

    def test_new_evaluation_uploads_only_candidates_and_polls_the_scoped_job(self):
        self.assertIn('accept=".ipynb,.py" multiple', self.evaluation)
        self.assertIn("evaluationApi.createEvaluation(section.id, candidates)", self.evaluation)
        self.assertIn("evaluationApi.getJob(section.id, job.id", self.evaluation)
        self.assertIn("window.setTimeout(poll, 1000)", self.evaluation)
        self.assertIn('form.append("candidates", file)', self.api)
        self.assertNotIn('form.append("reference"', self.evaluation)
        self.assertNotIn('form.append("rubric"', self.evaluation)
        self.assertIn('job.status !== "running"', self.evaluation)
        self.assertIn('job.status !== "complete"', self.results)

    def test_evaluation_results_and_excel_candidate_roster_remain_real(self):
        self.assertIn("Latest results", self.results)
        self.assertIn("Export results", self.results)
        self.assertIn("Test breakdown", self.results)
        self.assertIn("Object.keys(row", self.results)
        self.assertIn("candidate_results_${stamp}.csv", self.results)
        self.assertIn("SubmissionManagement", self.candidates)
        self.assertIn(
            'const REQUIRED_HEADERS = ["Name", "Employee ID", "Email", "LOB"]',
            self.submission,
        )
        self.assertIn("headers.length !== REQUIRED_HEADERS.length", self.submission)
        self.assertIn("evaluationApi.getCandidateRoster", self.submission)
        self.assertIn("evaluationApi.replaceCandidateRoster", self.submission)
        self.assertIn("evaluationApi.updateCandidateRoster", self.submission)
        self.assertIn("evaluationApi.downloadCandidateRoster", self.submission)
        self.assertIn("evaluationApi.downloadSubmissionTable", self.submission)
        self.assertIn("Edit candidates", self.submission)
        self.assertIn("Save changes", self.submission)
        self.assertIn("Download Excel", self.submission)
        self.assertIn("+ Add candidate", self.submission)
        self.assertIn("<th>Submitted</th><th>Updated On</th>", self.submission)
        self.assertIn("submissionMode ? <><th>Submitted</th>", self.submission)
        self.assertIn("formatUpdatedAt(result.updated_on)", self.submission)
        self.assertIn("result.submitted ? \"Yes\" : \"No\"", self.submission)
        self.assertIn("submissions/check", self.api)
        self.assertIn("submissions/status", self.api)
        self.assertIn("submissions/download", self.api)
        self.assertIn('inputMode="text"', self.submission)
        self.assertIn("candidates/rows", self.api)
        self.assertIn("candidates/download", self.api)
        self.assertIn('accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"', self.submission)
        self.assertNotIn("localStorage", self.submission)
        self.assertNotIn("Candidates Report", self.workspace)
        self.assertNotIn("Candidates Report", self.submission)

    def test_container_and_section_routes_restore_without_changing_the_design(self):
        self.assertIn("window.location.pathname.startsWith(\"/containers\")", self.main)
        self.assertIn('window.addEventListener("popstate"', self.main)
        self.assertIn("/^\\/containers\\/([^/]+)\\/subcontainers\\/([^/]+)\\/?$/", self.workspace)
        self.assertIn("encodeURIComponent(programId)", self.workspace)
        self.assertIn("encodeURIComponent(sectionId)", self.workspace)
        self.assertIn("window.history[", self.workspace)
        self.assertIn('window.addEventListener("popstate"', self.workspace)

    def test_async_navigation_and_mutations_have_stale_response_guards(self):
        for epoch in (
            "programsEpoch",
            "programEpoch",
            "mutationEpoch",
            "requestEpoch",
        ):
            source = self.workspace if epoch != "requestEpoch" else self.evaluation
            self.assertIn(epoch, source)
        self.assertIn("AbortController", self.workspace)
        self.assertIn("AbortController", self.evaluation)
        self.assertIn("isAbortError", self.workspace)
        self.assertIn("isAbortError", self.evaluation)

    def test_create_dialogs_and_destructive_actions_are_accessible_and_guarded(self):
        self.assertGreaterEqual(self.workspace.count('role="dialog"'), 2)
        self.assertGreaterEqual(self.workspace.count('aria-modal="true"'), 2)
        self.assertIn('aria-label="Create Program"', self.workspace)
        self.assertIn('aria-label={`Create Section in ${program.name}`}', self.workspace)
        self.assertIn("window.confirm", self.workspace)
        self.assertIn("and all of its Sections and evaluation results", self.workspace)

    def test_production_build_contains_the_same_spa_and_local_assets(self):
        build_root = FRONTEND_ROOT / "dist"
        built_index = (build_root / "index.html").read_text(encoding="utf-8")
        self.assertIn('<div id="root"></div>', built_index)
        links = re.findall(r'(?:src|href)="(/assets/[^"]+)"', built_index)
        self.assertGreaterEqual(len(links), 2)
        for link in links:
            asset = build_root / link.removeprefix("/")
            self.assertTrue(asset.is_file(), link)


if __name__ == "__main__":
    unittest.main()
