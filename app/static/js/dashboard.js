// Dashboard charts (Chart.js 4). Data comes from window.DASH, rendered server-side.
(function () {
  if (typeof Chart === "undefined" || !window.DASH) return;
  const D = window.DASH;

  // Colors: one accent for the series that matters, grays for comparison / unknown.
  const ACCENT = "#4f46e5";
  const COMPARE = ["#b6bac6", "#d9dce3"];   // previous year, earlier years
  const UNKNOWN = "#d9dce3";
  const INK = "#0f172a", MUTED = "#64748b", GRID = "#eef0f4";

  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.color = MUTED;

  const money = v => "$" + Number(v).toLocaleString(undefined, {maximumFractionDigits: 0});
  const pct = (v, d = 0) => (v * 100).toFixed(d) + "%";

  // Draws each bar's value just past its end (horizontal bars only).
  const endLabels = {
    id: "endLabels",
    afterDatasetsDraw(chart, _args, opts) {
      if (!opts || !opts.format) return;
      const {ctx} = chart;
      ctx.save();
      ctx.font = "12px " + Chart.defaults.font.family;
      ctx.fillStyle = INK;
      ctx.textBaseline = "middle";
      chart.data.datasets.forEach((ds, i) => {
        chart.getDatasetMeta(i).data.forEach((bar, j) => {
          const v = ds.data[j];
          if (v === null || v === undefined) return;
          ctx.fillText(opts.format(v), bar.x + 6, bar.y);
        });
      });
      ctx.restore();
    }
  };

  const barStyle = {borderRadius: 4, borderSkipped: "start", maxBarThickness: 24, categoryPercentage: 0.7};

  function hBar(canvas, labels, values, colors, fmt, max) {
    return new Chart(canvas, {
      type: "bar",
      data: {labels, datasets: [{data: values, backgroundColor: colors, ...barStyle}]},
      options: {
        indexAxis: "y", responsive: true, maintainAspectRatio: false,
        layout: {padding: {right: 64}},
        plugins: {
          legend: {display: false},
          tooltip: {callbacks: {label: c => fmt(c.parsed.x)}},
          endLabels: {format: fmt}
        },
        scales: {
          x: {beginAtZero: true, max, grid: {color: GRID}, border: {display: false},
              ticks: {callback: v => fmt(v)}},
          y: {grid: {display: false}, border: {color: GRID}, ticks: {color: INK}}
        }
      },
      plugins: [endLabels]
    });
  }

  // 1. Spending trends: grouped columns, latest year in the accent color.
  const trendEl = document.getElementById("chartTrend");
  if (trendEl && D.trend.series.length) {
    const n = D.trend.series.length;
    const datasets = D.trend.series.map((s, i) => ({
      label: String(s.year),
      data: s.spend,
      backgroundColor: i === n - 1 ? ACCENT : COMPARE[Math.min(n - 2 - i, COMPARE.length - 1)],
      ...barStyle
    }));
    new Chart(trendEl, {
      type: "bar",
      data: {labels: D.trend.labels, datasets},
      options: {
        responsive: true, maintainAspectRatio: false,
        interaction: {mode: "index", intersect: false},
        plugins: {
          legend: {display: n > 1, position: "top", align: "start",
                   labels: {boxWidth: 12, boxHeight: 12, color: INK}},
          tooltip: {callbacks: {label: c => `${c.dataset.label}: ${c.parsed.y === null ? "—" : money(c.parsed.y)}`}}
        },
        scales: {
          y: {beginAtZero: true, grid: {color: GRID}, border: {display: false}, ticks: {callback: v => money(v)}},
          x: {grid: {display: false}, border: {color: GRID}, ticks: {color: INK}}
        }
      }
    });
  }

  // 2. Demographics: spend per household, switchable dimension.
  const demoEl = document.getElementById("chartDemo");
  const demoSel = document.getElementById("demoDim");
  let demoChart = null;
  function renderDemo(key) {
    const d = D.demo[key];
    if (!d || !demoEl) return;
    const groups = d.groups;
    const labels = groups.map(g => g.group);
    const values = groups.map(g => g.per_household);
    const colors = groups.map(g => g.group === "Unknown" ? UNKNOWN : ACCENT);
    if (demoChart) demoChart.destroy();
    demoChart = hBar(demoEl, labels, values, colors, money);
    document.getElementById("demoTakeaway").textContent =
      d.takeaway || "Not enough households in these filters to compare groups.";
    const tbody = document.querySelector("#demoTable tbody");
    tbody.replaceChildren(...groups.map(g => {
      const tr = document.createElement("tr");
      [g.group, String(g.households), money(g.per_household)].forEach((text, i) => {
        const td = document.createElement("td");
        td.textContent = text;
        if (i > 0) td.className = "num";
        tr.appendChild(td);
      });
      return tr;
    }));
  }
  if (demoSel) {
    demoSel.addEventListener("change", () => renderDemo(demoSel.value));
    renderDemo(demoSel.value);
  }

  // 3. Brand preference by income.
  const bg = D.brand.groups;
  const brandColors = bg.map(g => g.group === "Unknown" ? UNKNOWN : ACCENT);
  const privEl = document.getElementById("chartPrivate");
  if (privEl && bg.length) {
    hBar(privEl, bg.map(g => g.group), bg.map(g => g.private_share), brandColors, v => pct(v, 1));
  }
  const orgEl = document.getElementById("chartOrganic");
  if (orgEl && bg.length) {
    hBar(orgEl, bg.map(g => g.group), bg.map(g => g.organic_share), brandColors, v => pct(v, 1));
  }

  // 4. Churn risk by region: selected (or riskiest) region in the accent color.
  const riskEl = document.getElementById("chartRisk");
  if (riskEl && D.churn && D.churn.regions && D.churn.regions.length) {
    const regions = D.churn.regions;
    const focus = D.region || regions[0].region;
    hBar(riskEl,
         regions.map(r => r.region.charAt(0) + r.region.slice(1).toLowerCase()),
         regions.map(r => r.rate),
         regions.map(r => r.region === focus ? ACCENT : COMPARE[0]),
         v => pct(v));
  }
})();
