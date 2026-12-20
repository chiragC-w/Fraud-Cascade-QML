const byId = (id) => document.getElementById(id);
const form = document.querySelector('form[action="#decision"]');
if (form) {
  const submit = form.querySelector("button.primary");
  const label = submit.textContent;
  form.addEventListener("submit", () => {
    submit.disabled = true;
    submit.textContent = "Scoring transaction…";
  });
  window.addEventListener("pageshow", () => {
    submit.disabled = false;
    submit.textContent = label;
  });
  const fill = ({ Time, Amount, V }) => {
    if (!Number.isFinite(Time) || Time < 0)
      throw Error("Time must be a number of zero or more.");
    if (!Number.isFinite(Amount) || Amount < 0)
      throw Error("Amount must be a number of zero or more.");
    if (!Array.isArray(V) || V.length !== 28)
      throw Error("Supply V as an array of 28 numbers.");
    const bad = V.findIndex((value) => !Number.isFinite(value));
    if (bad >= 0) throw Error("Enter a finite number for V" + (bad + 1) + ".");
    [Time, Amount, ...V].forEach((value, i) => {
      form.elements[["Time", "Amount"][i] || "V" + (i - 1)].value = value;
    });
    form.dispatchEvent(new Event("input"));
  };
  form.oninput = () => {
    byId("decision").textContent =
      "Inputs changed. Score the transaction to update the decision.";
  };
  document.querySelectorAll("[data-demo]").forEach(
    (button) =>
      (button.onclick = () => {
        const V = Array(28).fill(0);
        if (button.dataset.demo === "1") V.fill(0.1);
        if (button.dataset.demo === "2")
          V.splice(
            0,
            18,
            -3,
            3,
            -6,
            5,
            -2,
            -2,
            -5,
            1,
            -3,
            -6,
            5,
            -7,
            0,
            -8,
            0,
            -4,
            -7,
            -3,
          );
        if (button.dataset.demo === "3") V[0] = 20;
        fill({ Time: 3600, Amount: 42, V });
      }),
  );
  const area = document.querySelector("textarea");
  byId("apply").onclick = () => {
    try {
      const data = JSON.parse(area.value);
      if (!data || typeof data !== "object" || Array.isArray(data))
        throw Error("Paste one transaction object with Time, Amount and V.");
      if (!("V" in data))
        data.V = Array.from({ length: 28 }, (_, i) => data["V" + (i + 1)]);
      fill(data);
      byId("feedback").textContent = "Imported. Review the fields below.";
    } catch (error) {
      byId("feedback").textContent =
        error instanceof SyntaxError
          ? "Invalid JSON. Use double quotes and check commas and brackets."
          : error.message;
    }
  };
  document.querySelector("[type=file]").onchange = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    if (file.size > 65536)
      return (byId("feedback").textContent = "Choose a file under 64 KiB.");
    try {
      area.value = await file.text();
    } catch {
      byId("feedback").textContent =
        "Cannot read this file. Choose it again or paste the JSON.";
      return;
    }
    byId("apply").click();
  };
  const track = byId("track");
  if (track) {
    track.querySelector("em").style.left = track.dataset.cut * 100 + "%";
    requestAnimationFrame(
      () =>
        (track.querySelector("i").style.width =
          track.dataset.score * 100 + "%"),
    );
  }
}
if (byId("records")) {
  const records = JSON.parse(byId("records").textContent);
  function filterLines() {
    const term = byId("filter").value.toLowerCase();
    const content = records[byId("source").value];
    byId("log").textContent = !content
      ? "Record unavailable."
      : content
          .split("\n")
          .filter((line) => line.toLowerCase().includes(term))
          .join("\n") || "No matching lines.";
  }
  byId("source").onchange = byId("filter").oninput = filterLines;
  filterLines();
}
