const colors = ["#354862", "#0a988a", "#6858db"];
Chart.defaults.color = "#526279";
Chart.defaults.font.family = "Segoe UI, sans-serif";
function plot(id, type, labels, datasets, options = {}) {
  return new Chart(byId(id), {
    type,
    data: { labels, datasets },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: {
          display: datasets.length > 1 || type === "doughnut",
          position: "bottom",
        },
      },
      ...options,
    },
  });
}
const axis = (text) => ({ title: { display: true, text }, beginAtZero: true });
if (byId("report")) {
  const { names, ap, traffic, ci, curves } = JSON.parse(
    byId("report").textContent,
  );
  if (ap)
    plot(
      "ap",
      "bar",
      names,
      [{ label: "AP", data: ap, backgroundColor: colors, borderRadius: 5 }],
      { scales: { y: { max: 1, min: 0 } } },
    );
  if (traffic) {
    const labels = traffic.map(
      (v, i) =>
        ["Early exit", "Quantum band"][i] +
        " · " +
        v +
        " (" +
        ((100 * v) / (traffic[0] + traffic[1])).toFixed(1) +
        "%)",
    );
    plot("traffic", "doughnut", labels, [
      { data: traffic, backgroundColor: [colors[0], colors[2]], cutout: "72%" },
    ]);
  }
  if (ci)
    plot(
      "ci",
      "bar",
      names.slice(0, 2),
      [
        {
          data: ci.map((v) => v.ci95),
          barThickness: 15,
          backgroundColor: ci.map((v) =>
            v.interval_excludes_zero ? colors[2] : "#d48c1b",
          ),
        },
      ],
      {
        indexAxis: "y",
        scales: {
          x: {
            beginAtZero: true,
            grid: {
              color: (ctx) => (ctx.tick.value === 0 ? "#202945" : "#e5e9ef"),
            },
          },
        },
      },
    );
  if (curves) {
    function series(x, y) {
      return curves.map((rows, i) => ({
        label: names[i],
        borderColor: colors[i],
        backgroundColor: colors[i],
        pointRadius: 0,
        pointHitRadius: 7,
        borderWidth: 2,
        data: rows.map((r) => ({ x: r[x], y: r[y] })),
      }));
    }
    plot("pr", "line", undefined, series(1, 2), {
      scales: {
        x: { ...axis("Recall"), type: "linear", max: 1 },
        y: { ...axis("Precision"), max: 1 },
      },
    });
    let cost;
    const metric = byId("metric");
    function sensitivity() {
      cost?.destroy();
      cost = plot("cost", "line", undefined, series(0, +metric.value), {
        scales: {
          x: {
            type: "logarithmic",
            title: { display: true, text: "Threshold" },
          },
          y: axis(metric.selectedOptions[0].text),
        },
      });
    }
    metric.onchange = sensitivity;
    sensitivity();
  }
}
if (byId("variance")) {
  const values = JSON.parse(byId("ratios").textContent);
  plot(
    "variance",
    "bar",
    values.map((_, i) => "PC" + (i + 1)),
    [{ label: "Variance ratio", data: values, backgroundColor: colors[2] }],
  );
}
if (byId("matrix")) {
  const matrix = JSON.parse(byId("cells").textContent);
  for (const [i, row] of matrix.entries()) {
    const line = document.createElement("div");
    row.forEach((v, j) => {
      const cell = document.createElement("span");
      cell.style.background = "rgba(83,63,194," + v + ")";
      cell.title = "[" + i + ", " + j + "] " + v;
      line.append(cell);
    });
    byId("matrix").append(line);
  }
}
