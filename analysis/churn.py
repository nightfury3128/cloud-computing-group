"""
Basic churn-risk analysis (Requirement 8): which households may be disengaging?

Input  : ./data/clean/transactions.csv   (produced by analysis/clean.py)
Output : ./data/analytics/churn/<HSHD_NUM>.json   one file per household, read by the web app
                                                  (schema in docs/INTEGRATION.md)
         ./data/analytics/churn_summary.csv       one row per household, for the dashboard/report

Run from the project root:
    python analysis/churn.py

How the score works
-------------------
The data only covers 10 one-week windows (last 7 days of Aug-Dec, 2018 and 2019),
numbered 1-10 in date order:

    window  1  2  3  4  5  |  6  7  8  9  10
    month   Aug Sep Oct Nov Dec 2018 | Aug Sep Oct Nov Dec 2019

A household is "active" in a window if it bought at least one item with SPEND > 0
(zero/negative spend rows are refunds, free items, etc. and don't count as a visit).

The score (0 = safe, 1 = most at risk) combines three signals:

  1. Recency (weight 0.50)   windows since the household was last active, capped at 3.
                             Missing only the latest window gives 1/3; missing 3+ gives 1.
  2. Frequency (weight 0.25) drop in active windows this year vs the same months last year.
  3. Spend (weight 0.25)     drop in net spend this year vs the same months last year.
                             Households new this year get 0 for (2) and (3).

Labels:
  lost         not active in any of the last 3 windows
  high_risk    score >= 0.40
  medium_risk  score >= 0.25
  low_risk     everything else

Only the 347 households with at least one transaction in the windows get a file.
The other 53 never shop in the windows, so there is nothing to score.

What the score is (and isn't)
-----------------------------
The score DESCRIBES current disengagement (absence plus decline). It has not been shown to
PREDICT who will leave: the report prints a backtest (scored as of Sep 2019, outcome Oct-Dec
2019) restricted to households that were still shopping in 2019. Only 6 of them stopped, all
rated low risk, which is too few to test prediction. Households already absent before the
as-of date are excluded from that test, because "they stayed absent" would only show that
absence persists, not that the score predicts anything.
"""

import json
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CLEAN_DIR = PROJECT_ROOT / "data" / "clean"
OUT_DIR = PROJECT_ROOT / "data" / "analytics"
CHURN_DIR = OUT_DIR / "churn"

N_WINDOWS = 10
WINDOWS_PER_YEAR = 5
LOST_AFTER = 3          # inactive for this many most-recent windows -> "lost"
RECENCY_CAP = 3         # windows since last purchase at which the recency signal maxes out
HIGH_RISK_AT = 0.40     # score threshold for "high_risk" (chosen in analysis/churn_thresholds.py)
MEDIUM_RISK_AT = 0.25   # score threshold for "medium_risk"
WEIGHTS = {"recency": 0.50, "frequency": 0.25, "spend": 0.25}
AS_OF_DATE = "2019-12-31"   # last day covered by the data
MODEL_NAME = "rule-based-churn-v1"


# ---------------------------------------------------------------------------
# Step 1: one row per household per window
# ---------------------------------------------------------------------------
def load_window_activity():
    """Return a household x window table with:
    active (bool) and spend (net spend, refunds included)."""
    tx = pd.read_csv(CLEAN_DIR / "transactions.csv", parse_dates=["DATE"])

    # Aug 2018 -> 1, ..., Dec 2018 -> 5, Aug 2019 -> 6, ..., Dec 2019 -> 10
    tx["WINDOW"] = (tx["DATE"].dt.year - 2018) * WINDOWS_PER_YEAR + (tx["DATE"].dt.month - 7)

    per_window = tx.groupby(["HSHD_NUM", "WINDOW"]).agg(
        spend=("SPEND", "sum"),
        active=("SPEND", lambda s: (s > 0).any()),
    )

    # Fill in windows with no transactions so every household has all 10 windows.
    full_index = pd.MultiIndex.from_product(
        [per_window.index.get_level_values("HSHD_NUM").unique(), range(1, N_WINDOWS + 1)],
        names=["HSHD_NUM", "WINDOW"],
    )
    per_window = per_window.reindex(full_index)
    per_window["spend"] = per_window["spend"].fillna(0.0)
    per_window["active"] = per_window["active"].astype("boolean").fillna(False).astype(bool)
    return per_window.reset_index()


# ---------------------------------------------------------------------------
# Step 2: features and score, as of the end of a given window
# ---------------------------------------------------------------------------
def score_households(activity, as_of_window, high_risk_at=HIGH_RISK_AT, lost_after=LOST_AFTER):
    """Score every household using only windows 1..as_of_window.
    high_risk_at and lost_after can be changed to test other thresholds
    (see analysis/churn_thresholds.py); the score itself does not depend on them."""
    seen = activity[activity["WINDOW"] <= as_of_window]

    # Same-month comparison: this year's windows so far vs the same months last year.
    this_year_start = ((as_of_window - 1) // WINDOWS_PER_YEAR) * WINDOWS_PER_YEAR + 1
    this_year = range(this_year_start, as_of_window + 1)
    last_year = [w - WINDOWS_PER_YEAR for w in this_year]

    rows = []
    for hshd, g in seen.groupby("HSHD_NUM"):
        g = g.set_index("WINDOW")
        active_windows = g.index[g["active"]]
        if len(active_windows) == 0:
            continue  # nothing to score yet

        last_active = int(active_windows.max())
        windows_since_last = as_of_window - last_active

        active_this = int(g.loc[list(this_year), "active"].sum())
        active_last = int(g.loc[last_year, "active"].sum())
        spend_this = float(g.loc[list(this_year), "spend"].sum())
        spend_last = float(g.loc[last_year, "spend"].sum())

        recency = min(windows_since_last, RECENCY_CAP) / RECENCY_CAP
        if active_last > 0:
            frequency_drop = max(0.0, (active_last - active_this) / len(last_year))
        else:
            frequency_drop = 0.0  # new this year
        if spend_last > 0:
            spend_drop = min(1.0, max(0.0, 1 - spend_this / spend_last))
        else:
            spend_drop = 0.0  # new this year

        score = (WEIGHTS["recency"] * recency
                 + WEIGHTS["frequency"] * frequency_drop
                 + WEIGHTS["spend"] * spend_drop)

        if windows_since_last >= lost_after:
            label = "lost"
        elif score >= high_risk_at:
            label = "high_risk"
        elif score >= MEDIUM_RISK_AT:
            label = "medium_risk"
        else:
            label = "low_risk"

        rows.append({
            "HSHD_NUM": hshd,
            "score": round(score, 3),
            "label": label,
            "windows_active": len(active_windows),
            "last_active_window": last_active,
            "windows_since_last": windows_since_last,
            "active_windows_this_year": active_this,
            "active_windows_last_year": active_last,
            "spend_this_year": round(spend_this, 2),
            "spend_last_year": round(spend_last, 2),
        })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Step 3: write outputs for the web app and the dashboard
# ---------------------------------------------------------------------------
def write_outputs(scores):
    CHURN_DIR.mkdir(parents=True, exist_ok=True)
    for old in CHURN_DIR.glob("*.json"):  # remove files from a previous run
        old.unlink()

    feature_cols = [c for c in scores.columns if c not in ("HSHD_NUM", "score", "label")]
    for row in scores.to_dict("records"):
        payload = {
            "score": row["score"],
            "label": row["label"],
            "as_of": AS_OF_DATE,
            "model": MODEL_NAME,
            "features": {c: row[c] for c in feature_cols},
        }
        (CHURN_DIR / f"{int(row['HSHD_NUM'])}.json").write_text(json.dumps(payload, indent=2))

    scores.sort_values("score", ascending=False).to_csv(OUT_DIR / "churn_summary.csv", index=False)


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------
def print_section(title):
    print("\n" + "=" * 70)
    print(title)
    print("=" * 70)


def print_report(scores, activity):
    print_section(f"CHURN RISK AS OF {AS_OF_DATE} ({len(scores)} households)")
    order = ["lost", "high_risk", "medium_risk", "low_risk"]
    summary = scores.groupby("label").agg(
        households=("HSHD_NUM", "size"),
        avg_score=("score", "mean"),
        spend_2019=("spend_this_year", "sum"),
        spend_2018=("spend_last_year", "sum"),
    ).reindex(order)
    summary["share"] = summary["households"] / len(scores)
    print(summary.round(3).to_string())

    print_section("HIGHEST-RISK HOUSEHOLDS (not yet lost)")
    at_risk = scores[scores["label"] != "lost"].sort_values("score", ascending=False)
    print(at_risk.head(15).to_string(index=False))

    # Backtest: score as of window 7 (Sep 2019), outcome = no purchase in windows 8-10.
    # Only households that shopped in 2019 before the as-of date (window 6 or 7) count:
    # a household already gone in 2018 "staying gone" says nothing about prediction.
    print_section("BACKTEST: households active in Aug/Sep 2019, scored as of Sep 2019")
    past = score_households(activity, as_of_window=7)
    later = activity[activity["WINDOW"] >= 8].groupby("HSHD_NUM")["active"].any()
    past["left_oct_dec_2019"] = ~past["HSHD_NUM"].map(later).fillna(False).astype(bool)
    cohort = past[past["last_active_window"] >= 6]
    backtest = cohort.groupby("label").agg(
        households=("HSHD_NUM", "size"),
        left_later=("left_oct_dec_2019", "sum"),
    ).reindex(order).fillna(0).astype(int)
    print(backtest.to_string())
    leavers = cohort[cohort["left_oct_dec_2019"]]
    print(f"\n{len(leavers)} of {len(cohort)} households still shopping in 2019 made no purchase "
          f"in Oct-Dec 2019. Their Sep-2019 scores: {sorted(leavers['score'].tolist())}")
    print("Too few leavers to show the score predicts leaving; it describes current disengagement.")


def main():
    activity = load_window_activity()
    scores = score_households(activity, as_of_window=N_WINDOWS)
    write_outputs(scores)
    print(f"Wrote {len(scores)} files to {CHURN_DIR} and churn_summary.csv to {OUT_DIR}")
    print_report(scores, activity)


if __name__ == "__main__":
    main()
