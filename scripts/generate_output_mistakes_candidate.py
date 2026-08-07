"""Generate synthetic candidate notebooks for grader demos.

1) candidate_real_errors_start_middle_end.ipynb
   — NameError / ValueError in beginning, middle, and end cell outputs
2) candidate_wrong_headings.ipynb
   — same diabetes code, but markdown headings do NOT match the assignment
"""

from pathlib import Path

import nbformat
from nbclient import NotebookClient


ROOT = Path(__file__).resolve().parent.parent
NOTEBOOKS_DIR = ROOT / "notebooks"
SAMPLES_DIR = ROOT / "samples"
REFERENCE = NOTEBOOKS_DIR / "diabetes_linear_regression_reference.ipynb"

OUTPUT_ERRORS = SAMPLES_DIR / "candidate_real_errors_start_middle_end.ipynb"
OUTPUT_WRONG_HEADINGS = SAMPLES_DIR / "candidate_wrong_headings.ipynb"
# Keep old name as an alias copy for convenience
OUTPUT_ERRORS_ALIAS = SAMPLES_DIR / "candidate_output_mistakes_start_middle_end.ipynb"


REAL_ERRORS = {
    # beginning
    "load-data": """diabetes = load_diabetes(as_frame=True)
df = diabetes.frame.copy()
print(f"Dataset shape: {df.shape}")
df.head()
# Beginning: undefined variable → NameError in cell output
print(dataset_shape_typo)
""",
    # middle
    "split": """X = df.drop(columns="target")
y = df["target"]

X_train, X_test, y_train, y_test = train_test_split(
    X, y, test_size=0.30, random_state=7
)
print("Training shapes:", X_train.shape, y_train.shape)
print("Testing shapes:", X_test.shape, y_test.shape)
# Middle: wrong split contract → ValueError in cell output
raise ValueError("expected test_size=0.20 (80/20) and random_state=42, got test_size=0.30 random_state=7")
""",
    # ending
    "evaluate": """y_pred = model.predict(X_test)

mae = mean_absolute_error(y_test, y_pred)
mse = mean_squared_error(y_test, y_pred)
r2 = r2_score(y_test, y_pred)
# Ending: RMSE never defined → NameError in cell output
metrics = pd.Series({"MAE": mae, "MSE": mse, "RMSE": rmse, "R2": r2})
display(metrics.to_frame("test_score"))
""",
}


# Wrong-assignment headings (house-price style) — identity check should Fail
WRONG_HEADINGS = {
    "# Linear Regression: Diabetes Dataset": (
        "# House Price Prediction — Feature Engineering\n\n"
        "This notebook is for a different assignment (wrong markdown headings on purpose)."
    ),
    "## 1. Imports and configuration": "## 1. Setup libraries",
    "## 2. Load the dataset": "## 2. Load housing CSV",
    "## 3. Understand the data": "## 3. Schema overview",
    "## 4. Data-quality checks": "## 4. Missing-value audit",
    "## 5. Univariate EDA": "## 5. Price distribution plots",
    "## 6. Relationships and correlation": "## 6. Feature interactions",
    "## 7. Prepare training and test data": "## 7. Train/validation split",
    "## 8. Train the model": "## 8. Fit baseline regressor",
    "## 9. Evaluate performance": "## 9. Score on holdout",
    "## 10. Diagnose predictions": "## 10. Residual diagnostics",
    "## 11. Interpret coefficients": "## 11. Feature importance",
    "## 12. Save the model and conclude": "## 12. Export artifacts",
    "### Conclusion": (
        "### Conclusion\n\n"
        "Wrong-heading synthetic notebook — title/sections do not match the diabetes assignment."
    ),
}


def _source(cell) -> str:
    source = cell.get("source", "")
    if isinstance(source, list):
        return "".join(source)
    return str(source or "")


def _set_source(cell, text: str) -> None:
    cell.source = text


def _rewrite_headings(notebook) -> None:
    for cell in notebook.cells:
        if cell.cell_type != "markdown":
            continue
        text = _source(cell)
        for old, new in WRONG_HEADINGS.items():
            if text.lstrip().startswith(old):
                # Keep any body after the first heading line when replacing section titles
                if old.startswith("###") or old.startswith("# "):
                    _set_source(cell, new if new.endswith("\n") or "\n\n" in new else new + "\n")
                else:
                    rest = text.split("\n", 1)
                    body = rest[1] if len(rest) > 1 else ""
                    _set_source(cell, new + ("\n" + body if body else "\n"))
                break


def _clear_code_outputs(notebook) -> None:
    for cell in notebook.cells:
        if cell.cell_type == "code":
            cell.outputs = []
            cell.execution_count = None


def _execute(notebook, allow_errors: bool) -> None:
    NotebookClient(
        notebook,
        timeout=120,
        kernel_name="python3",
        allow_errors=allow_errors,
        resources={"metadata": {"path": str(NOTEBOOKS_DIR)}},
    ).execute()


def build_real_errors_notebook():
    notebook = nbformat.read(REFERENCE, as_version=4)
    _clear_code_outputs(notebook)
    for cell in notebook.cells:
        if cell.cell_type == "code" and cell.get("id") in REAL_ERRORS:
            _set_source(cell, REAL_ERRORS[cell["id"]])
        elif cell.cell_type == "markdown" and _source(cell).lstrip().startswith("### Conclusion"):
            _set_source(
                cell,
                "### Conclusion\n\n"
                "Synthetic real-error notebook: NameError (start), ValueError (middle), "
                "NameError (end). Headings still match the diabetes assignment.\n",
            )
    _execute(notebook, allow_errors=True)
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    nbformat.write(notebook, OUTPUT_ERRORS)
    nbformat.write(notebook, OUTPUT_ERRORS_ALIAS)
    print(f"Created {OUTPUT_ERRORS}")
    print(f"Also wrote alias {OUTPUT_ERRORS_ALIAS}")


def build_wrong_headings_notebook():
    notebook = nbformat.read(REFERENCE, as_version=4)
    _clear_code_outputs(notebook)
    _rewrite_headings(notebook)
    _execute(notebook, allow_errors=False)
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    nbformat.write(notebook, OUTPUT_WRONG_HEADINGS)
    print(f"Created {OUTPUT_WRONG_HEADINGS}")


def main():
    build_real_errors_notebook()
    build_wrong_headings_notebook()


if __name__ == "__main__":
    main()
