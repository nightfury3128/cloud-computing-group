from pathlib import Path
import json

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data" / "analytics" / "private_label"
OUTPUT.mkdir(parents=True, exist_ok=True)

DISCOUNT = 0.22  # Hypothetical assumption, not a measured discount.

df = pd.read_csv(ROOT / "data" / "clean" / "joined.csv")
households = pd.read_csv(ROOT / "data" / "clean" / "households.csv")

# Use positive purchase spending for this shopping-cost scenario.
purchases = df[
    (df["SPEND"] > 0) & (df["UNITS"] > 0)
].copy()

purchases["BRAND_TY"] = (
    purchases["BRAND_TY"].fillna("UNKNOWN").str.strip().str.upper()
)

brand_spend = purchases.pivot_table(
    index="HSHD_NUM",
    columns="BRAND_TY",
    values="SPEND",
    aggfunc="sum",
    fill_value=0,
)

result = pd.DataFrame(
    index=pd.Index(households["HSHD_NUM"], name="HSHD_NUM")
)

for brand, column in [
    ("PRIVATE", "private_spend"),
    ("NATIONAL", "national_spend"),
]:
    if brand in brand_spend.columns:
        result[column] = brand_spend[brand].reindex(result.index).fillna(0)
    else:
        result[column] = 0.0

result["assumed_discount"] = DISCOUNT

result["potential_switch_savings"] = (
    result["national_spend"] * DISCOUNT
)

result["hypothetical_national_equivalent_cost"] = (
    result["private_spend"] / (1 - DISCOUNT)
)

result["hypothetical_private_price_difference"] = (
    result["hypothetical_national_equivalent_cost"]
    - result["private_spend"]
)

result.round(2).to_csv(OUTPUT / "household_scenarios.csv")

summary = {
    "assumed_discount": DISCOUNT,
    "national_positive_purchase_spend": float(
        result["national_spend"].sum()
    ),
    "private_positive_purchase_spend": float(
        result["private_spend"].sum()
    ),
    "hypothetical_total_switch_savings": float(
        result["potential_switch_savings"].sum()
    ),
    "interpretation": (
        "Illustrative scenario only. Assumes comparable national-brand "
        "purchases can be replaced by private-label alternatives at a "
        "22% discount. Does not verify availability, equivalence, "
        "customer willingness, or actual savings."
    ),
}

(OUTPUT / "summary.json").write_text(
    json.dumps(summary, indent=2), encoding="utf-8"
)

print("\nPRIVATE-LABEL SCENARIO")
print(json.dumps(summary, indent=2))

print("\nHOUSEHOLD 10")
if 10 in result.index:
    print(result.loc[10].round(2).to_string())

print("\nSaved results:", OUTPUT)