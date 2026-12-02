from pathlib import Path
import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from sklearn.compose import ColumnTransformer
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data" / "analytics" / "holiday_forecast"
FIGURES = ROOT / "docs" / "figures"

OUTPUT.mkdir(parents=True, exist_ok=True)
FIGURES.mkdir(parents=True, exist_ok=True)


# 1. Read retail data and the external holiday table.
df = pd.read_csv(ROOT / "data" / "clean" / "joined.csv")
df["DATE"] = pd.to_datetime(df["DATE"], errors="raise")

holidays = pd.read_csv(ROOT / "data" / "external" / "holidays.csv")
holidays["DATE"] = pd.to_datetime(holidays["DATE"], errors="raise")

allowed = (
    df["DATE"].dt.year.isin([2018, 2019])
    & df["DATE"].dt.month.isin([8, 9, 10, 11, 12])
    & (df["DATE"].dt.day >= df["DATE"].dt.days_in_month - 6)
)
if not allowed.all():
    raise ValueError("Retail records outside the permitted windows.")

positive = df[
    (df["SPEND"] > 0) & (df["UNITS"] > 0)
].dropna(subset=["COMMODITY"]).copy()

positive["COMMODITY"] = positive["COMMODITY"].str.strip()


# 2. Choose a category using 2018 history only.
# Select the category appearing in the most distinct 2018 baskets.
history = positive[positive["DATE"].dt.year == 2018]

popularity = (
    history.drop_duplicates(
        ["HSHD_NUM", "BASKET_NUM", "DATE", "COMMODITY"]
    )
    .groupby("COMMODITY")
    .size()
    .sort_values(ascending=False)
)

if popularity.empty:
    raise ValueError("No eligible 2018 category history.")

category = popularity.index[0]

category_units = (
    positive[positive["COMMODITY"] == category]
    .groupby("DATE")["UNITS"]
    .sum()
)


# 3. Build a daily table using dates observed anywhere in retail data.
# If this category has no purchase on an otherwise observed date,
# its observed units are zero.
# Dates with no retail records at all are excluded, not assumed zero.
observed_dates = pd.DatetimeIndex(
    df["DATE"].drop_duplicates().sort_values()
)

daily = pd.DataFrame({"DATE": observed_dates})
daily["units"] = daily["DATE"].map(category_units).fillna(0)

daily["year"] = daily["DATE"].dt.year
daily["month"] = daily["DATE"].dt.month
daily["weekday"] = daily["DATE"].dt.day_of_week

# Exact-date join documents the external-data integration.
holiday_names = holidays.rename(columns={"HOLIDAY": "holiday_name"})
daily = daily.merge(
    holiday_names[["DATE", "holiday_name"]],
    on="DATE",
    how="left",
    validate="one_to_one",
)

daily["holiday_name"] = daily["holiday_name"].fillna("None")


# 4. Derive proximity features from external holiday dates.
# +/- 3 days is a fixed exploratory choice, not tuned on test results.
for name, column in [
    ("Thanksgiving", "near_thanksgiving"),
    ("Christmas", "near_christmas"),
]:
    dates_by_year = {
        int(row.DATE.year): row.DATE
        for row in holidays[holidays["HOLIDAY"] == name].itertuples()
    }

    daily[column] = [
        int(abs((date - dates_by_year[date.year]).days) <= 3)
        for date in daily["DATE"]
    ]

daily["near_holiday"] = (
    (daily["near_thanksgiving"] == 1)
    | (daily["near_christmas"] == 1)
).astype(int)

daily.to_csv(OUTPUT / "daily_data_with_holidays.csv", index=False)

relationship = (
    daily.groupby(["year", "near_holiday"])["units"]
    .agg(days="count", mean_units="mean", total_units="sum")
    .reset_index()
)
relationship.to_csv(
    OUTPUT / "holiday_group_summary.csv", index=False
)


# 5. Keep 2019 separate for final evaluation.
train = daily[daily["year"] == 2018].copy()
test = daily[daily["year"] == 2019].copy()

if len(train) < 15 or len(test) < 15:
    raise ValueError("Too few observed dates for this demonstration.")

calendar_columns = ["month", "weekday"]
holiday_columns = ["near_thanksgiving", "near_christmas"]


def make_model(include_holidays):
    transformers = [
        (
            "calendar",
            OneHotEncoder(handle_unknown="ignore", sparse_output=False),
            calendar_columns,
        )
    ]

    if include_holidays:
        transformers.append(
            ("holidays", "passthrough", holiday_columns)
        )

    return Pipeline([
        ("features", ColumnTransformer(transformers)),
        ("model", Ridge(alpha=10.0)),
    ])


predictions = {
    "Training mean": np.full(len(test), train["units"].mean())
}

for name, include_holidays in [
    ("Calendar only", False),
    ("Calendar plus holidays", True),
]:
    model = make_model(include_holidays)
    model.fit(train, train["units"])

    # Predicted unit demand cannot be negative.
    predictions[name] = np.maximum(model.predict(test), 0)


# 6. Compare errors on the same 2019 dates.
scores = []

for name, values in predictions.items():
    scores.append({
        "model": name,
        "test_mae_units": float(
            mean_absolute_error(test["units"], values)
        ),
        "test_rmse_units": float(
            np.sqrt(mean_squared_error(test["units"], values))
        ),
    })

scores = pd.DataFrame(scores)
scores.to_csv(OUTPUT / "model_comparison.csv", index=False)

test_output = test[["DATE", "units", "holiday_name", "near_holiday"]].copy()
for name, values in predictions.items():
    test_output[name] = values

test_output.to_csv(OUTPUT / "test_predictions.csv", index=False)


# 7. Create an actual-versus-predicted chart.
actual = test["units"].to_numpy()
predicted = predictions["Calendar plus holidays"]

plt.figure(figsize=(7, 5))
plt.scatter(actual, predicted, alpha=0.8)

limit = max(float(actual.max()), float(predicted.max()), 1)
plt.plot([0, limit], [0, limit], "--", color="black")

plt.xlabel("Actual daily units, selected 2019 dates")
plt.ylabel("Predicted daily units")
plt.title(f"Holiday-based demand prediction\n{category}")
plt.tight_layout()
plt.savefig(FIGURES / "holiday_forecast.png", dpi=180)
plt.close()


# 8. Visualize the descriptive holiday comparison.
groups = [
    (2018, 0), (2018, 1),
    (2019, 0), (2019, 1),
]
means = [
    daily.loc[
        (daily["year"] == year)
        & (daily["near_holiday"] == near),
        "units"
    ].mean()
    for year, near in groups
]
labels = [
    "2018\nOther dates", "2018\nNear holiday",
    "2019\nOther dates", "2019\nNear holiday",
]

plt.figure(figsize=(8, 5))
plt.bar(labels, means)
plt.ylabel("Mean purchased units per observed day")
plt.title(f"Purchasing near Thanksgiving or Christmas\n{category}")
plt.tight_layout()
plt.savefig(FIGURES / "holiday_purchase_comparison.png", dpi=180)
plt.close()


# 9. Save and print the findings.
indexed = scores.set_index("model")["test_mae_units"]
improvement = (
    indexed["Calendar only"]
    - indexed["Calendar plus holidays"]
)

summary = {
    "category": category,
    "training_dates_2018": int(len(train)),
    "test_dates_2019": int(len(test)),
    "near_holiday_definition": "Within 3 calendar days, either side",
    "holiday_mae_reduction_vs_calendar": float(improvement),
    "source": str(holidays["SOURCE_URL"].iloc[0]),
    "limitations": (
        "Selected weeks only; small sample; category units may include "
        "different package sizes; observed sales are a proxy for demand; "
        "holiday associations do not establish causation."
    ),
}

(OUTPUT / "summary.json").write_text(
    json.dumps(summary, indent=2), encoding="utf-8"
)

print("\nHOLIDAY FORECAST SUMMARY")
print(json.dumps(summary, indent=2))

print("\nMODEL COMPARISON: lower errors are better")
print(scores.round(2).to_string(index=False))

print("\nHOLIDAY PURCHASE COMPARISON")
print(relationship.round(2).to_string(index=False))

print("\nSaved results:", OUTPUT)