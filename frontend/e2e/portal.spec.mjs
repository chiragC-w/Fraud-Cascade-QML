import { test, expect } from "@playwright/test";
import { readFile } from "node:fs/promises";

test("score, upload, review and export synthetic transactions", async ({
  page,
}, info) => {
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const refresh = info.config.updateSnapshots === "all";
  async function capture(name) {
    if (refresh)
      await page.screenshot({
        path: `docs/assets/${name}.png`,
        animations: "disabled",
      });
  }
  async function download(selector) {
    const pending = page.waitForEvent("download");
    await page.locator(selector).click();
    return await pending;
  }

  await page.setViewportSize({ width: 1440, height: 1150 });
  await page.goto("/");
  await expect(page.locator("body")).toContainText("Practice workspace");
  await expect(page.locator("body")).toContainText("Demo / Synthetic Data");
  await expect(page.locator("body")).not.toContainText("Real ULB Data");
  await capture("overview");

  await page.setViewportSize({ width: 1440, height: 960 });
  await page.locator('nav a[href="/score/"]').click();
  await page.locator('[data-demo="1"]').click();
  await expect(page.locator('[name="V1"]')).toHaveValue("0.1");
  await page.locator('form[action="#decision"] button.primary').click();
  await expect(page.locator("#track")).toHaveAttribute("data-score", /\d/);
  const why = page.getByRole("heading", { name: /Why this score/ });
  await expect(why).toBeVisible();
  if (refresh) {
    await page.evaluate(() => globalThis.scrollTo(0, 0));
    await capture("score");
    await why.evaluate((el) => el.scrollIntoView({ block: "center" }));
    await capture("why");
  }

  await page.locator('nav a[href="/upload/"]').click();
  const sample = await download('a[href="/batch/sample.csv"]');
  await page.getByLabel("Transaction CSV").setInputFiles({
    name: sample.suggestedFilename(),
    mimeType: "text/csv",
    buffer: await readFile(await sample.path()),
  });
  await page.getByRole("button", { name: "Preview CSV" }).click();
  await expect(page.getByText("40 valid rows")).toBeVisible();
  await page.getByRole("button", { name: "Score batch" }).click();
  await expect(page.locator("#state")).toHaveText("complete", {
    timeout: 120000,
  });
  const job = await page.locator("#live").getAttribute("data-job");
  await page.locator(`a[href="/queue/?job=${job}"]`).click();
  const first = page.locator("tbody tr td a").first();
  const id = (await first.innerText()).slice(1);
  if (refresh) {
    await page.evaluate(() => globalThis.scrollTo(0, 590));
    await capture("review");
  }
  await first.click();
  const note = "Synthetic review " + Date.now();
  await page.getByLabel("Staff identifier").fill("e2e");
  await page.getByLabel(/Review note/).fill(note);
  await page.getByLabel("Case action").selectOption("escalated");
  await page.getByRole("button", { name: "Apply review" }).click();
  await expect(page.getByText(note, { exact: true })).toBeVisible();
  await page.getByRole("link", { name: /Return to queue/ }).click();
  const csv = await download('a[href^="/queue/export/"]');
  expect(csv.suggestedFilename()).toBe("cases.csv");
  const [header, ...rows] = (await readFile(await csv.path(), "utf8"))
    .trim()
    .split(/\r?\n/);
  expect(header).toContain("workspace,model_version,id,source,job");
  expect(rows).toHaveLength(40);
  expect(rows.every((row) => row.includes(`,${job},`))).toBe(true);
  expect(
    rows.some((row) => row.split(",")[2] === id && row.includes(",escalated,")),
  ).toBe(true);

  if (refresh) {
    await page.goto("/benchmarks/");
    await page.locator("canvas").evaluateAll((canvases) => {
      for (const canvas of canvases) {
        const chart = globalThis.Chart.getChart(canvas);
        chart.stop();
        chart.update("none");
      }
    });
    await capture("comparison");
    await page.goto("/diagnostics/");
    await capture("diagnostics");
  }
  expect(errors).toEqual([]);
});
