import { defineConfig } from "@playwright/test";
import { readFileSync } from "node:fs";

const baseURL =
  process.env.PORTAL_URL ||
  JSON.parse(readFileSync("service-data/desktop/state.json", "utf8")).url;
if (!/^http:\/\/127\.0\.0\.1:\d+\/?$/.test(baseURL))
  throw Error("Use a local practice portal");

export default defineConfig({
  testDir: "./frontend/e2e",
  timeout: 180000,
  expect: { timeout: 10000 },
  use: {
    baseURL,
    browserName: "chromium",
    viewport: { width: 1440, height: 960 },
    trace: "retain-on-failure",
  },
});
