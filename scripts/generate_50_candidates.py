import copy
import tempfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import nbformat
from nbclient import NotebookClient


ROOT = Path(__file__).resolve().parent.parent
REFERENCE = ROOT / "notebooks" / "diabetes_linear_regression_reference.ipynb"
OUTPUT_DIR = ROOT / "samples" / "candidates"


SPLIT_MISTAKE = """X = df.drop(columns="target")
y = df["target"]
X_train, X_test, y_train, y_test = train_test_split(
    X, y, test_size=0.30, random_state=7
)
print("Training shapes:", X_train.shape, y_train.shape)
print("Testing shapes:", X_test.shape, y_test.shape)
"""

RMSE_MISTAKE = """y_pred = model.predict(X_test)
mae = mean_absolute_error(y_test, y_pred)
mse = mean_squared_error(y_test, y_pred)
rmse = mse  # Incorrect: the square root is missing.
r2 = r2_score(y_test, y_pred)
metrics = pd.Series({"MAE": mae, "MSE": mse, "RMSE": rmse, "R2": r2})
display(metrics.to_frame("test_score"))
"""

GRAPH_MISTAKES = {
    "univariate": """sns.histplot(df["target"], kde=True)
plt.title("Target distribution")
plt.show()
""",
    "correlation": """correlation = df.corr(numeric_only=True)
sns.heatmap(correlation, cmap="coolwarm")
plt.title("Correlation matrix")
plt.show()
""",
    "diagnostics": """residuals = y_test - y_pred
sns.scatterplot(x=y_pred, y=residuals)
plt.axhline(0, linestyle="--", color="red")
plt.title("Residual plot")
plt.show()
""",
    "coefficients": """coefficients = pd.Series(model.coef_, index=X.columns, name="coefficient")
display(coefficients.sort_values().to_frame())
""",
}


def candidate_variant(number):
    if number <= 10:
        return "correct"
    if number <= 20:
        return "split_mistake"
    if number <= 30:
        return "rmse_mistake"
    if number <= 40:
        return "graph_mistakes"
    return "combined_mistakes"


def build_candidate(number, reference):
    notebook = copy.deepcopy(reference)
    variant = candidate_variant(number)
    for cell in notebook.cells:
        if cell.cell_type != "code":
            continue
        cell.outputs = []
        cell.execution_count = None
        if variant in {"split_mistake", "combined_mistakes"} and cell.id == "split":
            cell.source = SPLIT_MISTAKE
        if variant in {"rmse_mistake", "combined_mistakes"} and cell.id == "evaluate":
            cell.source = RMSE_MISTAKE
        if variant in {"graph_mistakes", "combined_mistakes"} and cell.id in GRAPH_MISTAKES:
            cell.source = GRAPH_MISTAKES[cell.id]
    notebook.metadata["candidate"] = {"id": f"candidate_{number:03d}", "variant": variant}
    return notebook, variant


def execute_candidate(number):
    reference = nbformat.read(REFERENCE, as_version=4)
    notebook, variant = build_candidate(number, reference)
    output_path = OUTPUT_DIR / f"candidate_{number:03d}_{variant}.ipynb"
    with tempfile.TemporaryDirectory(prefix=f"candidate-{number:03d}-") as temp_dir:
        NotebookClient(
            notebook,
            timeout=120,
            kernel_name="python3",
            resources={"metadata": {"path": temp_dir}},
        ).execute()
    nbformat.write(notebook, output_path)
    return output_path.name


def main():
    OUTPUT_DIR.mkdir(exist_ok=True)
    completed = []
    with ProcessPoolExecutor(max_workers=4) as executor:
        futures = {executor.submit(execute_candidate, number): number for number in range(1, 51)}
        for future in as_completed(futures):
            number = futures[future]
            try:
                completed.append(future.result())
                print(f"Completed {len(completed)}/50: candidate {number:03d}")
            except Exception as exc:
                print(f"Failed candidate {number:03d}: {exc}")
                raise
    print(f"Created {len(completed)} executed notebooks in {OUTPUT_DIR}")


if __name__ == "__main__":
    main()
