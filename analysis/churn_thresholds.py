"""
Threshold testing for the churn labels (Requirement 8).

Compares several settings of the two label rules in analysis/churn.py:
  - HIGH_RISK_AT : score threshold for "high_risk"      (tested 0.30-0.50)
  - LOST_AFTER   : missed most-recent windows -> "lost"  (tested 2 and 3)
The score itself is the same in every setting; only the labels change.

Backtest set-up: label households as of Sep 2019 (window 7) and look at Oct-Dec 2019
(windows 8-10). Two separate questions, kept apart on purpose:

  1. Is the "lost" label stable?  Of households labelled lost in Sep 2019, how many still made
     no purchase in Oct-Dec 2019? (A lost household that comes back was labelled wrongly.)
     This measures persistence of absence, NOT prediction.
  2. Does the score predict leaving?  Only households that shopped in 2019 before the as-of
     date (window 6 or 7) can newly leave. Of those, which ones made no purchase in Oct-Dec
     2019 ("new leavers"), and were they flagged? There are only 6 new leavers, so this is
     reported honestly but is far too small to prove anything.

Finally an EXPLORATORY check (n = 6 leavers): would other simple signals have ranked the new
leavers higher than the score did? Reported as AUC (0.5 = no better than chance).

Output: ./data/analytics/churn_thresholds.csv  (one row per setting)

Run from the project root (after analysis/clean.py):
    python analysis/churn_thresholds.py
"""

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import churn  # noqa: E402  (reuse the exact scoring code)

HIGH_RISK_OPTIONS = [0.30, 0.35, 0.40, 0.45, 0.50]
LOST_AFTER_OPTIONS = [2, 3]
BACKTEST_AT = 7          # score as of Sep 2019
LABELS = ["lost", "high_risk", "medium_risk", "low_risk"]


def no_purchase_after(activity, window):
    """True for households with no purchase in any window after `window`."""
    later = activity[activity["WINDOW"] > window].groupby("HSHD_NUM")["active"].any()
    return ~later


def backtest_frame(activity, high_risk_at=churn.HIGH_RISK_AT, lost_after=churn.LOST_AFTER):
    past = churn.score_households(activity, BACKTEST_AT, high_risk_at, lost_after)
    past["absent_later"] = (past["HSHD_NUM"].map(no_purchase_after(activity, BACKTEST_AT))
                            .fillna(False).astype(bool))
    # Still shopping in 2019 before the as-of date (window 6 = Aug 2019 or later) -> could newly leave.
    past["active_2019"] = past["last_active_window"] >= churn.WINDOWS_PER_YEAR + 1
    return past


def evaluate(activity, high_risk_at, lost_after):
    now = churn.score_households(activity, churn.N_WINDOWS, high_risk_at, lost_after)
    past = backtest_frame(activity, high_risk_at, lost_after)

    row = {"high_risk_at": high_risk_at, "lost_after": lost_after}
    counts = now["label"].value_counts()
    for label in LABELS:
        row[f"n_{label}"] = int(counts.get(label, 0))

    # 1. Label stability of "lost"
    lost = past[past["label"] == "lost"]
    row["sep_lost"] = len(lost)
    row["sep_lost_stayed_away"] = lost["absent_later"].mean() if len(lost) else float("nan")

    # 2. New leavers among households still shopping in 2019
    cohort = past[past["active_2019"]]
    row["cohort"] = len(cohort)
    row["cohort_high_risk"] = int((cohort["label"] == "high_risk").sum())
    row["new_leavers"] = int(cohort["absent_later"].sum())
    flagged = cohort["label"].isin(["high_risk", "medium_risk"])
    row["new_leavers_flagged"] = int((flagged & cohort["absent_later"]).sum())
    return row


def auc(signal, outcome):
    """Probability that a random leaver ranks above a random stayer on `signal`."""
    d = pd.DataFrame({"x": signal, "y": outcome}).dropna()
    ranks = d["x"].rank()
    n1 = int(d["y"].sum())
    n0 = len(d) - n1
    return (ranks[d["y"]].sum() - n1 * (n1 + 1) / 2) / (n1 * n0), n1


def exploratory_signals(activity):
    past = backtest_frame(activity)
    cohort = past[past["active_2019"]].copy()
    # Higher value = more at risk, for every signal.
    signals = {
        "churn score": cohort["score"],
        "spend decline (2019 vs same weeks 2018)":
            1 - cohort["spend_this_year"] / cohort["spend_last_year"].where(cohort["spend_last_year"] > 0),
        "frequency drop (windows 2019 vs 2018)":
            cohort["active_windows_last_year"] - cohort["active_windows_this_year"],
        "short history (fewer windows shopped)": -cohort["windows_active"],
        "low spend so far in 2019": -cohort["spend_this_year"],
    }
    print("\nEXPLORATORY (only 6 new leavers): how well does each signal rank them? AUC, 0.5 = chance")
    for name, values in signals.items():
        a, n1 = auc(values, cohort["absent_later"])
        print(f"  {name:42s} AUC {a:.2f}  (leavers with a value: {n1})")

    leavers = cohort[cohort["absent_later"]]
    cols = ["HSHD_NUM", "score", "label", "windows_active", "last_active_window",
            "active_windows_last_year", "active_windows_this_year", "spend_last_year", "spend_this_year"]
    print("\nTHE NEW LEAVERS (as of Sep 2019)")
    print(leavers[cols].to_string(index=False))
    short = cohort["windows_active"] <= 3
    print(f"\nHouseholds with a short history (<= 3 windows): {int(short.sum())}, "
          f"of which left: {int((short & cohort['absent_later']).sum())}. "
          f"Others: {int((~short).sum())}, of which left: {int((~short & cohort['absent_later']).sum())}.")


def main():
    activity = churn.load_window_activity()
    results = pd.DataFrame([evaluate(activity, h, l)
                            for l in LOST_AFTER_OPTIONS for h in HIGH_RISK_OPTIONS])
    results.to_csv(churn.OUT_DIR / "churn_thresholds.csv", index=False)

    pd.set_option("display.width", 200)
    print("LABEL COUNTS AS OF DEC 2019, AND SEP-2019 BACKTEST")
    print(results.round(3).to_string(index=False))
    print("\nsep_lost_stayed_away = share of households labelled lost in Sep 2019 that made no purchase")
    print("  in Oct-Dec 2019 (label stability; measures persistence, not prediction).")
    print("new_leavers_flagged = new leavers (shopping in 2019, then gone) labelled high or medium risk.")

    exploratory_signals(activity)


if __name__ == "__main__":
    main()
