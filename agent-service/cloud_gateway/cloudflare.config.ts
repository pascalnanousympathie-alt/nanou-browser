import { bindings, defineConfig, exports } from "cf/config";
export default defineConfig({
  worker: {
    name: "nanou-browser-zero-budget-sandbox",
    entrypoint: "./worker.mjs",
    compatibilityDate: "2026-12-13",
    workersDev: false,
    previewUrls: false,
    observability: { enabled: true, headSamplingRate: 0.1, redactQueryString: true, traces: { enabled: true, headSamplingRate: 0.1 } },
    placement: { mode: "targeted", region: "aws:us-west-2" },
    env: {
      NANOU_FREE_PLAN_VERIFIED: bindings.text("false"),
      NANOU_CF_ACCOUNT_TAG: bindings.text(""),
      NANOU_BROWSER_PROBE_ENABLED: bindings.text("false"),
      NANOU_SMOKE_ENABLED: bindings.text("false"),
      NANOU_GATEWAY_SECRET: bindings.secret(),
      NANOU_PUBLIC_DATABASE_URL: bindings.secret(),
      AI: bindings.ai(),
      BROWSER: bindings.browser(),
    },
    exports: {
      NanouProbeWorkflow: exports.workflow({ name: "nanou-browser-zero-budget-probe" }),
      NanouRuntimeSmokeWorkflow: exports.workflow({ name: "nanou-browser-zero-budget-smoke" }),
    },
  },
});
