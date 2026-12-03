"""Data behind the /dashboard page (Member B, Requirement 6).

Four sections, all driven by the same filters (year, store region, department, loyalty):
  1. Spending trends     - spend per month, each year side by side (same weeks)
  2. Demographics        - spend per household by income, age, children, household size
  3. Brand preference    - private-label and natural/organic share of spend, by income
  4. Churn KPIs          - from data/analytics/churn_summary.csv (analysis/churn.py)

Sections 1-3 query Azure SQL with parameterised SQL, so uploaded CSVs show up.
Every "takeaway" sentence is computed from the numbers on the page, never hard-coded.

Filter values are only accepted if they exist in the data (allow-list built from
DISTINCT queries); anything else is ignored and reported back to the page.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from math import comb

from . import analytics, db

FILTER_FIELDS = ("year", "region", "department", "loyalty")

# Shared FROM clause: one row per transaction line, with product and household attributes.
_FROM = """
    FROM dbo.transactions t
    LEFT JOIN dbo.products   p ON p.PRODUCT_NUM = t.PRODUCT_NUM
    LEFT JOIN dbo.households h ON h.HSHD_NUM    = t.HSHD_NUM
"""

UNKNOWN = "Unknown"
MIN_GROUP = 10   # households; smaller groups are shown but left out of takeaways
MIN_GAP = 0.10   # top vs bottom must differ by 10%+ (relative) before a takeaway names a winner
MAX_P = 0.05     # churn regions: only call one out if Fisher's exact test gives p < 0.05

# Demographic dimensions: (title, household field or derived key, known order, label prefix)
DIMENSIONS = {
    "income": ("Income range", "INCOME_RANGE",
               ["UNDER 35K", "35-49K", "50-74K", "75-99K", "100-150K", "150K+"], "Income "),
    "age": ("Age range", "AGE_RANGE",
            ["19-24", "25-34", "35-44", "45-54", "55-64", "65-74", "75+"], "Age "),
    "kids": ("Children", "KIDS", ["With kids", "No kids"], ""),
    "size": ("Household size", "HH_SIZE", ["1", "2", "3", "4", "5+"], "Size "),
}

CHURN_LABELS = ["lost", "high_risk", "medium_risk", "low_risk"]
RISKY = {"lost", "high_risk", "medium_risk"}


# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------
def filter_options() -> dict[str, list[str]]:
    """Allowed values for each filter, taken from the data itself."""
    def distinct(sql: str) -> list[str]:
        return [str(r["v"]) for r in db.query(sql) if r["v"] is not None and str(r["v"]).strip()]

    return {
        "year": distinct("SELECT DISTINCT YEAR AS v FROM dbo.transactions ORDER BY v"),
        "region": distinct("SELECT DISTINCT STORE_R AS v FROM dbo.transactions ORDER BY v"),
        "department": distinct("SELECT DISTINCT DEPARTMENT AS v FROM dbo.products ORDER BY v"),
        "loyalty": distinct("SELECT DISTINCT L AS v FROM dbo.households ORDER BY v"),
    }


def parse_filters(args, options: dict[str, list[str]]) -> tuple[dict[str, str], list[str]]:
    """Keep only values that appear in `options`. Returns (filters, rejected field names)."""
    chosen, rejected = {}, []
    for key in FILTER_FIELDS:
        raw = (args.get(key) or "").strip()
        if raw and raw in options.get(key, []):
            chosen[key] = raw
        else:
            chosen[key] = ""
            if raw:
                rejected.append(key)
    return chosen, rejected


def _where(f: dict[str, str]) -> tuple[str, list]:
    clauses, params = [], []
    if f.get("year"):
        clauses.append("t.YEAR = ?")
        params.append(int(f["year"]))
    if f.get("region"):
        clauses.append("t.STORE_R = ?")
        params.append(f["region"])
    if f.get("department"):
        clauses.append("p.DEPARTMENT = ?")
        params.append(f["department"])
    if f.get("loyalty"):
        clauses.append("h.L = ?")
        params.append(f["loyalty"])
    return (" WHERE " + " AND ".join(clauses)) if clauses else "", params


# ---------------------------------------------------------------------------
# Small formatting helpers for takeaways
# ---------------------------------------------------------------------------
def _money(v: float) -> str:
    return f"${v:,.0f}"


def _pct(v: float) -> str:
    return f"{v:.0%}"


def _num(v) -> float:
    return float(v or 0)


# ---------------------------------------------------------------------------
# KPIs
# ---------------------------------------------------------------------------
def kpis(f: dict[str, str]) -> dict:
    where, params = _where(f)
    row = db.query_one(
        f"""
        SELECT COALESCE(SUM(t.SPEND), 0)     AS spend,
               COUNT(DISTINCT t.HSHD_NUM)    AS households,
               COUNT(DISTINCT t.BASKET_NUM)  AS baskets,
               COUNT(*)                      AS lines
        {_FROM}{where}
        """,
        params,
    ) or {}
    spend = _num(row.get("spend"))
    households = int(row.get("households") or 0)
    baskets = int(row.get("baskets") or 0)
    return {
        "spend": spend,
        "households": households,
        "baskets": baskets,
        "lines": int(row.get("lines") or 0),
        "per_household": spend / households if households else 0.0,
        "per_basket": spend / baskets if baskets else 0.0,
    }


# ---------------------------------------------------------------------------
# 1. Spending trends
# ---------------------------------------------------------------------------
def spend_trend(f: dict[str, str]) -> dict:
    where, params = _where(f)
    rows = db.query(
        f"""
        SELECT YEAR(t.[DATE])  AS year,
               MONTH(t.[DATE]) AS month,
               COALESCE(SUM(t.SPEND), 0)    AS spend,
               COUNT(DISTINCT t.BASKET_NUM) AS baskets
        {_FROM}{where}
        GROUP BY YEAR(t.[DATE]), MONTH(t.[DATE])
        ORDER BY year, month
        """,
        params,
    )
    spend = {(int(r["year"]), int(r["month"])): _num(r["spend"]) for r in rows}
    years = sorted({y for y, _ in spend})
    months = sorted({m for _, m in spend})
    series = [{"year": y, "spend": [spend.get((y, m)) for m in months]} for y in years]
    table = [{"month": calendar.month_abbr[m],
              **{str(y): spend.get((y, m)) for y in years}} for m in months]
    return {
        "labels": [calendar.month_abbr[m] for m in months],
        "series": series,
        "years": years,
        "table": table,
        "takeaway": _trend_takeaway(spend, years, months),
    }


def _trend_takeaway(spend, years, months) -> str | None:
    if not years:
        return None
    if len(years) == 1:
        return (f"Only {years[0]} is in view, with {_money(sum(spend.values()))} of spend. "
                "Clear the Year filter to compare years.")
    y0, y1 = years[-2], years[-1]
    common = [m for m in months if (y0, m) in spend and (y1, m) in spend]
    if not common:
        return None
    s0 = sum(spend[(y0, m)] for m in common)
    s1 = sum(spend[(y1, m)] for m in common)
    if s0 <= 0:
        return None
    change = s1 / s0 - 1
    by_month = {m: spend[(y1, m)] / spend[(y0, m)] - 1 for m in common if spend[(y0, m)] > 0}
    biggest = max(by_month, key=lambda m: abs(by_month[m]))
    direction = "up" if change >= 0 else "down"
    return (f"Spend in {y1} was {direction} {_pct(abs(change))} on {y0} in the same weeks "
            f"({_money(s0)} → {_money(s1)}). The biggest change was in "
            f"{calendar.month_name[biggest]} ({by_month[biggest]:+.0%}).")


# ---------------------------------------------------------------------------
# Per-household rows: feed both demographics and brand preference
# ---------------------------------------------------------------------------
def household_rows(f: dict[str, str]) -> list[dict]:
    where, params = _where(f)
    return db.query(
        f"""
        SELECT t.HSHD_NUM AS hshd,
               h.INCOME_RANGE, h.AGE_RANGE, h.HSHD_COMPOSITION, h.HH_SIZE,
               COALESCE(SUM(t.SPEND), 0) AS spend,
               COALESCE(SUM(CASE WHEN t.SPEND > 0 THEN t.SPEND END), 0) AS pos_spend,
               COALESCE(SUM(CASE WHEN t.SPEND > 0 AND p.BRAND_TY = 'PRIVATE'
                                 THEN t.SPEND END), 0) AS private_spend,
               COALESCE(SUM(CASE WHEN t.SPEND > 0 AND p.NATURAL_ORGANIC_FLAG = 'Y'
                                 THEN t.SPEND END), 0) AS organic_spend
        {_FROM}{where}
        GROUP BY t.HSHD_NUM, h.INCOME_RANGE, h.AGE_RANGE, h.HSHD_COMPOSITION, h.HH_SIZE
        """,
        params,
    )


def _group_value(row: dict, field: str) -> str:
    if field == "KIDS":
        comp = row.get("HSHD_COMPOSITION")
        if not comp:
            return UNKNOWN
        return "With kids" if "Kids" in comp else "No kids"
    value = row.get(field)
    return str(value).strip() if value not in (None, "") else UNKNOWN


def _ordered(groups, known: list[str]) -> list[str]:
    first = [g for g in known if g in groups]
    extra = sorted(g for g in groups if g not in known and g != UNKNOWN)
    last = [UNKNOWN] if UNKNOWN in groups else []
    return first + extra + last


# ---------------------------------------------------------------------------
# 2. Demographics
# ---------------------------------------------------------------------------
def demographics(rows: list[dict]) -> dict:
    out = {}
    for key, (title, field, known, prefix) in DIMENSIONS.items():
        spend, count = defaultdict(float), defaultdict(int)
        for r in rows:
            g = _group_value(r, field)
            spend[g] += _num(r["spend"])
            count[g] += 1
        order = _ordered(spend, known)
        groups = [{"group": g, "households": count[g], "spend": spend[g],
                   "per_household": spend[g] / count[g] if count[g] else 0.0} for g in order]
        out[key] = {"title": title, "groups": groups,
                    "takeaway": _demo_takeaway(groups, prefix)}
    return out


def _usable(groups: list[dict]) -> tuple[list[dict], str]:
    """Groups big enough to compare, plus a note about the ones left out."""
    usable = [g for g in groups if g["group"] != UNKNOWN and g["households"] >= MIN_GROUP]
    small = [g for g in groups if g["group"] != UNKNOWN and g["households"] < MIN_GROUP]
    note = ""
    if small:
        n = len(small)
        note = (f" {n} group{'s' if n > 1 else ''} with fewer than {MIN_GROUP} households "
                f"{'are' if n > 1 else 'is'} not compared.")
    return usable, note


def _gap(hi: float, lo: float) -> float | None:
    """Relative difference between the top and bottom value (None if lo <= 0)."""
    return hi / lo - 1 if lo > 0 else None


def _demo_takeaway(groups: list[dict], prefix: str) -> str | None:
    usable, note = _usable(groups)
    if len(usable) < 2:
        return None
    hi = max(usable, key=lambda g: g["per_household"])
    lo = min(usable, key=lambda g: g["per_household"])
    more = _gap(hi["per_household"], lo["per_household"])
    if more is None:
        return None
    if more < MIN_GAP:
        return (f"Groups with {MIN_GROUP}+ households spend about the same per household "
                f"({_money(lo['per_household'])}–{_money(hi['per_household'])}, "
                f"under {_pct(MIN_GAP)} apart).{note}")
    return (f"{prefix}{hi['group']} households spend the most per household "
            f"({_money(hi['per_household'])}, {hi['households']} households), "
            f"{_pct(more)} more than {prefix}{lo['group']} "
            f"({_money(lo['per_household'])}, {lo['households']} households).{note}")


# ---------------------------------------------------------------------------
# 3. Brand preference
# ---------------------------------------------------------------------------
def brand_preference(rows: list[dict]) -> dict:
    _, field, known, prefix = DIMENSIONS["income"]
    pos, private, organic, count = (defaultdict(float), defaultdict(float),
                                    defaultdict(float), defaultdict(int))
    for r in rows:
        g = _group_value(r, field)
        pos[g] += _num(r["pos_spend"])
        private[g] += _num(r["private_spend"])
        organic[g] += _num(r["organic_spend"])
        count[g] += 1
    order = _ordered(pos, known)
    groups = [{"group": g, "households": count[g],
               "private_share": private[g] / pos[g] if pos[g] else 0.0,
               "organic_share": organic[g] / pos[g] if pos[g] else 0.0} for g in order]
    total_pos = sum(pos.values())
    overall = {
        "has_spend": total_pos > 0,
        "private_share": sum(private.values()) / total_pos if total_pos else 0.0,
        "organic_share": sum(organic.values()) / total_pos if total_pos else 0.0,
    }
    return {
        "groups": groups,
        "overall": overall,
        "takeaway": _brand_takeaway(groups, overall, prefix),
    }


def _share_sentence(usable, key, name, prefix) -> str:
    """'<name> is highest for X (a) and lowest for Y (b)' - or 'about the same' if close."""
    hi = max(usable, key=lambda g: g[key])
    lo = min(usable, key=lambda g: g[key])
    gap = _gap(hi[key], lo[key])
    if gap is None or gap < MIN_GAP:
        return f"{name} is about the same across them ({lo[key]:.1%}–{hi[key]:.1%})"
    return (f"{name} is highest for {prefix}{hi['group']} ({hi[key]:.1%}) "
            f"and lowest for {prefix}{lo['group']} ({lo[key]:.1%})")


def _brand_takeaway(groups, overall, prefix) -> str | None:
    if not overall["has_spend"]:
        return None
    usable, note = _usable(groups)
    if len(usable) < 2:
        return None
    return (f"Private label is {_pct(overall['private_share'])} of spend overall and natural/organic "
            f"{overall['organic_share']:.1%}. Among income groups with {MIN_GROUP}+ households, "
            f"{_share_sentence(usable, 'private_share', 'private label', prefix)}; "
            f"{_share_sentence(usable, 'organic_share', 'organic', prefix)}.{note}")


# ---------------------------------------------------------------------------
# 4. Churn KPIs
# ---------------------------------------------------------------------------
def household_main_region() -> dict[int, str]:
    """Each household's most-used store region (ties: alphabetical)."""
    rows = db.query(
        "SELECT HSHD_NUM AS hshd, STORE_R AS region, COUNT(*) AS n "
        "FROM dbo.transactions GROUP BY HSHD_NUM, STORE_R"
    )
    best: dict[int, tuple[int, str]] = {}
    for r in rows:
        h, region, n = int(r["hshd"]), r["region"], int(r["n"])
        if region is None:
            continue
        cur = best.get(h)
        if cur is None or n > cur[0] or (n == cur[0] and region < cur[1]):
            best[h] = (n, region)
    return {h: region for h, (_, region) in best.items()}


def household_loyalty() -> dict[int, str]:
    return {int(r["hshd"]): r["L"] for r in
            db.query("SELECT HSHD_NUM AS hshd, L FROM dbo.households")}


def churn_overview(f: dict[str, str]) -> dict | None:
    summary = analytics.load_churn_summary()
    if not summary:
        return None
    region_of = household_main_region()
    loyalty_of = household_loyalty() if f.get("loyalty") else {}

    # Loyalty filter applies everywhere; the region filter narrows the counts but the
    # region chart keeps every region so they can be compared.
    base = [r for r in summary
            if not f.get("loyalty") or loyalty_of.get(r["HSHD_NUM"]) == f["loyalty"]]
    rows = [r for r in base if not f.get("region") or region_of.get(r["HSHD_NUM"]) == f["region"]]
    if not rows:
        return {"total": 0, "counts": [], "regions": [], "takeaway": None}

    counts = [{"label": lab, "households": sum(1 for r in rows if r["label"] == lab)}
              for lab in CHURN_LABELS]
    risky = sum(c["households"] for c in counts if c["label"] in RISKY)

    by_region = defaultdict(lambda: [0, 0])  # region -> [risky, households]
    for r in base:
        region = region_of.get(r["HSHD_NUM"])
        if region:
            by_region[region][1] += 1
            by_region[region][0] += r["label"] in RISKY
    regions = sorted(({"region": reg, "risky": k, "households": n, "rate": k / n}
                      for reg, (k, n) in by_region.items() if n),
                     key=lambda d: d["rate"], reverse=True)

    def spend_change(labels):
        group = [r for r in rows if r["label"] in labels]
        before = sum(_num(r.get("spend_last_year")) for r in group)
        after = sum(_num(r.get("spend_this_year")) for r in group)
        return {"households": len(group), "before": before, "after": after,
                "change": after / before - 1 if before else None}

    at_risk = spend_change({"high_risk", "medium_risk"})
    stable = spend_change({"low_risk"})

    first = analytics.load_churn(rows[0]["HSHD_NUM"]) or {}
    return {
        "total": len(rows),
        "risky": risky,
        "risky_share": risky / len(rows),
        "counts": counts,
        "regions": regions,
        "at_risk": at_risk,
        "stable": stable,
        "as_of": first.get("as_of"),
        "takeaway": _churn_takeaway(len(rows), risky, regions, at_risk, stable, f),
    }


def _fisher_p(a: int, b: int, c: int, d: int) -> float:
    """Two-sided Fisher's exact test for [[a, b], [c, d]] (same test as the churn report)."""
    row1, col1, n = a + b, a + c, a + b + c + d

    def prob(x):
        return comb(col1, x) * comb(n - col1, row1 - x) / comb(n, row1)

    observed = prob(a)
    lo, hi = max(0, row1 + col1 - n), min(row1, col1)
    return sum(prob(x) for x in range(lo, hi + 1) if prob(x) <= observed * (1 + 1e-9))


def _region_sentence(regions, f) -> str | None:
    """Compare the selected region (or the riskiest one) with the rest. Name it only if the
    gap is 10%+ and Fisher's exact test gives p < 0.05; otherwise say no region stands out."""
    usable = [r for r in regions if r["households"] >= MIN_GROUP]
    if len(usable) < 2:
        return None
    selected = [r for r in usable if r["region"] == f.get("region")]
    focus = selected[0] if selected else usable[0]
    rest = [r for r in usable if r is not focus]
    rest_k = sum(r["risky"] for r in rest)
    rest_n = sum(r["households"] for r in rest)
    rest_rate = rest_k / rest_n
    p = _fisher_p(focus["risky"], focus["households"] - focus["risky"], rest_k, rest_n - rest_k)
    gap = abs(focus["rate"] - rest_rate) / max(focus["rate"], rest_rate) if max(focus["rate"], rest_rate) else 0
    name = focus["region"].title()
    figures = f"{_pct(focus['rate'])} ({focus['risky']}/{focus['households']}) vs {_pct(rest_rate)}"
    if p < MAX_P and gap >= MIN_GAP:
        lead = f"{name} has the highest risk:" if not selected else f"{name}'s risk rate is"
        return f"{lead} {figures} in the other regions, a clear difference (p = {p:.3f})."
    if selected:
        return (f"{name}'s risk rate is {figures} in the other regions, which is not a clear "
                f"difference with this many households (p = {p:.2f}).")
    low = min(r["rate"] for r in usable)
    return (f"Risk ranges from {_pct(low)} to {_pct(focus['rate'])} across regions, but no region "
            f"differs clearly from the rest with this many households (p = {p:.2f}).")


def _churn_takeaway(total, risky, regions, at_risk, stable, f) -> str | None:
    parts = [f"{_pct(risky / total)} of households ({risky} of {total}) are lost or at risk."]
    region_part = _region_sentence(regions, f)
    if region_part:
        parts.append(region_part)
    if at_risk["change"] is not None and stable["change"] is not None:
        parts.append(f"High/medium-risk households changed spend by {at_risk['change']:+.0%} "
                     f"year over year, while low-risk households changed {stable['change']:+.0%}.")
    return " ".join(parts)


# ---------------------------------------------------------------------------
# Everything the page needs
# ---------------------------------------------------------------------------
def build(f: dict[str, str]) -> dict:
    rows = household_rows(f)
    return {
        "kpis": kpis(f),
        "trend": spend_trend(f),
        "demo": demographics(rows),
        "brand": brand_preference(rows),
        "churn": churn_overview(f),
    }
