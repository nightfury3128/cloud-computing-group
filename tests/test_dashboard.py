"""Dashboard (Requirement 6): filters, computed takeaways and the page itself.
No database needed - the SQL helpers in app/services/dashboard.py are stubbed.

Run: python -m pytest tests/test_dashboard.py
"""

import pytest

from app.services import dashboard as dash

OPTIONS = {"year": ["2018", "2019"], "region": ["CENTRAL", "EAST", "SOUTH", "WEST"],
           "department": ["FOOD", "NON-FOOD", "PHARMA"], "loyalty": ["N", "Y"]}


def hh_row(hshd, spend, income=None, age=None, comp=None, size=None,
           private=0.0, organic=0.0, children=None):
    return {"hshd": hshd, "INCOME_RANGE": income, "AGE_RANGE": age, "HSHD_COMPOSITION": comp,
            "HH_SIZE": size, "CHILDREN": children, "spend": spend, "pos_spend": spend,
            "private_spend": private, "organic_spend": organic}


# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------
def test_valid_filters_are_kept():
    f, rejected = dash.parse_filters({"year": "2019", "region": "CENTRAL", "loyalty": "Y"}, OPTIONS)
    assert f == {"year": "2019", "region": "CENTRAL", "department": "", "loyalty": "Y"}
    assert rejected == []


def test_unknown_filter_values_are_rejected():
    f, rejected = dash.parse_filters(
        {"year": "1999", "region": "CENTRAL'; DROP TABLE households;--", "department": "FOOD"}, OPTIONS)
    assert f == {"year": "", "region": "", "department": "FOOD", "loyalty": ""}
    assert sorted(rejected) == ["region", "year"]


def test_filter_values_are_sql_parameters_not_text():
    where, params = dash._where({"year": "2019", "region": "WEST", "department": "FOOD", "loyalty": "N"})
    assert where.count("?") == 4
    assert params == [2019, "WEST", "FOOD", "N"]
    for value in ("WEST", "FOOD", "2019"):
        assert value not in where
    assert dash._where({k: "" for k in dash.FILTER_FIELDS}) == ("", [])


# ---------------------------------------------------------------------------
# Computed sections
# ---------------------------------------------------------------------------
def test_trend_takeaway_compares_same_weeks():
    spend = {(2018, 8): 100.0, (2018, 9): 100.0, (2019, 8): 150.0, (2019, 9): 90.0}
    text = dash._trend_takeaway(spend, [2018, 2019], [8, 9])
    assert "up 20%" in text            # 200 -> 240
    assert "August (+50%)" in text     # biggest absolute change


def test_trend_takeaway_single_year():
    text = dash._trend_takeaway({(2019, 8): 50.0}, [2019], [8])
    assert "Only 2019" in text


def test_kids_come_from_household_composition_not_children():
    rows = ([hh_row(i, 100, comp="2 Adults and Kids", children=None) for i in range(10)]
            + [hh_row(100 + i, 50, comp="2 Adults", children=None) for i in range(10)]
            + [hh_row(200, 70, comp=None, children="1")])
    kids = {g["group"]: g for g in dash.demographics(rows)["kids"]["groups"]}
    assert kids["With kids"]["households"] == 10
    assert kids["No kids"]["households"] == 10
    assert kids["Unknown"]["households"] == 1
    assert list(kids)[-1] == "Unknown"


def test_demographic_takeaway_ignores_unknown_and_small_groups():
    rows = ([hh_row(i, 100, income="UNDER 35K") for i in range(10)]
            + [hh_row(100 + i, 300, income="150K+") for i in range(10)]
            + [hh_row(200 + i, 900, income="75-99K") for i in range(3)]      # too small
            + [hh_row(300 + i, 5000, income=None) for i in range(20)])       # Unknown
    income = dash.demographics(rows)["income"]
    assert [g["group"] for g in income["groups"]] == ["UNDER 35K", "75-99K", "150K+", "Unknown"]
    text = income["takeaway"]
    assert "150K+" in text and "UNDER 35K" in text and "200% more" in text
    assert "75-99K" not in text and "Unknown" not in text


def test_brand_shares_by_income():
    rows = ([hh_row(i, 100, income="UNDER 35K", private=40, organic=1) for i in range(10)]
            + [hh_row(100 + i, 100, income="150K+", private=20, organic=8) for i in range(10)])
    brand = dash.brand_preference(rows)
    shares = {g["group"]: g for g in brand["groups"]}
    assert shares["UNDER 35K"]["private_share"] == pytest.approx(0.40)
    assert shares["150K+"]["organic_share"] == pytest.approx(0.08)
    assert brand["overall"]["private_share"] == pytest.approx(0.30)
    assert "highest for Income UNDER 35K (40.0%)" in brand["takeaway"]


def test_demographic_takeaway_says_about_the_same_when_gap_is_small():
    rows = ([hh_row(i, 694, income="UNDER 35K") for i in range(18)]
            + [hh_row(100 + i, 708, income="35-49K") for i in range(18)])
    text = dash.demographics(rows)["income"]["takeaway"]
    assert "about the same" in text and "spend the most" not in text
    assert "$694–$708" in text


def test_small_group_note():
    rows = ([hh_row(i, 100, income="UNDER 35K") for i in range(10)]
            + [hh_row(100 + i, 300, income="150K+") for i in range(10)]
            + [hh_row(200 + i, 900, income="75-99K") for i in range(3)])
    assert "1 group with fewer than 10 households is not compared." in \
        dash.demographics(rows)["income"]["takeaway"]


def test_brand_takeaway_about_the_same_and_no_spend():
    rows = ([hh_row(i, 100, income="UNDER 35K", private=30, organic=2) for i in range(10)]
            + [hh_row(100 + i, 100, income="150K+", private=29, organic=8) for i in range(10)])
    text = dash.brand_preference(rows)["takeaway"]
    assert "private label is about the same across them (29.0%–30.0%)" in text
    assert "organic is highest for Income 150K+ (8.0%)" in text
    empty = dash.brand_preference([])
    assert empty["overall"]["has_spend"] is False and empty["takeaway"] is None


def churn_rows(central=(15, 40), east=(2, 40)):
    """CENTRAL then EAST households; the first k of each region are risky."""
    rows, n = [], 0
    for region_k, region_n in (central, east):
        for i in range(region_n):
            risky = i < region_k
            label = ("lost" if i == 0 else "medium_risk") if risky else "low_risk"
            rows.append({"HSHD_NUM": n, "score": 0.5 if risky else 0.0, "label": label,
                         "spend_last_year": 100.0,
                         "spend_this_year": (0.0 if label == "lost" else 50.0) if risky else 110.0})
            n += 1
    return rows


def stub_churn_data(monkeypatch, central=(15, 40), east=(2, 40)):
    from app.services import analytics
    rows = churn_rows(central, east)
    monkeypatch.setattr(analytics, "load_churn_summary", lambda: rows)
    monkeypatch.setattr(analytics, "load_churn", lambda n: {"as_of": "2019-12-31"})
    monkeypatch.setattr(dash, "household_main_region",
                        lambda: {i: ("CENTRAL" if i < central[1] else "EAST") for i in range(len(rows))})
    monkeypatch.setattr(dash, "household_loyalty", lambda: {i: ("N" if i % 2 else "Y") for i in range(len(rows))})


@pytest.fixture
def stub_churn(monkeypatch):
    stub_churn_data(monkeypatch)


NO_FILTERS = {k: "" for k in dash.FILTER_FIELDS}


def test_churn_overview_counts_regions_and_spend(stub_churn):
    c = dash.churn_overview(NO_FILTERS)
    assert c["total"] == 80 and c["risky"] == 17
    assert {x["label"]: x["households"] for x in c["counts"]} == \
        {"lost": 2, "high_risk": 0, "medium_risk": 15, "low_risk": 63}
    assert c["regions"][0]["region"] == "CENTRAL" and c["regions"][0]["rate"] == pytest.approx(0.375)
    assert c["at_risk"]["change"] == pytest.approx(-0.5)
    assert "Central has the highest risk: 38% (15/40) vs 5% in the other regions, a clear difference" \
        in c["takeaway"]


def test_churn_region_not_named_without_clear_difference(monkeypatch):
    # 5/22 vs 10/65 (like loyalty=N in the real data): p is far above 0.05.
    stub_churn_data(monkeypatch, central=(5, 22), east=(10, 65))
    text = dash.churn_overview(NO_FILTERS)["takeaway"]
    assert "highest risk" not in text
    assert "no region differs clearly from the rest" in text


def test_churn_selected_region_is_described_not_ranked(stub_churn):
    c = dash.churn_overview({"year": "", "region": "EAST", "department": "", "loyalty": ""})
    assert c["total"] == 40 and c["risky"] == 2
    assert {r["region"] for r in c["regions"]} == {"CENTRAL", "EAST"}
    assert "East's risk rate is 5% (2/40) vs 38% in the other regions, a clear difference" in c["takeaway"]


def test_churn_missing_summary_returns_none(monkeypatch):
    from app.services import analytics
    monkeypatch.setattr(analytics, "load_churn_summary", lambda: None)
    assert dash.churn_overview(NO_FILTERS) is None


def test_fisher_matches_known_value():
    # Central 19/90 vs rest 23/257 from analysis/churn_profile.py: p = 0.004
    assert dash._fisher_p(19, 71, 23, 234) == pytest.approx(0.004, abs=0.0006)


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
@pytest.fixture
def page(client, monkeypatch, stub_churn):
    from app.services import auth as auth_service
    monkeypatch.setattr(auth_service, "get_user",
                        lambda uid: {"id": uid, "username": "tester", "email": "t@example.com"})
    seen = {}

    def fake_kpis(f):
        seen["filters"] = f
        return {"spend": 1000.0, "households": 20, "baskets": 50, "lines": 400,
                "per_household": 50.0, "per_basket": 20.0}

    monkeypatch.setattr(dash, "filter_options", lambda: OPTIONS)
    monkeypatch.setattr(dash, "kpis", fake_kpis)
    monkeypatch.setattr(dash, "spend_trend", lambda f: {
        "labels": ["Aug"], "series": [{"year": 2018, "spend": [100.0]}, {"year": 2019, "spend": [120.0]}],
        "years": [2018, 2019], "table": [{"month": "Aug", "2018": 100.0, "2019": 120.0}],
        "takeaway": "Spend in 2019 was up 20% on 2018 in the same weeks."})
    monkeypatch.setattr(dash, "household_rows", lambda f: (
        [hh_row(i, 100, income="UNDER 35K", comp="1 Adult and Kids", private=30) for i in range(10)]
        + [hh_row(100 + i, 200, income="150K+", comp="2 Adults", private=20, organic=5) for i in range(10)]))
    with client.session_transaction() as s:
        s["user_id"] = 1
    return client, seen


def test_dashboard_renders_all_sections(page):
    client, _ = page
    html = client.get("/dashboard").get_data(as_text=True)
    for text in ("Spending trends", "Who spends the most", "Brand preference by income", "Churn risk",
                 "Spend in 2019 was up 20%", "Income 150K+ households spend the most",
                 "Central has the highest risk", "main store region", 'name="region"', "CENTRAL"):
        assert text in html, text
    assert "Ignored unknown value" not in html
    assert 'id="chartTrend"' in html and 'id="chartRisk"' in html


def test_dashboard_applies_valid_filters(page):
    client, seen = page
    r = client.get("/dashboard?year=2019&region=EAST&loyalty=Y")
    assert r.status_code == 200
    assert seen["filters"] == {"year": "2019", "region": "EAST", "department": "", "loyalty": "Y"}
    assert '<option value="EAST" selected' in r.get_data(as_text=True)


def test_dashboard_ignores_bad_filters(page):
    client, seen = page
    r = client.get("/dashboard?region=MARS&year=1999")
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert seen["filters"] == {k: "" for k in dash.FILTER_FIELDS}
    assert "Ignored unknown value for: Year, Region" in html
