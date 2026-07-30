from pathlib import Path

import nbformat
from nbclient import NotebookClient


ROOT = Path(__file__).resolve().parent.parent
NOTEBOOKS_DIR = ROOT / "notebooks"
REFERENCE = NOTEBOOKS_DIR / "diabetes_linear_regression_reference.ipynb"
OUTPUT = NOTEBOOKS_DIR / "candidate_sample_with_mistakes.ipynb"


replacements = {
    "understand-data": """print("Columns:", df.columns.tolist())
df.head()
""",
    "quality": """# Missing values are checked, but duplicate rows are overlooked.
df.isnull().sum()
""",
    "univariate": """# Only the target is explored; feature distributions and outliers are omitted.
sns.histplot(df["target"], kde=True)
plt.title("Target distribution")
plt.show()
""",
    "correlation": """# The heatmap is created, but important target relationships are not identified.
correlation = df.corr(numeric_only=True)
sns.heatmap(correlation, cmap="coolwarm")
plt.title("Correlation matrix")
plt.show()
""",
    "split": """X = df.drop(columns="target")
y = df["target"]

# Mistake: the requested 80/20 split and random_state=42 are not used.
X_train, X_test, y_train, y_test = train_test_split(
    X, y, test_size=0.30, random_state=7
)
print("Training shapes:", X_train.shape, y_train.shape)
print("Testing shapes:", X_test.shape, y_test.shape)
""",
    "evaluate": """y_pred = model.predict(X_test)

mae = mean_absolute_error(y_test, y_pred)
mse = mean_squared_error(y_test, y_pred)
# Mistake: RMSE should be the square root of MSE.
rmse = mse
r2 = r2_score(y_test, y_pred)

metrics = pd.Series({"MAE": mae, "MSE": mse, "RMSE": rmse, "R2": r2})
display(metrics.to_frame("test_score"))
print("The model is highly accurate.")
""",
    "diagnostics": """# Mistake: residual direction is reversed and actual-vs-predicted is omitted.
residuals = y_pred - y_test
sns.scatterplot(x=y_pred, y=residuals)
plt.axhline(0, linestyle="--", color="red")
plt.xlabel("Predicted")
plt.ylabel("Residual")
plt.title("Residual plot")
plt.show()
""",
    "coefficients": """# Mistake: absolute values remove the coefficient direction.
coefficients = pd.Series(abs(model.coef_), index=X.columns, name="coefficient")
display(coefficients.sort_values(ascending=False).to_frame())
""",
}


notebook = nbformat.read(REFERENCE, as_version=4)
for cell in notebook.cells:
    if cell.cell_type == "code":
        cell.outputs = []
        cell.execution_count = None
        if cell.id in replacements:
            cell.source = replacements[cell.id]
    elif cell.cell_type == "markdown" and cell.source.startswith("### Conclusion"):
        cell.source = """### Conclusion

The model is accurate and ready for medical use. There are no important limitations.
"""

NOTEBOOKS_DIR.mkdir(parents=True, exist_ok=True)
NotebookClient(
    notebook,
    timeout=120,
    kernel_name="python3",
    resources={"metadata": {"path": str(NOTEBOOKS_DIR)}},
).execute()
nbformat.write(notebook, OUTPUT)
print(f"Created and executed {OUTPUT}")
