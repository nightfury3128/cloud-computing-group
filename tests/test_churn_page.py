"""Churn results (data/analytics/churn/*.json, from analysis/churn.py) show up on the
household page. No database needed: the SQL-backed helpers are replaced with stubs,
so only the churn card is being tested.

Run: python -m pytest tests/test_churn_page.py
"""

import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
CHURN_DIR = ROOT / "data" / "analytics" / "churn"
SUMMARY = ROOT / "data" / "analytics" / "churn_summary.csv"
LABELS = {"lost", "high_risk", "medium_risk", "low_risk"}

pytestmark = pytest.mark.skipif(not SUMMARY.exists(), reason="run analysis/churn.py first")


@pytest.fixture
def logged_in(client, monkeypatch):
    """A signed-in client whose household page doesn't touch Azure SQL."""
    from app.services import auth as auth_service
    from app.services import households as hh

    monkeypatch.setattr(auth_service, "get_user", lambda uid: {"id": uid, "username": "tester"})
    monkeypatch.setattr(hh, "get_household", lambda n: {"HSHD_NUM": n, "L": "Y"})
    monkeypatch.setattr(hh, "transactions_page", lambda n, page=1, per_page=50: ([], 1))
    monkeypatch.setattr(hh, "spending_summary", lambda n: {
        "lines": 0, "baskets": 0, "total_spend": 0, "total_units": 0,
        "first_date": None, "last_date": None})
    for name in ("household_trend", "household_by_department",
                 "household_by_commodity", "household_brand_mix"):
        monkeypatch.setattr(hh, name, lambda n, **kw: [])
    monkeypatch.setattr(hh, "private_label_savings", lambda n: {
        "private_spend": 0, "national_spend": 0, "total_spend": 0, "private_share_pct": 0.0,
        "est_savings_realised": 0, "est_savings_potential": 0})

    with client.session_transaction() as s:
        s["user_id"] = 1
    return client


def churn_card(html):
    """The text of the 'Churn risk' card."""
    start = html.index("Churn risk")
    return html[start:html.index("</article>", start)]


def test_every_json_matches_the_contract():
    """docs/INTEGRATION.md: score in [0, 1], short label, ISO as_of date."""
    files = list(CHURN_DIR.glob("*.json"))
    assert len(files) == len(pd.read_csv(SUMMARY))
    for f in files:
        d = json.loads(f.read_text())
        assert 0 <= d["score"] <= 1, f.name
        assert d["label"] in LABELS, f.name
        date.fromisoformat(d["as_of"])


@pytest.mark.parametrize("label", sorted(LABELS))
def test_household_page_shows_score_and_label(logged_in, label):
    row = pd.read_csv(SUMMARY).query("label == @label").iloc[0]
    r = logged_in.get(f"/household/{int(row.HSHD_NUM)}")
    assert r.status_code == 200
    card = churn_card(r.get_data(as_text=True))
    assert f"{round(row.score * 100):.0f}" in card
    assert label in card
    assert "2019-12-31" in card
    assert "Awaiting" not in card


def test_household_without_results_shows_awaiting(logged_in):
    scored = set(pd.read_csv(SUMMARY)["HSHD_NUM"])
    everyone = pd.read_csv(ROOT / "data" / "clean" / "households.csv")["HSHD_NUM"]
    unscored = int(next(n for n in everyone if n not in scored))
    r = logged_in.get(f"/household/{unscored}")
    assert r.status_code == 200
    assert "Awaiting churn results" in churn_card(r.get_data(as_text=True))
