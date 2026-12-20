import js from "@eslint/js";
import globals from "globals";

export default [
  { ignores: ["frontend/static/chart.js"] },
  js.configs.recommended,
  {
    files: ["frontend/static/**/*.js"],
    languageOptions: {
      sourceType: "script",
      globals: { ...globals.browser, Chart: "readonly" },
    },
  },
  {
    files: ["frontend/static/plots.js"],
    languageOptions: { globals: { byId: "readonly" } },
  },
  {
    files: ["**/*.mjs"],
    languageOptions: { globals: globals.node },
  },
];
