from pathlib import Path
import json
import textwrap

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from mlxtend.preprocessing import TransactionEncoder
from mlxtend.frequent_patterns import apriori, association_rules


ROOT = Path(__file__).resolve().parents[1]
SUMMARY = ROOT / "data" / "analytics" / "basket_summary"
RECOMMENDATIONS = ROOT / "data" / "analytics" / "recommendations"
FIGURES = ROOT / "docs" / "figures"

for folder in [SUMMARY, RECOMMENDATIONS, FIGURES]:
    folder.mkdir(parents=True, exist_ok=True)

# Remove only this script's old chart if a later run finds no rules.
chart_path = FIGURES / "basket_top_rules.png"
if chart_path.exists():
    chart_path.unlink()


# 1. Read the shared cleaned dataset.
df = pd.read_csv(ROOT / "data" / "clean" / "joined.csv")
households = pd.read_csv(ROOT / "data" / "clean" / "households.csv")
df["DATE"] = pd.to_datetime(df["DATE"], errors="raise")

allowed = (
    df["DATE"].dt.year.isin([2018, 2019])
    & df["DATE"].dt.month.isin([8, 9, 10, 11, 12])
    & (df["DATE"].dt.day >= df["DATE"].dt.days_in_month - 6)
)
if not allowed.all():
    raise ValueError("Transactions outside the permitted windows.")

# Returns and nonpositive lines are excluded from basket analysis.
positive = df[(df["SPEND"] > 0) & (df["UNITS"] > 0)].copy()
purchases = positive.dropna(subset=["COMMODITY"]).copy()
purchases["COMMODITY"] = purchases["COMMODITY"].astype(str).str.strip()
purchases = purchases[purchases["COMMODITY"] != ""]

if purchases.empty:
    raise ValueError("No positive purchases with commodity information.")


# 2. Build baskets. A category appears at most once per basket.
basket_columns = ["HSHD_NUM", "BASKET_NUM", "DATE"]
baskets = purchases.groupby(basket_columns)["COMMODITY"].agg(
    lambda values: sorted(set(values))
)

# Limit the analysis to the 40 most widely purchased categories.
# Retain all baskets in the denominator, including those without
# any of the selected top categories.
category_counts = (
    purchases.drop_duplicates(basket_columns + ["COMMODITY"])
    ["COMMODITY"].value_counts()
)
top_categories = category_counts.head(40).index.tolist()

encoder = TransactionEncoder()
encoded = encoder.fit(baskets.tolist()).transform(
    baskets.tolist(), sparse=True
)
basket_matrix = pd.DataFrame.sparse.from_spmatrix(
    encoded, columns=encoder.columns_
)
basket_matrix = basket_matrix[top_categories].astype(bool)

n_baskets = len(basket_matrix)

# Require at least 2% support and at least 20 supporting baskets.
min_support = max(0.02, 20 / n_baskets)
if min_support > 1:
    raise ValueError("Too few baskets for a 20-basket support threshold.")


# 3. Find frequent pairs and association rules.
frequent = apriori(
    basket_matrix,
    min_support=min_support,
    use_colnames=True,
    max_len=2,
)

has_pairs = (
    not frequent.empty
    and frequent["itemsets"].map(len).eq(2).any()
)

if has_pairs:
    rules = association_rules(
        frequent,
        metric="confidence",
        min_threshold=0.20,
    )
    rules = rules[
        (rules["lift"] >= 1.10)
        & (rules["antecedents"].map(len) == 1)
        & (rules["consequents"].map(len) == 1)
    ].copy()
else:
    rules = pd.DataFrame()

if not rules.empty:
    rules["antecedent"] = rules["antecedents"].map(
        lambda items: next(iter(items))
    )
    rules["consequent"] = rules["consequents"].map(
        lambda items: next(iter(items))
    )
    rules["supporting_baskets"] = (
        rules["support"] * n_baskets
    ).round().astype(int)

    rules = rules.sort_values(
        ["lift", "confidence", "support"],
        ascending=False,
    )

    export_columns = [
        "antecedent", "consequent", "support",
        "confidence", "lift", "supporting_baskets",
    ]
    rules[export_columns].to_csv(
        SUMMARY / "association_rules.csv", index=False
    )

    rule_records = rules[export_columns].to_dict("records")
else:
    rule_records = []
    pd.DataFrame(columns=[
        "antecedent", "consequent", "support",
        "confidence", "lift", "supporting_baskets",
    ]).to_csv(SUMMARY / "association_rules.csv", index=False)


# 4. Select a real representative product for each category.
# Popularity is based on the number of baskets containing it.
product_counts = (
    purchases.drop_duplicates(basket_columns + ["PRODUCT_NUM"])
    .groupby(["COMMODITY", "PRODUCT_NUM"])
    .size()
    .reset_index(name="basket_count")
    .sort_values(
        ["basket_count", "PRODUCT_NUM"],
        ascending=[False, True],
    )
)
representatives = (
    product_counts.drop_duplicates("COMMODITY")
    .set_index("COMMODITY")["PRODUCT_NUM"]
    .to_dict()
)

history = purchases.groupby("HSHD_NUM")["COMMODITY"].agg(set).to_dict()

# Clear prior numeric recommendation files to prevent stale results.
for path in RECOMMENDATIONS.glob("*.json"):
    if path.stem.isdigit():
        path.unlink()

household_summary = []

for household in households["HSHD_NUM"]:
    household = int(household)
    bought = history.get(household, set())
    items = []
    suggested_categories = set()

    for rule in rule_records:
        first = rule["antecedent"]
        second = rule["consequent"]

        if (
            first in bought
            and second not in bought
            and second not in suggested_categories
        ):
            product = representatives.get(second)
            if product is None:
                continue

            items.append({
                "product_num": int(product),
                "label": second,
                "reason": (
                    f"Previously purchased {first}. "
                    f"Historical category rule: "
                    f"confidence {rule['confidence']:.1%}, "
                    f"lift {rule['lift']:.2f}. "
                    "Product chosen by category popularity."
                ),
            })
            suggested_categories.add(second)

        if len(items) == 6:
            break

    payload = {
        "items": items,
        "method": "Commodity association rules",
        "data_period": "Selected Aug-Dec windows, 2018 and 2019",
        "note": (
            "Retrospective suggestions; future purchase accuracy "
            "has not been evaluated."
        ),
    }

    (RECOMMENDATIONS / f"{household}.json").write_text(
        json.dumps(payload, indent=2), encoding="utf-8"
    )
    household_summary.append({
        "HSHD_NUM": household,
        "recommendation_count": len(items),
    })

household_summary = pd.DataFrame(household_summary)
household_summary.to_csv(
    SUMMARY / "household_recommendation_counts.csv", index=False
)


# 5. Plot the strongest rules.
if rule_records:
    top = pd.DataFrame(rule_records).head(10).iloc[::-1]
    labels = [
        textwrap.fill(f"{a} -> {b}", width=48)
        for a, b in zip(top["antecedent"], top["consequent"])
    ]

    plt.figure(figsize=(11, 8))
    plt.barh(labels, top["lift"])
    plt.axvline(1, color="black", linestyle="--")
    plt.xlabel("Lift")
    plt.title("Strongest category association rules")
    plt.tight_layout()
    plt.savefig(chart_path, dpi=180)
    plt.close()


# 6. Save and print a summary.
summary = {
    "input_transaction_lines": int(len(df)),
    "positive_purchase_lines": int(len(positive)),
    "positive_lines_excluded_missing_category": int(
        len(positive) - len(purchases)
    ),
    "baskets_analyzed": int(n_baskets),
    "categories_analyzed": int(len(top_categories)),
    "minimum_support": float(min_support),
    "minimum_confidence": 0.20,
    "minimum_lift": 1.10,
    "rules_found": int(len(rule_records)),
    "households_with_recommendations": int(
        (household_summary["recommendation_count"] > 0).sum()
    ),
}

(SUMMARY / "summary.json").write_text(
    json.dumps(summary, indent=2), encoding="utf-8"
)

print("\nBASKET ANALYSIS SUMMARY")
print(json.dumps(summary, indent=2))

print("\nTOP RULES")
if rule_records:
    print(pd.DataFrame(rule_records).head(10).round(3).to_string(index=False))
else:
    print("No rules met the stated thresholds. Do not invent results.")

print("\nHOUSEHOLD 10 RECOMMENDATIONS")
path = RECOMMENDATIONS / "10.json"
if path.exists():
    print(path.read_text(encoding="utf-8"))

print("\nSaved outputs:", SUMMARY)
print("Saved recommendations:", RECOMMENDATIONS)