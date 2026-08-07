"""Generate a messy customer-churn CSV for the EDA assignment."""

from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "customer_churn.csv"

RNG = np.random.default_rng(42)
N = 500

contract_types = ["Month-to-month", "One year", "Two year"]
internet_services = ["DSL", "Fiber optic", "No"]
payment_methods = ["Electronic check", "Mailed check", "Bank transfer", "Credit card"]
genders = ["Female", "Male"]
yes_no = ["Yes", "No"]


def main():
    tenure = RNG.integers(0, 73, size=N)
    monthly = np.round(RNG.uniform(18.0, 120.0, size=N), 2)
    # Inject extreme outliers for monthly_charges
    outlier_idx = RNG.choice(N, size=12, replace=False)
    monthly[outlier_idx] = RNG.choice([450.0, 520.0, 680.0, 910.0], size=12)

    age = RNG.integers(18, 80, size=N)
    tickets = RNG.integers(0, 8, size=N)
    total = np.round(monthly * np.maximum(tenure, 1) * RNG.uniform(0.85, 1.15, size=N), 2)

    contract = RNG.choice(contract_types, size=N, p=[0.55, 0.25, 0.20])
    internet = RNG.choice(internet_services, size=N, p=[0.35, 0.45, 0.20])
    payment = RNG.choice(payment_methods, size=N)
    gender = RNG.choice(genders, size=N)
    partner = RNG.choice(yes_no, size=N, p=[0.48, 0.52])

    # Churn driven by month-to-month + tickets + short tenure + higher charges
    # (strong enough that EDA correlations/crosstabs tell a clear story)
    churn_prob = (
        0.05
        + 0.35 * (contract == "Month-to-month")
        + 0.06 * tickets
        + 0.22 * (tenure < 12)
        + 0.10 * (monthly > 90)
        - 0.20 * (contract == "Two year")
        - 0.08 * (tenure > 48)
    )
    churn_prob = np.clip(churn_prob, 0.03, 0.92)
    churn = np.where(RNG.random(N) < churn_prob, "Yes", "No")

    df = pd.DataFrame(
        {
            "customer_id": [f"C{10000 + i}" for i in range(N)],
            "age": age,
            "tenure_months": tenure,
            "monthly_charges": monthly,
            "total_charges": total,
            "num_support_tickets": tickets,
            "contract_type": contract,
            "internet_service": internet,
            "payment_method": payment,
            "gender": gender,
            "partner": partner,
            "churn": churn,
        }
    )

    # Missing values — numerical
    for col, n_miss in [("age", 28), ("monthly_charges", 22), ("total_charges", 18)]:
        idx = RNG.choice(df.index, size=n_miss, replace=False)
        df.loc[idx, col] = np.nan

    # Missing values — categorical
    for col, n_miss in [("contract_type", 16), ("internet_service", 14)]:
        idx = RNG.choice(df.index, size=n_miss, replace=False)
        df.loc[idx, col] = np.nan

    # Duplicate records (copy 18 rows and append)
    dupes = df.sample(18, random_state=42)
    df = pd.concat([df, dupes], ignore_index=True)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT, index=False)
    print(f"Wrote {OUT} with shape {df.shape}")
    print("Null counts:\n", df.isnull().sum())
    print("Duplicate rows:", int(df.duplicated().sum()))
    print("Churn rate:", (df["churn"] == "Yes").mean().round(3))


if __name__ == "__main__":
    main()
