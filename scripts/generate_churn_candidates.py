"""Generate synthetic Customer Churn EDA candidate notebooks for grader demos.

Layout (samples/churn_candidates/) — 40 notebooks:
  01–05  correct
  06–08  wrong_headings
  09–11  error_start        (NameError in load-data)
  12–14  error_middle       (ValueError in remove-duplicates)
  15–17  error_end          (NameError in multivariate)
  18–20  fill_mistake
  21–22  duplicates_mistake
  23–25  graph_mistakes
  26–28  outlier_mistake
  29–31  binning_mistake
  32–34  corr_mistake
  35–40  combined_mistakes
"""

from __future__ import annotations

import copy
import re
import shutil
import tempfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import nbformat
from nbclient import NotebookClient


ROOT = Path(__file__).resolve().parent.parent
REFERENCE = ROOT / "notebooks" / "customer_churn_eda_reference.ipynb"
DATA_DIR = ROOT / "data"
NOTEBOOKS_DIR = ROOT / "notebooks"
OUTPUT_DIR = ROOT / "samples" / "churn_candidates"
TOTAL = 40

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


# --- Intentional cell mistakes -------------------------------------------------

ERROR_START = """df = pd.read_csv("customer_churn.csv")
raw_shape = df.shape
print("Rows:", raw_shape[0], "| Columns:", raw_shape[1])
print("\\nColumn names:\\n", df.columns.tolist())
df.head()
# Beginning: undefined variable → NameError in cell output
print(raw_shape_typo)
"""

ERROR_MIDDLE = """n_dupes = int(df.duplicated().sum())
print(f"Duplicate rows: {n_dupes}")

df = df.drop_duplicates().reset_index(drop=True)
print(f"Shape after dropping duplicates: {df.shape}")
# Middle: explicit ValueError in cell output
raise ValueError(f"expected 500 rows after dedupe for grading, inspect shape {df.shape}")
"""

ERROR_END = """multi_cols = [
    "churn_flag", "tenure_months", "monthly_charges", "total_charges",
    "age", "num_support_tickets",
]
multi_corr = df[multi_cols].corr(numeric_only=True)

plt.figure(figsize=(8, 6))
sns.heatmap(multi_corr, annot=True, fmt=".2f", cmap="coolwarm", center=0, square=True, linewidths=0.4)
plt.title("Multivariate Heatmap — Feature Correlations")
plt.tight_layout()
plt.show()

# Ending: top_corr never defined → NameError in cell output
print("Strongest |corr| with churn_flag:")
print(top_corr_with_churn)
"""

FILL_MISTAKE = """# Mistake: print NA columns but never fill them
print("Numeric NA cols:", num_cols_with_na)
print("Categorical NA cols:", cat_cols_with_na)
print("Skipping fill — leaving missing values in place.")
print("Remaining nulls:", int(df.isnull().sum().sum()))
"""

DUPLICATES_MISTAKE = """n_dupes = int(df.duplicated().sum())
print(f"Duplicate rows: {n_dupes}")
# Mistake: duplicates are counted but not removed
print(f"Shape left unchanged: {df.shape}")
"""

GRAPH_MISTAKE_UNIVARIATE = """# Incomplete univariate EDA — only churn counts
sns.countplot(data=df, x="churn")
plt.title("Churn Distribution")
plt.show()
"""

GRAPH_MISTAKE_BIVARIATE = """# Mistake: skipped bivariate plots
print("Skipping bivariate charts for this submission.")
"""

OUTLIER_MISTAKE = """def iqr_outliers(series):
    q1, q3 = series.quantile(0.25), series.quantile(0.75)
    iqr = q3 - q1
    # Mistake: wrong fence multiplier (3.0 instead of 1.5) → wrong mask count
    lower, upper = q1 - 3.0 * iqr, q3 + 3.0 * iqr
    mask = (series < lower) | (series > upper)
    return mask, lower, upper

df_before_outliers = df.copy()
outlier_cols = ["monthly_charges", "total_charges", "tenure_months", "age"]

fig, axes = plt.subplots(1, 4, figsize=(16, 4))
for ax, col in zip(axes, outlier_cols):
    sns.boxplot(y=df[col], ax=ax)
    ax.set_title(col)
plt.suptitle("Box Plots — Outlier Detection", y=1.02)
plt.tight_layout()
plt.show()

for col in outlier_cols:
    mask, lo, hi = iqr_outliers(df[col])
    z = np.abs((df[col] - df[col].mean()) / df[col].std())
    print(f"{col}: IQR outliers={int(mask.sum())} (bounds {lo:.0f}–{hi:.0f}) | Z>|3|={int((z > 3).sum())}")

outliers_iqr_mask, lo_mc, hi_mc = iqr_outliers(df["monthly_charges"])
print(f"\\nmonthly_charges IQR mask True count: {int(outliers_iqr_mask.sum())}")

# Mistake: drop outliers instead of capping → fewer than 500 rows
df = df.loc[~outliers_iqr_mask].reset_index(drop=True)
print("Shape after DROPPING outliers (should have capped):", df.shape)
"""

BINNING_MISTAKE = """# Mistake: wrong cut points and labels (not Young/Adult/Mid-age/Senior)
df["age_bin"] = pd.cut(
    df["age"],
    bins=[0, 25, 50, 100],
    labels=["Junior", "Middle", "Elder"],
)
age_bin = df["age_bin"]

df["tenure_bin"] = pd.cut(
    df["tenure_months"],
    bins=[-1, 24, 200],
    labels=["short", "long"],
)

print("Age bin counts:")
print(age_bin.value_counts().sort_index())
print("\\nTenure bin counts:")
print(df["tenure_bin"].value_counts().sort_index())
display(df[["age", "age_bin", "tenure_months", "tenure_bin"]].head())
"""

CORR_MISTAKE = """# Mistake: too few features + unsorted correlation ranking
multi_cols = ["churn_flag", "tenure_months", "age"]
multi_corr = df[multi_cols].corr(numeric_only=True)

plt.figure(figsize=(5, 4))
sns.heatmap(multi_corr, annot=True, fmt=".2f", cmap="viridis")
plt.title("Incomplete Correlation Matrix")
plt.tight_layout()
plt.show()

# Not absolute-sorted / wrong length vs expected top-5 ranking
top_corr_with_churn = multi_corr["churn_flag"].drop("churn_flag").round(3)
print("Correlations with churn_flag (unsorted, incomplete):")
print(top_corr_with_churn)
"""

WRONG_TITLE = "# House Price Prediction — Feature Engineering\n\nWrong-assignment headings on purpose (not the churn EDA notebook)."

WRONG_SECTION_MAP = {
    "## 0. Imports": "## 0. Setup libraries",
    "## 1. Load Dataset": "## 1. Load housing CSV",
    "## 2. Inspect the Data": "## 2. Schema overview",
    "## 3. Handle Missing Values": "## 3. Missing-value audit",
    "## 4. Duplicate Records": "## 4. Deduplicate listings",
    "## 5. Convert Data Types": "## 5. Cast dtypes",
    "## 6. Summary Statistics": "## 6. Describe prices",
    "## 7. Detect Outliers (IQR & Z-score)": "## 7. Price outliers",
    "## 8. Binning": "## 8. Bucket ages",
    "## 9. Univariate Analysis": "## 9. Single-variable plots",
    "## 10. Bivariate Analysis": "## 10. Pairwise plots",
    "## 11. Multivariate Analysis": "## 11. Correlation heatmaps",
    "## 12. KEY FINDINGS — answer in markdown": "## 12. Write-up",
}


def cell_source(cell) -> str:
    source = cell.get("source", "")
    if isinstance(source, list):
        return "".join(source)
    return str(source or "")


def set_source(cell, text: str) -> None:
    cell.source = text


def candidate_variant(number: int) -> str:
    if number <= 5:
        return "correct"
    if number <= 8:
        return "wrong_headings"
    if number <= 11:
        return "error_start"
    if number <= 14:
        return "error_middle"
    if number <= 17:
        return "error_end"
    if number <= 20:
        return "fill_mistake"
    if number <= 22:
        return "duplicates_mistake"
    if number <= 25:
        return "graph_mistakes"
    if number <= 28:
        return "outlier_mistake"
    if number <= 31:
        return "binning_mistake"
    if number <= 34:
        return "corr_mistake"
    return "combined_mistakes"


def rewrite_wrong_headings(notebook) -> None:
    for cell in notebook.cells:
        if cell.cell_type != "markdown":
            continue
        text = cell_source(cell)
        stripped = text.lstrip()
        if stripped.startswith("# Customer Churn Prediction"):
            set_source(cell, WRONG_TITLE + "\n")
            continue
        for old, new in WRONG_SECTION_MAP.items():
            if stripped.startswith(old):
                rest = text.split("\n", 1)
                body = rest[1] if len(rest) > 1 else ""
                set_source(cell, new + ("\n" + body if body else "\n"))
                break


def apply_variant(notebook, variant: str) -> None:
    for cell in notebook.cells:
        if cell.cell_type != "code":
            continue
        cell.outputs = []
        cell.execution_count = None
        cid = cell.get("id")

        if variant == "error_start" and cid == "load-data":
            set_source(cell, ERROR_START)
        elif variant == "error_middle" and cid == "remove-duplicates":
            set_source(cell, ERROR_MIDDLE)
        elif variant == "error_end" and cid == "multivariate":
            set_source(cell, ERROR_END)
        elif variant == "fill_mistake" and cid == "fill-missing":
            set_source(cell, FILL_MISTAKE)
        elif variant == "duplicates_mistake" and cid == "remove-duplicates":
            set_source(cell, DUPLICATES_MISTAKE)
        elif variant == "graph_mistakes":
            if cid == "univariate":
                set_source(cell, GRAPH_MISTAKE_UNIVARIATE)
            elif cid in {"bivariate-num-num", "bivariate-num-cat", "bivariate-cat-cat"}:
                set_source(cell, GRAPH_MISTAKE_BIVARIATE)
        elif variant == "outlier_mistake" and cid == "outliers":
            set_source(cell, OUTLIER_MISTAKE)
        elif variant == "binning_mistake" and cid == "binning":
            set_source(cell, BINNING_MISTAKE)
        elif variant == "corr_mistake" and cid == "multivariate":
            set_source(cell, CORR_MISTAKE)
        elif variant == "combined_mistakes":
            if cid == "fill-missing":
                set_source(cell, FILL_MISTAKE)
            elif cid == "remove-duplicates":
                set_source(cell, DUPLICATES_MISTAKE)
            elif cid == "outliers":
                set_source(cell, OUTLIER_MISTAKE)
            elif cid == "binning":
                set_source(cell, BINNING_MISTAKE)
            elif cid == "univariate":
                set_source(cell, GRAPH_MISTAKE_UNIVARIATE)
            elif cid == "multivariate":
                set_source(cell, CORR_MISTAKE)

    if variant == "wrong_headings":
        rewrite_wrong_headings(notebook)


def build_candidate(number: int, reference):
    notebook = copy.deepcopy(reference)
    variant = candidate_variant(number)
    apply_variant(notebook, variant)
    notebook.metadata["candidate"] = {
        "id": f"churn_candidate_{number:03d}",
        "variant": variant,
        "assignment": "customer_churn_eda",
    }
    return notebook, variant


def _data_path() -> Path:
    if (NOTEBOOKS_DIR / "customer_churn.csv").exists():
        return NOTEBOOKS_DIR
    return DATA_DIR


def execute_candidate(number: int) -> str:
    reference = nbformat.read(REFERENCE, as_version=4)
    notebook, variant = build_candidate(number, reference)
    output_path = OUTPUT_DIR / f"churn_candidate_{number:03d}_{variant}.ipynb"
    allow_errors = variant.startswith("error_")
    data_path = _data_path()

    with tempfile.TemporaryDirectory(prefix=f"churn-cand-{number:03d}-") as temp_dir:
        csv_src = data_path / "customer_churn.csv"
        if csv_src.exists():
            shutil.copy2(csv_src, Path(temp_dir) / "customer_churn.csv")
        NotebookClient(
            notebook,
            timeout=180,
            kernel_name="python3",
            allow_errors=allow_errors,
            resources={"metadata": {"path": temp_dir}},
        ).execute()

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    nbformat.write(notebook, output_path)
    return output_path.name


def main():
    if not REFERENCE.exists():
        raise SystemExit(f"Missing reference notebook: {REFERENCE}")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    for old in OUTPUT_DIR.glob("churn_candidate_*.ipynb"):
        old.unlink()

    completed = []
    with ProcessPoolExecutor(max_workers=4) as executor:
        futures = {executor.submit(execute_candidate, n): n for n in range(1, TOTAL + 1)}
        for future in as_completed(futures):
            number = futures[future]
            try:
                name = future.result()
                completed.append(name)
                print(f"Completed {len(completed)}/{TOTAL}: {name}")
            except Exception as exc:
                print(f"Failed churn_candidate_{number:03d}: {exc}")
                raise

    print(f"\nCreated {len(completed)} notebooks in {OUTPUT_DIR}")
    by_variant: dict[str, int] = {}
    for name in sorted(completed):
        parts = name.replace(".ipynb", "").split("_")
        variant = "_".join(parts[3:]) if len(parts) > 3 else parts[-1]
        by_variant[variant] = by_variant.get(variant, 0) + 1
    for variant, count in sorted(by_variant.items()):
        print(f"  {variant}: {count}")


if __name__ == "__main__":
    main()
