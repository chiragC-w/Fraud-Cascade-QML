// One same-origin request per visible portal page, never overlapping.
(() => {
  const activity = document.getElementById("activity");
  if (!activity) return;
  const live = document.getElementById("live");
  const recent = document.getElementById("recent");
  const connection = document.getElementById("connection");
  const endpoint = new URL(activity.dataset.feed, location.origin);
  if (live) endpoint.searchParams.set("job", live.dataset.job);
  let timer,
    busy = false,
    failures = 0;

  function display(job) {
    const state = document.getElementById("state");
    state.dataset.state = state.textContent = job.state;
    live.max = job.total;
    live.value = job.done;
    document.getElementById("count").textContent = job.done + " / " + job.total;
    let timing = job.elapsed + "s elapsed";
    if (job.state === "queued") timing = "Waiting for worker";
    if (job.state === "running")
      timing +=
        job.eta === null ? " · Estimating…" : " · ~" + job.eta + "s remaining";
    document.getElementById("time").textContent = timing;
    document.getElementById("issue").textContent = job.info.error || "";
    document.getElementById("retry-job").hidden = job.state !== "failed";
    const badges = Object.entries(job.info.routes || {}).map(
      ([route, count]) => {
        const badge = document.createElement("span");
        badge.className = "pill";
        badge.textContent = route + " · " + count;
        return badge;
      },
    );
    document.getElementById("routes").replaceChildren(...badges);
  }

  function historyRows(jobs) {
    const existing = new Map(
      Array.from(recent.children, (row) => [row.dataset.row, row]),
    );
    jobs.forEach((job, index) => {
      let row = existing.get(job.id);
      if (!row) {
        row = document.createElement("div");
        row.className = "row line";
        row.dataset.row = job.id;
        row.append(
          ...["a", "code", "span"].map((tag) => document.createElement(tag)),
        );
      }
      const [link, stamp, status] = row.children;
      link.href = "?job=" + encodeURIComponent(job.id);
      if (link.textContent !== job.source) link.textContent = job.source;
      if (job.id === live?.dataset.job)
        link.setAttribute("aria-current", "true");
      stamp.textContent = job.when;
      status.textContent = job.done + " / " + job.total + " · " + job.state;
      if (row !== recent.children[index])
        recent.insertBefore(row, recent.children[index] || null);
      existing.delete(job.id);
    });
    existing.forEach((row) => row.remove());
    document.getElementById("no-jobs").hidden = jobs.length > 0;
  }

  async function poll() {
    clearTimeout(timer);
    if (document.hidden || busy) return;
    busy = true;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 6000);
    let delay = 5000;
    try {
      const response = await fetch(endpoint, {
        cache: "no-store",
        signal: controller.signal,
      });
      if (!response.ok) throw Error();
      const { jobs } = await response.json();
      const active = jobs.find((job) =>
        ["running", "queued"].includes(job.state),
      );
      activity.hidden = !active;
      activity.textContent = active
        ? Math.floor((100 * active.done) / active.total) + "%"
        : "";
      if (active) delay = 800;
      if (recent) {
        historyRows(jobs.slice(0, 20));
        const selected = jobs.find((job) => job.id === live?.dataset.job);
        if (selected) display(selected);
        connection.dataset.live = "true";
        connection.textContent =
          live && !selected ? "Job unavailable in this run" : "Live updates on";
      }
      failures = 0;
    } catch {
      activity.hidden = true;
      delay = Math.min(15000, 1000 * 2 ** failures++);
      if (connection) {
        connection.dataset.live = "false";
        connection.textContent =
          "Updates paused · retrying in " + delay / 1000 + "s";
      }
    } finally {
      clearTimeout(timeout);
      busy = false;
      if (!document.hidden) timer = setTimeout(poll, delay);
    }
  }
  document.addEventListener("visibilitychange", poll);
  window.addEventListener("pageshow", poll);
  poll();
})();
const toggle = document.getElementById("all");
if (toggle) {
  const rows = Array.from(document.querySelectorAll("#triage [name=ids]"));
  const selection = document.getElementById("selection");
  const bulk = document.getElementById("bulk-summary");
  const submit = document.querySelector("#triage button.primary");
  function updateSelection() {
    const count = rows.filter((row) => row.checked).length;
    toggle.checked = count > 0 && count === rows.length;
    toggle.indeterminate = count > 0 && count < rows.length;
    if (!selection) return;
    selection.textContent = count + " selected";
    bulk.textContent = count
      ? "This action and note will apply to " + count + " selected case(s)."
      : "Select rows above to apply a shared action and note.";
    submit.disabled = !count;
  }
  toggle.onchange = () => {
    rows.forEach((row) => (row.checked = toggle.checked));
    updateSelection();
  };
  rows.forEach((row) => (row.onchange = updateSelection));
  window.addEventListener("pageshow", updateSelection);
  updateSelection();
}
for (const select of document.querySelectorAll(".filters select")) {
  select.value = new URLSearchParams(location.search).get(select.name) || "";
}
if (document.getElementById("eda")) {
  const data = JSON.parse(document.getElementById("eda").textContent);
  for (const [key, step] of Object.entries({
    classes: 1,
    raw: 100,
    log: 1,
    hours: 4,
    cycle: 2,
  })) {
    const values = data[key];
    const labels =
      key === "classes"
        ? ["Legitimate", "Fraud"]
        : values.map(
            (_, i) => i * step + (i === 6 && values.length === 7 ? "+" : ""),
          );
    new Chart(document.getElementById(key === "log" ? "logAmount" : key), {
      type: "bar",
      data: {
        labels,
        datasets: [
          {
            label: "Transactions",
            data: values,
            backgroundColor:
              key === "classes" ? ["#37496a", "#ba455b"] : "#6456d6",
            borderRadius: 4,
          },
        ],
      },
      options: {
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: { y: { type: key === "classes" ? "logarithmic" : "linear" } },
      },
    });
  }
}

// CSS handles disclosure. Anchor to the trigger when viewport measurements are available.
(() => {
  const cards = document.querySelectorAll(".hovercard");
  function place(card) {
    const box = card.getBoundingClientRect();
    const tip = card.querySelector(".help-copy");
    const half = tip.offsetWidth / 2;
    const center = box.left + box.width / 2;
    tip.style.left =
      Math.max(half + 12, Math.min(center, innerWidth - half - 12)) + "px";
    const above = box.top - tip.offsetHeight - 8;
    const below = box.bottom + 8;
    tip.style.bottom = "auto";
    const top =
      above >= 8 ? above : Math.min(below, innerHeight - tip.offsetHeight - 8);
    tip.style.top = Math.max(8, top) + "px";
  }
  for (const card of cards) {
    const show = () => {
      for (const other of cards)
        other.classList.toggle("dismissed", other !== card);
      place(card);
    };
    card.addEventListener("mouseenter", show);
    card.addEventListener("focusin", show);
  }
  function reposition() {
    document
      .querySelectorAll(".hovercard:is(:hover,:focus-within)")
      .forEach(place);
  }
  document.addEventListener("scroll", reposition, {
    capture: true,
    passive: true,
  });
  window.addEventListener("resize", reposition);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      for (const card of cards) card.classList.add("dismissed");
    }
  });
})();
