"""
Per-household category comparison, and "overall budget cut" vs "category-specific drop"
(Requirement 8, Member B task list).

Input  : ./data/clean/joined.csv, ./data/analytics/churn_summary.csv  (run analysis/churn.py first)
Output : ./data/analytics/churn_category_changes.csv  one row per household x commodity:
                                                      2018 vs 2019 net spend (same weeks)
         ./data/analytics/churn_decline_type.csv      one row per household: decline type
         ./analysis/figures/churn_decline_type.png    chart for the report

Run from the project root:
    python analysis/churn.py
    python analysis/churn_categories.py

Rules (kept deliberately simple)
--------------------------------
Spend is net spend (refunds included) over all five windows of each year, so 2018 and 2019
cover the same weeks.

  Main categories   the household's top 5 commodities by combined 2018+2019 spend, among those
                    it bought in 2018 (fewer if it bought fewer).
  Category fell     2019 spend in that commodity is at least 25% below 2018.
  Spend declined    the household's total 2019 spend is at least 10% below 2018.

  no_decline          total spend did not decline
  overall_cut         total spend declined AND more than half of the main categories fell
  category_specific   total spend declined BUT half or fewer of the main categories fell
                      (the drop is concentrated in a few categories)
  no_2018_baseline    household did not shop in the 2018 windows, nothing to compare
"""

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CLEAN_DIR = PROJECT_ROOT / "data" / "clean"
OUT_DIR = PROJECT_ROOT / "data" / "analytics"
FIG_DIR = PROJECT_ROOT / "analysis" / "figures"

MAIN_CATEGORIES = 5
CATEGORY_FELL = -0.25     # category change at or below this counts as "fell"
SPEND_DECLINED = -0.10    # total change at or below this counts as "declined"

LABEL_ORDER = ["lost", "high_risk", "medium_risk", "low_risk"]
TYPE_ORDER = ["overall_cut", "category_specific", "no_decline", "no_2018_baseline"]

# Chart colours: first three categorical slots (validated for colour-blind safety) + grey.
TYPE_COLORS = {"overall_cut": "#257de0", "category_specific": "#f47230",
               "no_decline": "#00b894", "no_2018_baseline": "#c4c4c4"}
TEXT, TEXT_2, GRID = "#191919", "#666666", "#e5e5e5"


# ---------------------------------------------------------------------------
# Step 1: household x commodity, 2018 vs 2019
# ---------------------------------------------------------------------------
def category_changes():
    joined = pd.read_csv(CLEAN_DIR / "joined.csv", usecols=["HSHD_NUM", "COMMODITY", "SPEND", "YEAR"])
    spend = (joined.groupby(["HSHD_NUM", "COMMODITY", "YEAR"])["SPEND"].sum()
             .unstack("YEAR", fill_value=0.0)
             .rename(columns={2018: "spend_2018", 2019: "spend_2019"})
             .reset_index())

    # Change is only defined where the household bought the category in 2018.
    has_base = spend["spend_2018"] > 0
    spend["change"] = (spend["spend_2019"] / spend["spend_2018"] - 1).where(has_base)

    # Rank each household's categories by combined 2018 + 2019 spend; the top 5 (bought in
    # 2018) are its "main" categories. Ranking by 2018 alone would favour categories that
    # happened to be high in 2018 and so tend to "fall" in 2019 by chance.
    spend["combined"] = spend["spend_2018"] + spend["spend_2019"]
    spend["rank"] = (spend.where(has_base).groupby(spend["HSHD_NUM"])["combined"]
                     .rank(method="first", ascending=False))
    spend["is_main"] = has_base & (spend["rank"] <= MAIN_CATEGORIES)
    spend["fell"] = spend["is_main"] & (spend["change"] <= CATEGORY_FELL)
    return spend.drop(columns="combined").sort_values(["HSHD_NUM", "rank"])


# ---------------------------------------------------------------------------
# Step 2: classify each household
# ---------------------------------------------------------------------------
def classify(changes, scores):
    per_hshd = changes.groupby("HSHD_NUM").agg(
        spend_2018=("spend_2018", "sum"),
        spend_2019=("spend_2019", "sum"),
        n_main=("is_main", "sum"),
        n_main_fell=("fell", "sum"),
    )
    per_hshd["total_change"] = (per_hshd["spend_2019"] / per_hshd["spend_2018"] - 1).where(
        per_hshd["spend_2018"] > 0)

    def decline_type(r):
        if not r["spend_2018"] > 0:
            return "no_2018_baseline"
        if r["total_change"] > SPEND_DECLINED:
            return "no_decline"
        if r["n_main_fell"] > r["n_main"] / 2:
            return "overall_cut"
        return "category_specific"

    per_hshd["decline_type"] = per_hshd.apply(decline_type, axis=1)
    out = scores[["HSHD_NUM", "label", "score"]].merge(per_hshd.reset_index(), on="HSHD_NUM", how="left")
    return out


# ---------------------------------------------------------------------------
# Chart
# ---------------------------------------------------------------------------
def chart(types):
    counts = (pd.crosstab(types["label"], types["decline_type"])
              .reindex(index=LABEL_ORDER, columns=TYPE_ORDER, fill_value=0))
    shares = counts.div(counts.sum(axis=1), axis=0)

    fig, ax = plt.subplots(figsize=(7.5, 3.6))
    fig.subplots_adjust(left=0.22, right=0.97, top=0.66, bottom=0.12)
    y = list(range(len(shares)))[::-1]
    left = [0.0] * len(shares)
    gap = 0.004  # 2px-style surface gap between stacked segments
    for t in TYPE_ORDER:
        widths = shares[t].values
        ax.barh(y, [max(w - gap, 0) for w in widths], left=left, height=0.5,
                color=TYPE_COLORS[t], label=t.replace("_", " ").replace("2018", "2018"))
        for yi, l, w, n in zip(y, left, widths, counts[t].values):
            if w >= 0.07:  # label only segments wide enough to hold the text
                ax.text(l + w / 2, yi, f"{n}", ha="center", va="center", fontsize=9,
                        color="white" if t in ("overall_cut",) else TEXT)
        left = [l + w for l, w in zip(left, widths)]
    totals = counts.sum(axis=1).values
    ax.set_yticks(y, [f"{l.replace('_', ' ')} (n={n})" for l, n in zip(LABEL_ORDER, totals)], color=TEXT)
    ax.set_xlim(0, 1)
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=TEXT_2, length=0)
    ax.legend(loc="lower left", bbox_to_anchor=(-0.02, 1.0), ncol=4, frameon=False, fontsize=8.5,
              labelcolor=TEXT, handlelength=1, handleheight=1, columnspacing=1.2)
    fig.text(0.02, 0.96, "Lost and at-risk households cut across the board", fontsize=13,
             fontweight="semibold", color=TEXT, va="top")
    fig.text(0.02, 0.88, "Type of 2018→2019 spend change, by churn label (share of households; counts in bars)",
             fontsize=9.5, color=TEXT_2, va="top")
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG_DIR / "churn_decline_type.png", dpi=200, facecolor="white")
    plt.close(fig)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    scores = pd.read_csv(OUT_DIR / "churn_summary.csv")
    changes = category_changes()
    types = classify(changes, scores)

    changes.to_csv(OUT_DIR / "churn_category_changes.csv", index=False)
    types.to_csv(OUT_DIR / "churn_decline_type.csv", index=False)
    chart(types)

    pd.set_option("display.width", 200)
    print("DECLINE TYPE BY CHURN LABEL (households)")
    table = (pd.crosstab(types["label"], types["decline_type"], margins=True)
             .reindex(index=LABEL_ORDER + ["All"], columns=TYPE_ORDER + ["All"], fill_value=0))
    print(table.to_string())

    print("\nEXAMPLES (main categories, 2018 -> 2019 change)")
    for t in ["overall_cut", "category_specific"]:
        risky = types[(types["decline_type"] == t) & types["label"].isin(["high_risk", "medium_risk"])]
        for h in risky.sort_values("score", ascending=False)["HSHD_NUM"].head(2):
            r = types.set_index("HSHD_NUM").loc[h]
            mains = changes[(changes["HSHD_NUM"] == h) & changes["is_main"]]
            cats = ", ".join(f"{c.title()} {v:+.0%}" for c, v in zip(mains["COMMODITY"], mains["change"]))
            print(f"  {t:17s} HSHD {h} ({r['label']}, total {r['total_change']:+.0%}): {cats}")

    # Sensitivity: does the split depend on the 25% / 10% cut-offs?
    print("\nSENSITIVITY (at-risk = high + medium households: overall_cut / category_specific / no_decline)")
    global CATEGORY_FELL, SPEND_DECLINED
    base = (CATEGORY_FELL, SPEND_DECLINED)
    for fell, declined in [(-0.25, -0.10), (-0.20, -0.10), (-0.33, -0.10), (-0.25, -0.20)]:
        CATEGORY_FELL, SPEND_DECLINED = fell, declined
        t = classify(category_changes(), scores)
        t = t[t["label"].isin(["high_risk", "medium_risk"])]["decline_type"].value_counts()
        print(f"  category fell <= {fell:.0%}, total declined <= {declined:.0%}: "
              f"{t.get('overall_cut', 0)} / {t.get('category_specific', 0)} / {t.get('no_decline', 0)}")
    CATEGORY_FELL, SPEND_DECLINED = base


if __name__ == "__main__":
    main()
