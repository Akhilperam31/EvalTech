"""Generate customer-churn EDA template/reference notebooks.

Structure mirrors the taught house_price_eda.ipynb workflow, applied to churn prediction.
"""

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


# Each section: (markdown_for_template_and_ref, cell_id or None, solution_code or None)
# Template gets TODO; reference gets solution_code.
sections = [
    (
        """# Customer Churn Prediction — Exploratory Data Analysis

**Objective:** Understand which customers are likely to churn from property/telecom-style features.  
**Target variable:** `churn` (`Yes` / `No`)  
**Context:** Messy customer data loaded from CSV for practicing a full EDA workflow end to end (same step pattern as the house-price EDA session).

### How to use this notebook
Work top to bottom. Each numbered step has:
1. A short **why** (purpose of the step)
2. Code that performs the step (fill every `# TODO` cell)
3. Space for insights at the end

| Step | Focus |
|------|--------|
| 1–2 | Load / inspect |
| 3–5 | Missing values, duplicates, dtypes |
| 6–7 | Summaries & outliers |
| 8 | Binning (after outliers) |
| 9–11 | Uni / bi / multivariate visuals |
| 12 | Key findings (markdown) |

**Dataset file:** `customer_churn.csv` (same folder as this notebook).

**Required names for grading:** `df`, `raw_shape`, `missing_df`, `num_cols_with_na`, `cat_cols_with_na`, `df_before_outliers`, `outliers_iqr_mask`, `age_bin`, `corr_matrix`, `multi_corr`, `top_corr_with_churn`
""",
        None,
        None,
    ),
    (
        """## 0. Imports

Import numpy, pandas, matplotlib, seaborn, and display helpers.""",
        "imports",
        """import warnings
warnings.filterwarnings("ignore")

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns
from IPython.display import display

sns.set_theme(style="whitegrid")
""",
    ),
    (
        """## 1. Load Dataset

### Why this step
EDA starts with data on disk. Load `customer_churn.csv` so the rest of the notebook mirrors a real workflow: read a file, then clean and plot.

### What the code does
1. Reads the CSV with `pd.read_csv` into **`df`**.
2. Prints shape and column names, then shows the first few rows.""",
        "load-data",
        """df = pd.read_csv("customer_churn.csv")
raw_shape = df.shape
print("Rows:", raw_shape[0], "| Columns:", raw_shape[1])
print("\\nColumn names:\\n", df.columns.tolist())
df.head()
""",
    ),
    (
        """## 2. Inspect the Data

### Why this step
Never clean or model blind. First look at samples and types so you know what each column is and whether missing values already appear.

### What the code does
- `head()` / `tail()`: first and last rows
- `dtypes`: int / float / object
- `info()`: non-null counts and memory""",
        "inspect-data",
        """display(df.head())
display(df.tail())
print("\\nData types:")
print(df.dtypes)

print("\\nInfo:")
df.info()
""",
    ),
    (
        """## 3. Handle Missing Values

### Why this step
Models and many aggregations fail or become biased when NaNs remain. Find gaps first, then choose a fill strategy that matches each column type.

### 3a. Count nulls
Create **`missing_df`** with columns `Missing` and `Percent`, filtered to columns that have nulls, sorted descending.""",
        "missing-table",
        """missing = df.isnull().sum()
missing_pct = (missing / len(df) * 100).round(2)
missing_df = pd.DataFrame({"Missing": missing, "Percent": missing_pct})
missing_df = missing_df[missing_df["Missing"] > 0].sort_values("Missing", ascending=False)
print(missing_df)
""",
    ),
    (
        """### 3b. Inspect numeric missing values (skew → mean vs median)

For skewed numerics prefer **median**; for roughly symmetric prefer **mean**.

Print **`num_cols_with_na`** and **`cat_cols_with_na`**.  
Plot a histogram for a skewed numeric column with nulls (e.g. `monthly_charges`) and print mean / median / mode.""",
        "inspect-numeric-missing",
        """num_cols_with_na = list(
    df.select_dtypes(include=[np.number]).columns[df.select_dtypes(include=[np.number]).isnull().any()]
)
cat_cols_with_na = list(
    df.select_dtypes(include=["object"]).columns[df.select_dtypes(include=["object"]).isnull().any()]
)
print("Numeric cols with NA:", num_cols_with_na)
print("Categorical cols with NA:", cat_cols_with_na)

# Demonstrate mean / median / mode on a skewed numeric column
col = "monthly_charges"
series = df[col].dropna()
mean_v, median_v, mode_v = series.mean(), series.median(), series.mode().iloc[0]
print(f"\\n{col} center measures:")
print(f"  Mean   = {mean_v:,.2f}")
print(f"  Median = {median_v:,.2f}")
print(f"  Mode   = {mode_v:,.2f}")
print(f"  Skew   = {series.skew():.3f}")
print("If |skew| is high (mean pulled by outliers), prefer MEDIAN to fill.")

fig, ax = plt.subplots(figsize=(9, 4))
ax.hist(series, bins=30, color="#5B8FA8", edgecolor="white", alpha=0.9)
ax.axvline(median_v, color="#F9A825", lw=2.5, label=f"Median = {median_v:,.1f}")
ax.axvline(mean_v, color="#C62828", lw=2.5, label=f"Mean = {mean_v:,.1f}")
ax.set_title(f"{col}: mean vs median (skew check)")
ax.legend()
plt.tight_layout()
plt.show()
""",
    ),
    (
        """### 3c. Inspect categorical missing values

For each categorical column with nulls, print the **mode** and **unique values**.""",
        "inspect-categorical-missing",
        """for col in cat_cols_with_na:
    mode_val = df[col].mode(dropna=True).iloc[0]
    print(f"\\n=== {col} ===")
    print("Mode:", mode_val)
    print("Unique:", df[col].dropna().unique().tolist())
    print(df[col].value_counts(dropna=False))
""",
    ),
    (
        """### 3d. Fill missing values

Fill in place on **`df`**:
- Numeric: **median** when `|skew| > 0.5`, else **mean**
- Categorical: **mode**
- Any leftover numeric NaNs: `ffill` then `bfill`
- Verify remaining missing count is **0**""",
        "fill-missing",
        """for col in num_cols_with_na:
    skew_val = float(df[col].dropna().skew())
    if abs(skew_val) > 0.5:
        fill_val = df[col].median()
        strategy = "median"
    else:
        fill_val = df[col].mean()
        strategy = "mean"
    df[col] = df[col].fillna(fill_val)
    print(f"{col}: filled with {strategy} = {fill_val:.2f} (skew={skew_val:.3f})")

for col in df.select_dtypes(include=[np.number]).columns:
    if df[col].isnull().any():
        print(f"{col}: remaining NaNs filled with ffill then bfill")
        df[col] = df[col].ffill().bfill()

for col in cat_cols_with_na:
    mode_val = df[col].mode(dropna=True).iloc[0]
    df[col] = df[col].fillna(mode_val)
    print(f"{col}: filled with MODE = '{mode_val}'")

for col in df.select_dtypes(include=["object"]).columns:
    if df[col].isnull().any():
        mode_val = df[col].mode()[0]
        df[col] = df[col].fillna(mode_val)
        print(f"{col}: filled with MODE = '{mode_val}'")

print("\\nRemaining missing values:", int(df.isnull().sum().sum()))
""",
    ),
    (
        """## 4. Duplicate Records

### Why this step
Exact duplicate rows overweight the same customer in averages, correlations, and model training.

### What the code does
Count duplicates with `duplicated()`, then remove them with `drop_duplicates()` and reset the index.""",
        "remove-duplicates",
        """n_dupes = int(df.duplicated().sum())
print(f"Duplicate rows: {n_dupes}")

df = df.drop_duplicates().reset_index(drop=True)
print(f"Shape after dropping duplicates: {df.shape}")
""",
    ),
    (
        """### Check remaining nulls

Re-check before type casting. If any null rows remain, drop them.""",
        "final-null-check",
        """print("Nulls per column before final cleanup:")
print(df.isnull().sum()[df.isnull().sum() > 0])

rows_before = len(df)
null_rows = int(df.isnull().any(axis=1).sum())
print(f"\\nRows with at least one null: {null_rows}")

if null_rows > 0:
    df = df.dropna().reset_index(drop=True)
    print(f"Dropped {rows_before - len(df)} rows with remaining nulls.")
else:
    print("No remaining nulls — nothing to drop.")

print(f"Shape after null check: {df.shape}")
print("Total nulls now:", int(df.isnull().sum().sum()))
""",
    ),
    (
        """## 5. Convert Data Types

### Why this step
Correct types unlock groupbys and integer summaries. Wrong types (e.g. labels as plain object only) make analysis harder.

### What the code does
- Cast label columns to `category`
- Cast whole-number-ish numerics to int where safe
- Create **`churn_flag`** (Yes→1, No→0) for later correlation

Binning comes **after** outlier handling (Step 8).""",
        "convert-types",
        """print("Before conversions:\\n")
print(df.dtypes)

cat_cols = ["contract_type", "internet_service", "payment_method", "gender", "partner", "churn"]
for c in cat_cols:
    df[c] = df[c].astype("category")

int_cols = ["age", "tenure_months", "num_support_tickets"]
for c in int_cols:
    df[c] = df[c].round().astype(int)

df["churn_flag"] = (df["churn"].astype(str) == "Yes").astype(int)

print("\\nAfter conversions:\\n")
print(df.dtypes)
display(df[["age", "tenure_months", "churn", "churn_flag"]].head())
""",
    ),
    (
        """## 6. Summary Statistics

### Why this step
Summaries describe center, spread, and range before plotting. Large mean–median gaps hint at skew.

### What the code does
- `describe()` for numerics
- Mean / median / mode table for skewed columns
- Value counts for key categoricals""",
        "describe-stats",
        """num_cols = df.select_dtypes(include=[np.number]).columns.drop("churn_flag", errors="ignore")

display(df[num_cols].describe().T.round(2))

skew_cols = ["monthly_charges", "total_charges", "tenure_months", "age"]
center = pd.DataFrame({
    "mean": df[skew_cols].mean(),
    "median": df[skew_cols].median(),
    "mode": df[skew_cols].mode().iloc[0],
})
center["mean_minus_median"] = center["mean"] - center["median"]
center["skew_hint"] = np.where(
    center["mean_minus_median"] > 0, "right-skewed -> prefer median",
    np.where(center["mean_minus_median"] < 0, "left-skewed", "approx symmetric"),
)
print("\\nMean vs Median vs Mode (skew check):")
display(center.round(2))

print("\\nCategorical value counts (sample):")
for c in ["contract_type", "internet_service", "churn"]:
    print(f"\\n{c}:\\n", df[c].value_counts())
""",
    ),
    (
        """## 7. Detect Outliers (IQR & Z-score)

### Why this step
Extreme `monthly_charges` can distort means and correlations. Detect candidates, then **cap (winsorize)** like the house-price notebook (keep rows, reduce extreme pull).

### What the code does
1. Save **`df_before_outliers`**
2. Box plots + IQR / Z-score counts
3. Build **`outliers_iqr_mask`** for `monthly_charges`
4. Cap `monthly_charges` (and `total_charges`) at IQR fences""",
        "outliers",
        """def iqr_outliers(series):
    q1, q3 = series.quantile(0.25), series.quantile(0.75)
    iqr = q3 - q1
    lower, upper = q1 - 1.5 * iqr, q3 + 1.5 * iqr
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

# Cap (winsorize) — keep all customers, reduce extreme pull
for col in ["monthly_charges", "total_charges"]:
    _, lo, hi = iqr_outliers(df[col])
    before = int(((df[col] < lo) | (df[col] > hi)).sum())
    df[col] = df[col].clip(lower=lo, upper=hi)
    print(f"Capped {col}: {before} values clipped to [{lo:.0f}, {hi:.0f}]")

print("Shape after capping (rows kept):", df.shape)
""",
    ),
    (
        """## 8. Binning

### Why this step
After outliers are handled, turn continuous fields into interpretable categories for group analysis (same idea as engineered features in the house-price EDA session).

### What the code does
Create **`age_bin`** and `tenure_bin`, then show value counts.""",
        "binning",
        """df["age_bin"] = pd.cut(
    df["age"],
    bins=[17, 30, 45, 60, 120],
    labels=["Young", "Adult", "Mid-age", "Senior"],
)
age_bin = df["age_bin"]

df["tenure_bin"] = pd.cut(
    df["tenure_months"],
    bins=[-1, 12, 24, 48, 200],
    labels=["0-12m", "13-24m", "25-48m", "49m+"],
)

print("Age bin counts:")
print(age_bin.value_counts().sort_index())
print("\\nTenure bin counts:")
print(df["tenure_bin"].value_counts().sort_index())
display(df[["age", "age_bin", "tenure_months", "tenure_bin"]].head())
""",
    ),
    (
        """## 9. Univariate Analysis

### Why this step
Study **one variable at a time** first — shape, typical ranges, and category balance — before relating variables to each other.""",
        "univariate",
        """fig, axes = plt.subplots(2, 2, figsize=(12, 8))

sns.histplot(df["monthly_charges"], kde=True, ax=axes[0, 0], color="steelblue")
axes[0, 0].set_title("Monthly Charges Distribution")

sns.histplot(df["tenure_months"], kde=True, ax=axes[0, 1], color="teal")
axes[0, 1].set_title("Tenure (months)")

sns.countplot(data=df, x="churn", ax=axes[1, 0], palette="Set2")
axes[1, 0].set_title("Churn Distribution")

df["contract_type"].value_counts().plot.pie(autopct="%1.1f%%", ax=axes[1, 1], ylabel="")
axes[1, 1].set_title("Contract Type Share")

plt.tight_layout()
plt.show()

fig, axes = plt.subplots(1, 3, figsize=(14, 4))
sns.countplot(data=df, x="internet_service", ax=axes[0], palette="Set2")
axes[0].set_title("Internet Service")
axes[0].tick_params(axis="x", rotation=20)

sns.countplot(data=df, x="age_bin", ax=axes[1], palette="Set2")
axes[1].set_title("Age Bin")

sns.histplot(df["num_support_tickets"], bins=8, ax=axes[2], color="coral")
axes[2].set_title("Support Tickets")

plt.tight_layout()
plt.show()

print("Churn rate:", round((df["churn"].astype(str) == "Yes").mean(), 3))
""",
    ),
    (
        """## 10. Bivariate Analysis

### Why this step
Bivariate = relationship between **two** variables — where you find predictors of `churn`.

Split by types:
- **Numerical vs Numerical** — scatter / correlation
- **Numerical vs Categorical** — box / violin / bar
- **Categorical vs Categorical** — crosstab / stacked bar / heatmap""",
        None,
        None,
    ),
    (
        """### Numerical vs Numerical

Scatter plots and Pearson correlation with `churn_flag`.""",
        "bivariate-num-num",
        """fig, axes = plt.subplots(1, 2, figsize=(12, 5))

sns.scatterplot(
    data=df, x="tenure_months", y="monthly_charges", hue="churn",
    alpha=0.55, ax=axes[0],
)
axes[0].set_title("Tenure vs Monthly Charges (by churn)")

sns.scatterplot(
    data=df, x="total_charges", y="monthly_charges", alpha=0.4, ax=axes[1], color="darkorange",
)
axes[1].set_title("Total Charges vs Monthly Charges")

plt.tight_layout()
plt.show()

corr_features = [
    "churn_flag", "tenure_months", "monthly_charges", "total_charges",
    "age", "num_support_tickets",
]
corr_matrix = df[corr_features].corr(numeric_only=True)
print("Pearson correlations with churn_flag:")
print(corr_matrix["churn_flag"].drop("churn_flag").sort_values(key=abs, ascending=False).round(3))
""",
    ),
    (
        """### Numerical vs Categorical

Compare charges / tenure across churn and contract groups.""",
        "bivariate-num-cat",
        """fig, axes = plt.subplots(1, 3, figsize=(15, 4))

sns.boxplot(data=df, x="churn", y="monthly_charges", ax=axes[0], palette="Set2")
axes[0].set_title("Monthly Charges by Churn")

sns.violinplot(data=df, x="churn", y="tenure_months", ax=axes[1], inner="quartile", palette="Set2")
axes[1].set_title("Tenure by Churn")

sns.boxplot(data=df, x="contract_type", y="monthly_charges", ax=axes[2], palette="Set2")
axes[2].set_title("Monthly Charges by Contract")
axes[2].tick_params(axis="x", rotation=20)

plt.tight_layout()
plt.show()

contract_churn = df.groupby("contract_type", observed=True)["churn_flag"].mean().sort_values()
print("Churn rate by contract_type:")
print(contract_churn.round(3))
""",
    ),
    (
        """### Categorical vs Categorical

Crosstabs, stacked bars, and heatmaps for category mixes vs churn.""",
        "bivariate-cat-cat",
        """ct = pd.crosstab(df["contract_type"], df["churn"])
ct_pct = pd.crosstab(df["contract_type"], df["churn"], normalize="index").round(3)
print("Counts:")
display(ct)
print("Row proportions:")
display(ct_pct)

ct_plot = pd.crosstab(df["internet_service"], df["churn"])
ct_plot.plot(kind="bar", stacked=True, figsize=(8, 4), colormap="Set2")
plt.title("Internet Service vs Churn (Stacked Bar)")
plt.xticks(rotation=20)
plt.tight_layout()
plt.show()

ct_heat = pd.crosstab(df["age_bin"], df["churn"], normalize="index")
plt.figure(figsize=(6, 4))
sns.heatmap(ct_heat, annot=True, cmap="YlOrRd", fmt=".2f")
plt.title("Heatmap: age_bin x churn (row %)")
plt.tight_layout()
plt.show()
""",
    ),
    (
        """## 11. Multivariate Analysis

### Why this step
Look at **three or more** signals together — closer to how churn really works (tenure + charges + tickets, etc.).

1. **Heatmap** — many numeric correlations at once (`multi_corr`)
2. **Bubble chart** — scatter with size + color""",
        "multivariate",
        """multi_cols = [
    "churn_flag", "tenure_months", "monthly_charges", "total_charges",
    "age", "num_support_tickets",
]
multi_corr = df[multi_cols].corr(numeric_only=True)

plt.figure(figsize=(8, 6))
sns.heatmap(multi_corr, annot=True, fmt=".2f", cmap="coolwarm", center=0, square=True, linewidths=0.4)
plt.title("Multivariate Heatmap — Feature Correlations")
plt.tight_layout()
plt.show()

top_corr_with_churn = (
    multi_corr["churn_flag"]
    .drop("churn_flag")
    .abs()
    .sort_values(ascending=False)
    .round(3)
)
print("Strongest |corr| with churn_flag:")
print(top_corr_with_churn)

# Bubble chart: 4 variables
plot_df = df.sample(n=min(400, len(df)), random_state=42).copy()
fig, ax = plt.subplots(figsize=(10, 6))
scatter = ax.scatter(
    x=plot_df["tenure_months"],
    y=plot_df["monthly_charges"],
    s=plot_df["num_support_tickets"] * 40 + 20,
    c=plot_df["churn_flag"],
    cmap="coolwarm",
    alpha=0.55,
    edgecolors="white",
    linewidths=0.4,
)
cbar = plt.colorbar(scatter, ax=ax)
cbar.set_label("churn_flag (0=No, 1=Yes)")
ax.set_xlabel("Tenure (months)")
ax.set_ylabel("Monthly Charges")
ax.set_title("Bubble Chart — Tenure vs Charges (size=tickets, color=churn)")
plt.tight_layout()
plt.show()
""",
    ),
    (
        """## 12. KEY FINDINGS — answer in markdown

This is the **final step**. Write 2–4 sentences for each question based on what you observed above.

### Q1. Which numeric features are most correlated with `churn_flag`? What does that imply?
### Q2. After the skew check, did you prefer mean or median for any fills? Why?
### Q3. Which segments (contract, age bin, tickets) look most associated with churn?
### Q4. Why cap outliers instead of deleting rows here?
### Q5. What risk remains before training a churn classifier?""",
        None,
        None,
    ),
]

reference_answers = """### Reference answers

**Q1:** Rankings come from `top_corr_with_churn`. Tenure and support tickets often matter most in this synthetic mix; charges may be weaker. Strong |corr| features are natural candidates for a first churn model.

**Q2:** Prefer **median** when `|skew| > 0.5` (common for `monthly_charges` / `total_charges` with injected extremes). Prefer **mean** when roughly symmetric (e.g. `age` in this file).

**Q3:** Month-to-month contracts and higher support-ticket customers usually show higher churn rates in the bivariate plots/crosstabs. Age bins are milder — check your heatmaps.

**Q4:** Capping (winsorizing) keeps all customers so class counts stay intact, while stopping extreme `monthly_charges` from dominating means and correlations — same idea as the house-price EDA session.

**Q5:** Class imbalance on `churn`, need to drop leakage-prone fields if any, scale numerics, and avoid using `customer_id` as a feature.
"""


def build(include_answers: bool):
    cells = []
    for text, cell_id, solution in sections:
        cells.append(markdown(text))
        if cell_id:
            cells.append(code(solution if include_answers else "# TODO: Write your solution here.\n", cell_id))
    if include_answers:
        cells.append(markdown(reference_answers))
    else:
        cells.append(
            markdown(
                """### Your answers

**Q1:** _(write here)_

**Q2:** _(write here)_

**Q3:** _(write here)_

**Q4:** _(write here)_

**Q5:** _(write here)_
"""
            )
        )
    return notebook(cells)


NOTEBOOKS_DIR.mkdir(parents=True, exist_ok=True)
(NOTEBOOKS_DIR / "customer_churn_eda_template.ipynb").write_text(
    json.dumps(build(False), indent=1), encoding="utf-8"
)
(NOTEBOOKS_DIR / "customer_churn_eda_reference.ipynb").write_text(
    json.dumps(build(True), indent=1), encoding="utf-8"
)
print(f"Generated house-style churn EDA notebooks in {NOTEBOOKS_DIR}")
