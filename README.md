# Notebook Grader

A modular FastAPI service for grading Jupyter notebooks and Python scripts. A
logical parent **container** groups user-created **sub-containers**. Each
sub-container owns one reference solution, one YAML rubric, optional datasets,
immutable configuration revisions, and its evaluation history.

> A project container is an application-level storage boundary, not a Docker or
> operating-system sandbox. See [Security](#security) before deploying the service.

## Project structure

```text
notebook-grader/
├── src/notebook_grader/
│   ├── main.py                       # Application factory and ASGI app
│   ├── api/
│   │   ├── dependencies.py             # Dependency providers
│   │   └── routes/                     # Container, job, rubric, health routes
│   ├── config/settings.py              # Environment-backed settings
│   ├── domain/models.py                # Framework-independent contracts
│   ├── repositories/
│   │   ├── container_repository.py     # Persistent filesystem containers
│   │   └── job_repository.py           # Persistent jobs + in-memory test adapter
│   ├── services/                     # Container and grading use cases
│   └── workers/grading_worker.py      # Background grading boundary
├── frontend/                         # React/Vite enterprise UI and production build
├── data/                             # Bundled legacy assignment data
├── notebooks/                        # Example reference/template notebooks
├── rubrics/                          # Example YAML rubrics
├── tests/                            # Unit and integration tests
├── storage/containers/               # Runtime container artifacts (gitignored)
├── pyproject.toml
├── requirements.txt
└── README.md
```

Routes validate HTTP input, services coordinate use cases, repositories own
persistence, and the worker isolates background-job handling. The application
factory injects these components so storage implementations can be replaced
without changing route logic.

## Setup and run

Python 3.12 or newer and Node.js 22 or newer are required.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
uvicorn --app-dir src notebook_grader.main:app --reload --port 8000
```

Run that command from the repository root. Open:

- UI: <http://127.0.0.1:8000>
- API documentation: <http://127.0.0.1:8000/docs>
- Health check: <http://127.0.0.1:8000/api/health>

Using `--app-dir src` is required unless the package has been installed with
`python -m pip install .`. It prevents the `ModuleNotFoundError: notebook_grader`
error produced by a plain `uvicorn notebook_grader.main:app` command in a src-layout
project.

## Use the UI

1. Open **Programs** and create a parent container (for example, Apex or Nova).
2. Add a Section/sub-container (for example, Week 1).
3. Use **Data** for optional datasets and **Hands on Files** for the trusted
   reference `.ipynb`/`.py`.
4. Use **Eval Parameters** to select the `.yaml`/`.yml` rubric, set execution
   limits, and publish the complete immutable configuration revision.
5. Use **New Evaluation** to upload candidate `.ipynb`/`.py` files, start
   grading, monitor progress, and review the latest report.

Saving configuration publishes a new immutable sub-container revision. Existing
job reports remain tied to the revision that produced them. A sub-container can be
deleted independently; deleting a parent cascades to all of its sub-containers and
results. Deletion is blocked while any affected job is running.

For graph comparison, an uploaded reference notebook should already contain its
plot outputs. Candidate submissions are executed in a fresh temporary working
directory with only the selected sub-container's datasets copied beside them. Direct
library calls that do not select a container retain compatibility with the bundled
`data/` directory.

## Container API

All grading endpoints are scoped by `container_id`; there is no server-global
active container.

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/containers` | List parent containers |
| `POST` | `/api/containers` | Create an identity-only parent container |
| `GET` | `/api/containers/{container_id}` | Read container metadata |
| `PUT` | `/api/containers/{container_id}` | Update container or sub-container identity metadata |
| `GET` | `/api/containers/{parent_id}/subcontainers` | List a parent's sub-containers |
| `POST` | `/api/containers/{parent_id}/subcontainers` | Create an identity-only sub-container |
| `GET` | `/api/containers/{parent_id}/candidates` | Read the parent's uploaded candidate roster |
| `PUT` | `/api/containers/{parent_id}/candidates` | Replace the roster with an `.xlsx` file |
| `PUT` | `/api/containers/{parent_id}/candidates/rows` | Save roster rows edited in the application |
| `GET` | `/api/containers/{parent_id}/candidates/download` | Download the current roster as `.xlsx` |
| `PUT` | `/api/containers/{subcontainer_id}/configuration` | Publish a complete configuration revision |
| `DELETE` | `/api/containers/{container_id}` | Delete a child, or cascade-delete a parent |
| `POST` | `/api/containers/{subcontainer_id}/grade` | Start a candidate grading job |
| `GET` | `/api/containers/{subcontainer_id}/jobs` | List jobs for a sub-container |
| `GET` | `/api/containers/{subcontainer_id}/jobs/{job_id}` | Read or poll a job |

Candidate rosters accept one `.xlsx` worksheet whose columns must be exactly
`Name`, `Employee ID`, `Email`, and `LOB`, in that order. Every populated row must
contain all four values. Evaluation results remain scoped to their sub-container jobs.

Create a parent and then a sub-container:

```bash
curl -X POST http://127.0.0.1:8000/api/containers \
  -F 'name=August Cohort' \
  -F 'description=Notebook assessments for the August cohort'

PARENT_ID='<returned-parent-id>'

curl -X POST "http://127.0.0.1:8000/api/containers/${PARENT_ID}/subcontainers" \
  -F 'name=Customer Churn EDA' \
  -F 'description=Churn analysis assignment'
```

Configure the returned sub-container (repeat `datasets` for multiple files):

```bash
SUBCONTAINER_ID='<returned-subcontainer-id>'

curl -X PUT "http://127.0.0.1:8000/api/containers/${SUBCONTAINER_ID}/configuration" \
  -F 'max_candidates=50' \
  -F 'worker_count=2' \
  -F 'reference=@notebooks/customer_churn_eda_reference.ipynb' \
  -F 'rubric=@rubrics/customer_churn_eda.yaml' \
  -F 'datasets=@data/customer_churn.csv'
```

Then submit candidates:

```bash
curl -X POST "http://127.0.0.1:8000/api/containers/${SUBCONTAINER_ID}/grade" \
  -F 'candidates=@candidate_01.ipynb' \
  -F 'candidates=@candidate_02.py'
```

The grading request returns `202 Accepted` and a job `id`. Poll the scoped job
endpoint until its status is `complete` or `failed`.

Current upload limits are:

- 50 candidates per job
- 20 datasets per container
- 25 MiB per uploaded artifact
- 100 MiB total stored artifacts per container
- 100 MiB total candidate uploads per grading job

## Storage and runtime model

Container metadata and artifacts persist under `storage/containers/` by default.
Set `CONTAINER_STORAGE_DIR` to a writable, durable directory in production. The
directory is created automatically.

```text
storage/containers/
├── <parent-id>/container.json
└── <subcontainer-id>/
    ├── container.json              # includes parent_id
    ├── revisions/000001/{reference,rubric,datasets}/
    └── jobs/<job-id>.json
```

```bash
cp .env.example .env
set -a
source .env
set +a
uvicorn --app-dir src notebook_grader.main:app --port 8000
```

Container assets and full job reports are written atomically to the filesystem, so
completed history survives an API restart. A job interrupted by a restart is
marked failed when storage is reopened. Each container also retains a compact
recent-job summary in its metadata.

The filesystem repositories coordinate threads but do not provide cross-process
transactions. Run one Uvicorn process until they are replaced with a shared
database/object store (or protected by cross-process locking). Multiple API workers
can otherwise race metadata updates and hold stale job indexes.

Supported environment variables:

| Variable | Default | Description |
|---|---|---|
| `CONTAINER_STORAGE_DIR` | `storage/containers` in this repository | Persistent container-artifact directory |
| `GRADE_WORKERS` | `2` | Parallel candidate threads per grading job, clamped to 1–8 |
| `FRONTEND_ORIGINS` | Local UI origins | Comma-separated CORS origins for a separately hosted UI |

## Rubric format

Bundled YAML files are examples. The rubric stored in the selected sub-container is
the rubric used for grading.

```yaml
name: My Assignment
pass_percentage: 70
timeout_seconds: 120
graph_tests:
  enabled: false
  max_points: 0
  pass_threshold: 0.45
hidden_tests:
  - name: Model exists
    points: 20
    expression: "hasattr(model, 'predict')"
```

When graph grading is disabled, hidden-test points are scaled to 100. Hidden-test
expressions run inside the candidate notebook kernel.

## Tests

```bash
python -m pip install -e ".[test]"
PYTHONPATH=src python -m unittest discover -s tests -p 'test_*.py'
npm --prefix frontend run build
```

## Deployment

Notebook execution needs a long-running Python service; do not deploy the API as a
serverless function. The included `render.yaml` runs one Render web-service process.
Attach a persistent disk and point `CONTAINER_STORAGE_DIR` at its mount path, or
container artifacts will disappear when an ephemeral instance is replaced.

If the static frontend is hosted separately, set its API base URL and configure
`FRONTEND_ORIGINS` with the exact frontend origin.

## Security

This service executes uploaded candidate code and YAML hidden-test expressions with
the same operating-system permissions as the API process. Logical project
containers separate stored configuration for application behavior; they do **not**
sandbox code, filesystem access, environment variables, network access, CPU, or
memory. The API also has no built-in authentication or tenant authorization.

Use it only with trusted uploads on a private/authenticated network. Before exposing
it to untrusted users, run notebook execution in a separate hardened sandbox with
least-privilege credentials, resource limits, network restrictions, and isolated
per-job storage. Do not place secrets in the grader process environment.
