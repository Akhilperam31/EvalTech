# Diabetes Linear Regression Assignment + Notebook Grader

## Project structure

```text
linear_regression_diabetes/
├── grader/                     # Core grading package
│   ├── api.py                  # FastAPI backend
│   ├── rubric_loader.py        # YAML rubric validation/loading
│   └── testbook_grader.py      # Hidden-test execution
├── frontend/                   # Static HTML/CSS/JS UI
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

## Run UI + API (no Node required)

From the project root:

```bash
uvicorn grader.api:app --reload --port 8000
```

Open http://localhost:8000

The FastAPI server serves the static `frontend/` files (`index.html`, `styles.css`, `app.js`) and the `/api` grading endpoints.

## Deploy (Render + optional Vercel)

Do **not** put the grader on Vercel serverless — notebook execution needs a long-running Python process.

| Part | Host | Why |
|------|------|-----|
| `frontend/` + `grader/` | **Render** (recommended) | One Python process serves UI and API |
| `frontend/` alone | **Vercel** (optional) | Static HTML/CSS/JS only |

### 1. Deploy on Render (UI + API together)

1. Push this repo to GitHub.
2. In Render → **New → Blueprint** (uses `render.yaml`) or **Web Service**.
3. Settings:
   - **Root directory:** project root
   - **Build:** `pip install -r requirements.txt && python -m ipykernel install --user --name python3`
   - **Start:** `uvicorn grader.api:app --host 0.0.0.0 --port $PORT`
4. Open the Render URL — the UI and API are on the same host.

Prefer at least **Starter** (not free spin-down) if you grade batches often — cold starts + Jupyter kernels are slow on free tier. Use **≥1 GB RAM** if possible.

### 2. Optional: host UI separately on Vercel

1. Import the repo in Vercel.
2. Set **Root Directory** to `frontend`.
3. No build step — deploy the static files as-is.
4. In `frontend/index.html`, set `window.API_BASE` to your Render API URL (no trailing slash).
5. On Render, set `FRONTEND_ORIGINS` to your Vercel URL and redeploy if needed.

### Local vs separate API URL

- Same server (default): leave `window.API_BASE` empty
- Separate hosts: set `window.API_BASE` to the API origin, e.g. `https://notebook-grader-api.onrender.com`

## YAML rubric (required from UI)

Grading always uses the **YAML file you upload** from the frontend. Bundled files under `rubrics/` are only samples you can download and edit:

- `rubrics/diabetes_linear_regression.yaml` — diabetes assignment sample
- `rubrics/customer_churn_eda.yaml` — churn EDA assignment (house-price-style workflow)
- `rubrics/example_custom_usecase.yaml` — blank template for other use cases

### Customer Churn EDA assignment

Same teaching flow as `house_price_eda.ipynb`, applied to churn prediction:

| Artifact | Path |
|----------|------|
| Dataset | `data/customer_churn.csv` |
| Candidate template | `notebooks/customer_churn_eda_template.ipynb` |
| Reference solution | `notebooks/customer_churn_eda_reference.ipynb` |
| Hidden-test rubric | `rubrics/customer_churn_eda.yaml` |

Regenerate with:

```bash
python scripts/generate_churn_dataset.py
python scripts/generate_churn_eda_notebooks.py
```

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
