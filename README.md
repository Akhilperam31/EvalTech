# Diabetes Linear Regression Assignment + Notebook Grader

## Project structure

```text
linear_regression_diabetes/
├── grader/                     # Core grading package
│   ├── api.py                  # FastAPI backend
│   ├── rubric_loader.py        # YAML rubric validation/loading
│   └── testbook_grader.py      # Hidden-test execution
├── frontend/                   # React UI (Vite)
├── rubrics/                    # YAML hidden-test configs
│   ├── diabetes_linear_regression.yaml
│   └── example_custom_usecase.yaml
├── notebooks/                  # Assignment notebooks + model artifact
│   ├── diabetes_linear_regression_template.ipynb
│   ├── diabetes_linear_regression_reference.ipynb
│   ├── candidate_sample_with_mistakes.ipynb
│   └── diabetes_linear_regression.joblib
├── samples/                    # Batch test submissions
│   ├── candidates/
│   └── sample_candidates_50.zip
├── scripts/                    # Regeneration helpers
│   ├── generate_notebooks.py
│   ├── generate_sample_candidate.py
│   └── generate_50_candidates.py
├── requirements.txt
└── README.md
```

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Run React + API

From the project root:

```bash
uvicorn grader.api:app --reload --port 8000
```

In another terminal:

```bash
cd frontend && npm install && npm run dev
```

Open http://localhost:5173

## Deploy (Render + Vercel)

Do **not** put the grader on Vercel serverless — notebook execution needs a long-running Python process.

| Part | Host | Why |
|------|------|-----|
| `frontend/` | **Vercel** | Static React UI |
| `grader/` API | **Render** | Runs testbook / ipykernel |

### 1. Deploy API on Render

1. Push this repo to GitHub.
2. In Render → **New → Blueprint** (uses `render.yaml`) or **Web Service**.
3. Settings:
   - **Root directory:** project root
   - **Build:** `pip install -r requirements.txt && python -m ipykernel install --user --name python3`
   - **Start:** `uvicorn grader.api:app --host 0.0.0.0 --port $PORT`
4. Env var:
   - `FRONTEND_ORIGINS=https://YOUR_VERCEL_APP.vercel.app,http://localhost:5173`
5. Copy the Render URL, e.g. `https://notebook-grader-api.onrender.com`

Prefer at least **Starter** (not free spin-down) if you grade batches often — cold starts + Jupyter kernels are slow on free tier. Use **≥1 GB RAM** if possible.

### 2. Deploy UI on Vercel

1. Import the repo in Vercel.
2. Set **Root Directory** to `frontend`.
3. Framework: Vite (build `npm run build`, output `dist`).
4. Env var:
   - `VITE_API_URL=https://notebook-grader-api.onrender.com`  
     (no trailing slash)
5. Deploy, then update Render `FRONTEND_ORIGINS` with the real Vercel URL and redeploy API if needed.

### Local vs production API URL

- Local: leave `VITE_API_URL` empty → Vite proxies `/api` to `localhost:8000`
- Production: set `VITE_API_URL` to the Render service URL

## YAML rubric (required from UI)

Grading always uses the **YAML file you upload** from the frontend. Bundled files under `rubrics/` are only samples you can download and edit:

- `rubrics/diabetes_linear_regression.yaml` — diabetes assignment sample
- `rubrics/example_custom_usecase.yaml` — blank template for other use cases

```yaml
name: My Custom Assignment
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

From the frontend:

1. Upload your `.yaml` / `.yml` rubric (required)
2. Or download a sample, edit it, then upload it
3. If graphs are disabled / missing, hidden tests are auto-scaled to a total of 100

## Regenerate notebooks / samples

```bash
python scripts/generate_notebooks.py
python scripts/generate_sample_candidate.py
python scripts/generate_50_candidates.py
```

## Grade notebooks

Upload one executed reference notebook and one or more candidate notebooks. Testbook executes each submission against the YAML hidden-test rubric, then compares graphs with the reference when enabled. Results export to CSV. No LLM or paid API is used.
