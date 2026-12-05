"""
Who are the at-risk households, and what did they stop buying? (Requirement 8, part 2)

Input  : ./data/analytics/churn_summary.csv   (produced by analysis/churn.py - run that first)
         ./data/clean/households.csv, transactions.csv, joined.csv
Output : ./analysis/figures/*.png              charts for the report
         printed tables (copy into the report)

Run from the project root:
    python analysis/churn.py            # scores first
    python analysis/churn_profile.py

Groups compared
---------------
  lost     label "lost"                        (17 households, already gone)
  at_risk  labels "high_risk" + "medium_risk"  (still shopping but declining)
  stable   label "low_risk"
"Risky" below means lost + at_risk.

Small groups: only 42 households are risky, so differences are tested with Fisher's
exact test and only called a finding when p < 0.05. Everything else is an observation.
"""

from math import comb
from pathlib import Path

import matplotlib
matplotlib.use("Agg")  # write files, no window
import matplotlib.pyplot as plt
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CLEAN_DIR = PROJECT_ROOT / "data" / "clean"
ANALYTICS_DIR = PROJECT_ROOT / "data" / "analytics"
FIG_DIR = PROJECT_ROOT / "analysis" / "figures"

GROUP_OF_LABEL = {"lost": "lost", "high_risk": "at_risk",
                  "medium_risk": "at_risk", "low_risk": "stable"}
LABEL_ORDER = ["lost", "high_risk", "medium_risk", "low_risk"]

# Chart colors (checked for color-blind safety). Orange is low-contrast on white,
# so every orange bar carries a visible value label.
BLUE, ORANGE = "#257de0", "#f47230"
MUTED = "#c4c4c4"                       # de-emphasised bars
TEXT, TEXT_2, GRID = "#191919", "#666666", "#e5e5e5"


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------
def load():
    scores = pd.read_csv(ANALYTICS_DIR / "churn_summary.csv")
    scores["GROUP"] = scores["label"].map(GROUP_OF_LABEL)
    scores["RISKY"] = scores["GROUP"] != "stable"

    households = pd.read_csv(CLEAN_DIR / "households.csv")
    transactions = pd.read_csv(CLEAN_DIR / "transactions.csv")

    # Each household's region = the store region it shops in most often.
    region = (transactions.groupby("HSHD_NUM")["STORE_R"]
              .agg(lambda s: s.mode()[0]).rename("REGION"))

    profile = (scores.merge(households, on="HSHD_NUM", how="left")
                     .merge(region, on="HSHD_NUM", how="left"))

    joined = pd.read_csv(CLEAN_DIR / "joined.csv", parse_dates=["DATE"])
    joined = joined.merge(scores[["HSHD_NUM", "GROUP"]], on="HSHD_NUM")
    joined["YEAR"] = joined["DATE"].dt.year
    return profile, joined


def fisher_exact_p(a, b, c, d):
    """Two-sided Fisher's exact test for the 2x2 table [[a, b], [c, d]].
    Written out here so the project doesn't need scipy."""
    row1, col1, n = a + b, a + c, a + b + c + d

    def prob(x):
        return comb(col1, x) * comb(n - col1, row1 - x) / comb(n, row1)

    observed = prob(a)
    lo, hi = max(0, row1 + col1 - n), min(row1, col1)
    return sum(prob(x) for x in range(lo, hi + 1) if prob(x) <= observed * (1 + 1e-9))


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------
def risk_rate_test(profile, name, mask):
    """Risky rate inside vs outside a segment, with Fisher's exact p-value."""
    a = int((mask & profile["RISKY"]).sum())
    b = int((mask & ~profile["RISKY"]).sum())
    c = int((~mask & profile["RISKY"]).sum())
    d = int((~mask & ~profile["RISKY"]).sum())
    return {"segment": name, "risky": a, "households": a + b, "rate": a / (a + b),
            "rate_others": c / (c + d), "p_value": fisher_exact_p(a, b, c, d)}


def region_table(profile):
    t = profile.groupby("REGION").agg(risky=("RISKY", "sum"), households=("RISKY", "size"))
    t["rate"] = t["risky"] / t["households"]
    return t.sort_values("rate", ascending=False)


def category_change(joined, top=8):
    """Spend change 2019 vs 2018 by commodity, at_risk vs stable.
    Uses the at_risk group's 8 biggest commodities by 2018 spend.
    The lost group is left out: they stopped shopping, so every category drops."""
    spend = joined.groupby(["GROUP", "COMMODITY", "YEAR"])["SPEND"].sum().unstack(fill_value=0)
    change = (spend[2019] / spend[2018] - 1).unstack("GROUP")
    biggest = spend.loc["at_risk", 2018].sort_values(ascending=False).head(top).index
    return change.loc[biggest, ["at_risk", "stable"]]


def private_label_share(joined):
    """Share of (positive) spend on private-label products, by group and year."""
    pos = joined[joined["SPEND"] > 0]
    private = pos["SPEND"].where(pos["BRAND_TY"] == "PRIVATE", 0)
    t = (pos.assign(PRIVATE=private).groupby(["GROUP", "YEAR"])[["PRIVATE", "SPEND"]].sum())
    return (t["PRIVATE"] / t["SPEND"]).unstack("YEAR").reindex(["lost", "at_risk", "stable"])


# ---------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------
def style_axes(ax):
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=TEXT_2, length=0)
    ax.xaxis.grid(True, color=GRID, linewidth=1)
    ax.set_axisbelow(True)


def title(fig, main, sub):
    fig.text(0.02, 0.96, main, fontsize=13, fontweight="semibold", color=TEXT, va="top")
    fig.text(0.02, 0.885, sub, fontsize=9.5, color=TEXT_2, va="top")


def save(fig, name):
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG_DIR / name, dpi=200, facecolor="white")
    plt.close(fig)


def chart_labels(profile):
    counts = profile["label"].value_counts().reindex(LABEL_ORDER)
    fig, ax = plt.subplots(figsize=(7, 3.2))
    fig.subplots_adjust(left=0.18, right=0.92, top=0.74, bottom=0.12)
    y = range(len(counts))[::-1]
    ax.barh(y, counts.values, height=0.5, color=BLUE)
    for yi, v in zip(y, counts.values):
        ax.text(v + 4, yi, f"{v}  ({v / counts.sum():.0%})", va="center", fontsize=9, color=TEXT)
    ax.set_yticks(list(y), [l.replace("_", " ") for l in counts.index], color=TEXT)
    ax.set_xlim(0, counts.max() * 1.18)
    style_axes(ax)
    title(fig, "Most households are stable", f"Households by churn label as of 2019-12-31 (n = {counts.sum()})")
    save(fig, "churn_labels.png")


def chart_region(regions, p_central):
    fig, ax = plt.subplots(figsize=(7, 3.2))
    fig.subplots_adjust(left=0.14, right=0.88, top=0.74, bottom=0.12)
    y = range(len(regions))[::-1]
    colors = [BLUE if r == "CENTRAL" else MUTED for r in regions.index]
    ax.barh(y, regions["rate"], height=0.5, color=colors)
    for yi, (rate, risky, n) in zip(y, regions[["rate", "risky", "households"]].values):
        ax.text(rate + 0.004, yi, f"{rate:.0%}  ({int(risky)}/{int(n)})", va="center", fontsize=9, color=TEXT)
    ax.set_yticks(list(y), [r.title() for r in regions.index], color=TEXT)
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:.0%}")
    ax.set_xlim(0, regions["rate"].max() * 1.35)
    style_axes(ax)
    title(fig, "Central region has twice the churn risk",
          f"Share of households lost or at risk, by main shopping region (Central vs rest: p = {p_central:.3f})")
    save(fig, "churn_by_region.png")


def chart_categories(change):
    fig, ax = plt.subplots(figsize=(7.5, 4.8))
    fig.subplots_adjust(left=0.27, right=0.95, top=0.74, bottom=0.09)
    n = len(change)
    y = [n - 1 - i for i in range(n)]
    h = 0.36
    ax.barh([v + h / 2 + 0.02 for v in y], change["stable"], height=h, color=BLUE, label="Stable")
    ax.barh([v - h / 2 - 0.02 for v in y], change["at_risk"], height=h, color=ORANGE, label="At risk")
    for yi, v in zip(y, change["at_risk"]):
        ax.text(v - 0.015, yi - h / 2 - 0.02, f"{v:+.0%}", va="center", ha="right", fontsize=8.5, color=TEXT)
    for yi, v in zip(y, change["stable"]):
        ax.text(v + (0.015 if v >= 0 else -0.015), yi + h / 2 + 0.02, f"{v:+.0%}", va="center",
                ha="left" if v >= 0 else "right", fontsize=8.5, color=TEXT)
    ax.axvline(0, color=TEXT_2, linewidth=1)
    ax.set_yticks(y, [c.title() for c in change.index], color=TEXT)
    ax.xaxis.set_major_formatter(lambda v, _: f"{v:+.0%}" if v else "0")
    lo, hi = change.min().min(), change.max().max()
    ax.set_xlim(lo - 0.15, hi + 0.15)
    style_axes(ax)
    ax.legend(loc="lower left", bbox_to_anchor=(-0.02, 1.0), ncol=2, frameon=False,
              fontsize=9, labelcolor=TEXT, handlelength=1, handleheight=1)
    title(fig, "At-risk households cut back on everything",
          "Spend change, 2019 vs 2018 (same weeks), in the at-risk group's 8 biggest categories")
    save(fig, "churn_category_change.png")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def print_section(t):
    print("\n" + "=" * 70 + "\n" + t + "\n" + "=" * 70)


def main():
    profile, joined = load()

    print_section("GROUP SIZES")
    print(profile["GROUP"].value_counts().reindex(["lost", "at_risk", "stable"]).to_string())

    print_section("RISKY RATE BY REGION")
    regions = region_table(profile)
    print(regions.assign(rate=regions["rate"].round(3)).to_string())

    print_section("SEGMENT TESTS (risky rate inside vs outside, Fisher's exact test)")
    tests = pd.DataFrame([
        risk_rate_test(profile, "Region = CENTRAL", profile["REGION"].eq("CENTRAL")),
        risk_rate_test(profile, "No loyalty card (L = N)", profile["L"].eq("N")),
        risk_rate_test(profile, "1 Adult and Kids", profile["HSHD_COMPOSITION"].eq("1 Adult and Kids")),
    ])
    tests["significant"] = tests["p_value"] < 0.05
    print(tests.round(3).to_string(index=False))

    print_section("SPEND CHANGE 2019 vs 2018 BY CATEGORY")
    change = category_change(joined)
    print((change * 100).round(0).to_string())

    print_section("PRIVATE-LABEL SHARE OF SPEND")
    print((private_label_share(joined) * 100).round(1).to_string())

    chart_labels(profile)
    chart_region(regions, tests.loc[0, "p_value"])
    chart_categories(change)
    print(f"\nCharts saved to {FIG_DIR}")


if __name__ == "__main__":
    main()
