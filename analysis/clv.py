from pathlib import Path
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from sklearn.ensemble import (
    RandomForestRegressor,
    GradientBoostingRegressor,
)
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.model_selection import (
    KFold,
    cross_val_score,
    train_test_split,
)


# 1. Set paths relative to the project folder.
ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "data" / "analytics" / "clv_summary"
HOUSEHOLD_RESULTS = ROOT / "data" / "analytics" / "clv"
FIGURES = ROOT / "docs" / "figures"

for folder in [RESULTS, HOUSEHOLD_RESULTS, FIGURES]:
    folder.mkdir(parents=True, exist_ok=True)


# 2. Read the existing cleaned data.
df = pd.read_csv(ROOT / "data" / "clean" / "joined.csv")
df["DATE"] = pd.to_datetime(df["DATE"], errors="raise")

required = [
    "HSHD_NUM", "BASKET_NUM", "SPEND", "UNITS",
    "DATE", "COMMODITY",
]
if df[required].isna().any().any():
    raise ValueError(
        "Missing values found in required analysis columns. "
        "Review them before continuing."
    )

# Confirm that every row meets the assignment's date restriction.
allowed = (
    df["DATE"].dt.year.isin([2018, 2019])
    & df["DATE"].dt.month.isin([8, 9, 10, 11, 12])
    & (
        df["DATE"].dt.day
        >= df["DATE"].dt.days_in_month - 6
    )
)
if not allowed.all():
    raise ValueError("Some rows are outside the permitted date windows.")

old = df[df["DATE"].dt.year == 2018].copy()
new = df[df["DATE"].dt.year == 2019].copy()

# Keep returns in net spending.
# Use positive purchases for purchase-frequency features.
positive = old[(old["SPEND"] > 0) & (old["UNITS"] > 0)].copy()


# 3. Build features using 2018 records ONLY.
features = old.groupby("HSHD_NUM").agg(
    spend_2018=("SPEND", "sum"),
)

purchase_features = positive.groupby("HSHD_NUM").agg(
    baskets_2018=("BASKET_NUM", "nunique"),
    shopping_days_2018=("DATE", "nunique"),
    categories_2018=("COMMODITY", "nunique"),
    positive_spend_2018=("SPEND", "sum"),
)

features = features.join(purchase_features).fillna(0)

# Require at least one observed positive purchase in 2018.
features = features[features["baskets_2018"] > 0].copy()

features["avg_basket_2018"] = (
    features["positive_spend_2018"]
    / features["baskets_2018"]
)

feature_columns = [
    "spend_2018",
    "baskets_2018",
    "shopping_days_2018",
    "categories_2018",
    "avg_basket_2018",
]

# 2019 selected-window net spending is the prediction target.
target = new.groupby("HSHD_NUM")["SPEND"].sum()
features["actual_2019"] = target.reindex(features.index).fillna(0)

features.to_csv(RESULTS / "household_features.csv")

X = features[feature_columns]
y = features["actual_2019"]

if len(features) < 30:
    raise ValueError("Too few eligible households for this evaluation setup.")


# 4. Reserve test households before selecting a model.
train_ids, test_ids = train_test_split(
    features.index.to_numpy(),
    test_size=0.20,
    random_state=42,
)

X_train, X_test = X.loc[train_ids], X.loc[test_ids]
y_train, y_test = y.loc[train_ids], y.loc[test_ids]

models = {
    "Linear Regression": LinearRegression(),
    "Random Forest": RandomForestRegressor(
        n_estimators=200,
        min_samples_leaf=4,
        random_state=42,
        n_jobs=-1,
    ),
    "Gradient Boosting": GradientBoostingRegressor(
        n_estimators=100,
        max_depth=2,
        min_samples_leaf=4,
        random_state=42,
    ),
}

folds = KFold(n_splits=5, shuffle=True, random_state=42)
comparison = []

# Select using training-data cross-validation, not test performance.
for name, model in models.items():
    fold_mae = -cross_val_score(
        model,
        X_train,
        y_train,
        cv=folds,
        scoring="neg_mean_absolute_error",
    )
    comparison.append({
        "model": name,
        "cv_mae": float(fold_mae.mean()),
        "cv_mae_std": float(fold_mae.std()),
    })

comparison = pd.DataFrame(comparison).sort_values("cv_mae")
comparison.to_csv(RESULTS / "model_comparison.csv", index=False)

best_name = comparison.iloc[0]["model"]
best_model = models[best_name]
best_model.fit(X_train, y_train)


# 5. Evaluate the selected model on untouched test households.
test_predictions = best_model.predict(X_test)

test_mae = mean_absolute_error(y_test, test_predictions)
test_rmse = np.sqrt(mean_squared_error(y_test, test_predictions))

# Baseline: assume selected-window spending stays at its 2018 level.
baseline_predictions = X_test["spend_2018"]
baseline_mae = mean_absolute_error(y_test, baseline_predictions)
baseline_rmse = np.sqrt(
    mean_squared_error(y_test, baseline_predictions)
)

metrics = {
    "selected_model": best_name,
    "eligible_households": int(len(features)),
    "training_households": int(len(train_ids)),
    "test_households": int(len(test_ids)),
    "test_mae": float(test_mae),
    "test_rmse": float(test_rmse),
    "baseline_mae": float(baseline_mae),
    "baseline_rmse": float(baseline_rmse),
    "target": "Net spending in selected Aug-Dec 2019 windows",
}

(RESULTS / "evaluation.json").write_text(
    json.dumps(metrics, indent=2),
    encoding="utf-8",
)

test_results = pd.DataFrame({
    "HSHD_NUM": test_ids,
    "actual_2019": y_test.to_numpy(),
    "predicted_2019": test_predictions,
    "baseline_2019": baseline_predictions.to_numpy(),
})
test_results.to_csv(RESULTS / "test_predictions.csv", index=False)


# 6. Create a report chart using TEST predictions only.
plt.figure(figsize=(7, 5))
plt.scatter(y_test, test_predictions, alpha=0.7)

low = min(float(y_test.min()), float(test_predictions.min()), 0)
high = max(float(y_test.max()), float(test_predictions.max()), 1)
plt.plot([low, high], [low, high], "--", color="black")

plt.xlabel("Actual net spending: selected 2019 windows ($)")
plt.ylabel("Predicted net spending ($)")
plt.title(f"Customer-value estimate: {best_name}\nHeld-out households")
plt.tight_layout()
plt.savefig(FIGURES / "clv_actual_vs_predicted.png", dpi=180)
plt.close()


# 7. Export household files for the existing web application.
# Keep the same trained model; do not refit using test households.
all_predictions = best_model.predict(X)
test_set = set(int(h) for h in test_ids)

output = features[["actual_2019"]].copy()
output["predicted_2019"] = all_predictions
output["evaluation_group"] = [
    "held_out_test" if int(h) in test_set else "training"
    for h in output.index
]
output.to_csv(RESULTS / "all_household_predictions.csv")

# Clear only numeric household JSON files in this CLV output folder.
# This prevents stale CLV files from earlier runs.
for path in HOUSEHOLD_RESULTS.glob("*.json"):
    if path.stem.isdigit():
        path.unlink()

for household, row in output.iterrows():
    payload = {
        "predicted_clv_usd": round(float(row["predicted_2019"]), 2),
        "horizon_months": None,
        "model": best_name,
        "as_of": "2018-12-31",
        "target_period": "Selected Aug-Dec 2019 windows only",
        "evaluation_group": row["evaluation_group"],
        "note": "Retrospective customer-value estimate; not full lifetime value",
    }

    path = HOUSEHOLD_RESULTS / f"{int(household)}.json"
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


# 8. Print the results.
print("\nMODEL COMPARISON: lower CV MAE is better")
print(comparison.round(2).to_string(index=False))

print("\nFINAL TEST RESULTS")
print(json.dumps(metrics, indent=2))

print("\nHOUSEHOLD 10")
if 10 in output.index:
    print(output.loc[10].to_string())
else:
    print("No eligible positive-purchase history in 2018.")

print("\nSaved results:", RESULTS)
print("Saved household JSON files:", HOUSEHOLD_RESULTS)
print("Saved chart:", FIGURES / "clv_actual_vs_predicted.png")