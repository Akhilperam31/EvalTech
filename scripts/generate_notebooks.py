import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
NOTEBOOKS_DIR = ROOT / "notebooks"


def markdown(source):
    return {
        "cell_type": "markdown",
        "id": f"md-{hashlib.sha1(source.encode('utf-8')).hexdigest()[:12]}",
        "metadata": {},
        "source": source.splitlines(keepends=True),
    }


def code(source, cell_id):
    return {
        "cell_type": "code",
        "execution_count": None,
        "id": cell_id,
        "metadata": {},
        "outputs": [],
        "source": source.splitlines(keepends=True),
    }


def notebook(cells):
    return {
        "cells": cells,
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python", "version": "3"},
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }


sections = [
    ("# Linear Regression: Diabetes Dataset\n\nBuild and evaluate a linear regression model that predicts diabetes disease progression one year after baseline. Use `sklearn.datasets.load_diabetes` and document your observations.", None, None),
    ("## 1. Imports and configuration\n\nImport the required data, visualization, model-selection, regression, and evaluation libraries. Set a reproducible random seed where applicable.", "imports", """import warnings
warnings.filterwarnings("ignore")

import joblib
import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns
from sklearn.datasets import load_diabetes
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import train_test_split

sns.set_theme(style="whitegrid")
RANDOM_STATE = 42
"""),
    ("## 2. Load the dataset\n\nLoad the diabetes dataset as pandas objects. Create a single DataFrame named `df` containing all features and a `target` column.", "load-data", """diabetes = load_diabetes(as_frame=True)
df = diabetes.frame.copy()
print(f"Dataset shape: {df.shape}")
df.head()
"""),
    ("## 3. Understand the data\n\nDisplay the feature descriptions, dimensions, column names, data types, and descriptive statistics. Briefly state what the target represents.", "understand-data", """print(diabetes.DESCR[:1200])
print("Columns:", df.columns.tolist())
display(df.info())
df.describe().T
"""),
    ("## 4. Data-quality checks\n\nCheck for missing values and duplicate rows. Explain whether cleaning is required.", "quality", """quality_report = pd.DataFrame({
    "missing_values": df.isna().sum(),
    "unique_values": df.nunique(),
})
print("Duplicate rows:", df.duplicated().sum())
quality_report
"""),
    ("## 5. Univariate EDA\n\nPlot the target distribution and feature distributions. Comment on skew, spread, and possible outliers.", "univariate", """fig, axes = plt.subplots(1, 2, figsize=(12, 4))
sns.histplot(df["target"], kde=True, ax=axes[0], color="#167D9A")
axes[0].set_title("Target distribution")
sns.boxplot(x=df["target"], ax=axes[1], color="#E6A23C")
axes[1].set_title("Target box plot")
plt.tight_layout()
plt.show()

df.drop(columns="target").hist(figsize=(14, 10), bins=20, color="#4C78A8")
plt.suptitle("Feature distributions", y=1.02)
plt.tight_layout()
plt.show()
"""),
    ("## 6. Relationships and correlation\n\nCreate a correlation heatmap and identify the features most strongly associated with the target. Plot at least two important feature-target relationships.", "correlation", """correlation = df.corr(numeric_only=True)
plt.figure(figsize=(11, 8))
sns.heatmap(correlation, cmap="vlag", center=0, annot=True, fmt=".2f")
plt.title("Feature correlation matrix")
plt.tight_layout()
plt.show()

target_correlations = correlation["target"].drop("target").sort_values(key=abs, ascending=False)
display(target_correlations.to_frame("correlation_with_target"))

fig, axes = plt.subplots(1, 2, figsize=(12, 4))
for feature, axis in zip(target_correlations.index[:2], axes):
    sns.regplot(data=df, x=feature, y="target", ax=axis, scatter_kws={"alpha": 0.6})
    axis.set_title(f"{feature} vs target")
plt.tight_layout()
plt.show()
"""),
    ("## 7. Prepare training and test data\n\nCreate `X` and `y`, then use an 80/20 split with `random_state=42`. Report both shapes.", "split", """X = df.drop(columns="target")
y = df["target"]

X_train, X_test, y_train, y_test = train_test_split(
    X, y, test_size=0.20, random_state=RANDOM_STATE
)
print("Training shapes:", X_train.shape, y_train.shape)
print("Testing shapes:", X_test.shape, y_test.shape)
"""),
    ("## 8. Train the model\n\nFit a `LinearRegression` model named `model` using the training data.", "train", """model = LinearRegression()
model.fit(X_train, y_train)
print("Model trained successfully")
"""),
    ("## 9. Evaluate performance\n\nCreate test predictions named `y_pred`. Calculate MAE, MSE, RMSE, and R-squared. Interpret the results rather than listing numbers only.", "evaluate", """y_pred = model.predict(X_test)

mae = mean_absolute_error(y_test, y_pred)
mse = mean_squared_error(y_test, y_pred)
rmse = mse ** 0.5
r2 = r2_score(y_test, y_pred)

metrics = pd.Series({"MAE": mae, "MSE": mse, "RMSE": rmse, "R2": r2}, name="test_score")
display(metrics.to_frame())
print(f"The model explains {r2:.1%} of the variance in the held-out target values.")
"""),
    ("## 10. Diagnose predictions\n\nPlot actual versus predicted values and residuals. Comment on systematic error, unusual residuals, and model limitations.", "diagnostics", """residuals = y_test - y_pred
fig, axes = plt.subplots(1, 2, figsize=(12, 5))
sns.scatterplot(x=y_test, y=y_pred, ax=axes[0], color="#167D9A")
limits = [min(y_test.min(), y_pred.min()), max(y_test.max(), y_pred.max())]
axes[0].plot(limits, limits, "--", color="#C43C39")
axes[0].set(xlabel="Actual", ylabel="Predicted", title="Actual vs predicted")
sns.scatterplot(x=y_pred, y=residuals, ax=axes[1], color="#E6A23C")
axes[1].axhline(0, linestyle="--", color="#C43C39")
axes[1].set(xlabel="Predicted", ylabel="Residual", title="Residual plot")
plt.tight_layout()
plt.show()
"""),
    ("## 11. Interpret coefficients\n\nCreate a sorted coefficient table and explain what positive and negative coefficients mean in this standardized dataset.", "coefficients", """coefficients = pd.Series(model.coef_, index=X.columns, name="coefficient").sort_values()
display(coefficients.to_frame())
coefficients.plot(kind="barh", figsize=(8, 5), color="#4C78A8", title="Linear regression coefficients")
plt.tight_layout()
plt.show()
"""),
    ("## 12. Save the model and conclude\n\nSave the trained model as `diabetes_linear_regression.joblib`. Summarize your main findings, limitations, and one sensible next experiment.", "save", """joblib.dump(model, "diabetes_linear_regression.joblib")
print("Saved diabetes_linear_regression.joblib")
"""),
    ("### Conclusion\n\n**Key findings:** BMI and the serum measurement `s5` show strong relationships with progression. The linear model provides a useful baseline but leaves substantial variance unexplained.\n\n**Limitations:** This is a small observational dataset, linear regression assumes additive linear effects, and the result must not be treated as a clinical diagnostic tool.\n\n**Next experiment:** Compare regularized linear models and tree-based regressors using cross-validation.", None, None),
]

template_cells = []
solution_cells = []
for text, cell_id, solution in sections:
    template_cells.append(markdown(text))
    solution_cells.append(markdown(text))
    if cell_id:
        template_cells.append(code("# TODO: Write your solution here.\n", cell_id))
        solution_cells.append(code(solution, cell_id))

NOTEBOOKS_DIR.mkdir(parents=True, exist_ok=True)
(NOTEBOOKS_DIR / "diabetes_linear_regression_template.ipynb").write_text(
    json.dumps(notebook(template_cells), indent=1), encoding="utf-8"
)
(NOTEBOOKS_DIR / "diabetes_linear_regression_reference.ipynb").write_text(
    json.dumps(notebook(solution_cells), indent=1), encoding="utf-8"
)
print(f"Generated template and reference notebooks in {NOTEBOOKS_DIR}")
