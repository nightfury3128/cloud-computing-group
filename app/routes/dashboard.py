"""Home dashboard: filtered KPIs, spending trends, demographics, brand preference
and churn KPIs (Requirement 6). Queries live in services/dashboard.py."""

from __future__ import annotations

from flask import Blueprint, render_template, request

from ..services import dashboard as dash
from .auth import login_required

bp = Blueprint("dashboard", __name__)


@bp.route("/dashboard", methods=("GET",))
@login_required
def home():
    options = dash.filter_options()
    filters, rejected = dash.parse_filters(request.args, options)
    data = dash.build(filters)
    return render_template(
        "dashboard.html",
        options=options,
        filters=filters,
        rejected=rejected,
        active=any(filters.values()),
        **data,
    )
