import { randomBytes } from "node:crypto";
import os from "node:os";
import path from "node:path";
import { defineConfig } from "@playwright/test";

// End-to-end smoke tests. They start their own backend (port 8010) and Vite dev server (port 3010)
// against a throw-away data directory, so the real backend/data is never touched and no AI
// provider is called (LLM_PROVIDER is forced empty; embeddings use the offline hashing backend).
//
//   LEDGERIQ_PYTHON   Python with backend/requirements-dev.txt installed (default: "python")
//   PLAYWRIGHT_CHANNEL  installed browser channel (default: "chrome"; use "msedge", or "" for bundled Chromium)

process.env.LEDGERIQ_E2E_DIR ??= path.join(os.tmpdir(), `ledgeriq-e2e-${Date.now()}`);
const dataDir = path.join(process.env.LEDGERIQ_E2E_DIR, "data");
const python = process.env.LEDGERIQ_PYTHON ?? "python";
const channel = process.env.PLAYWRIGHT_CHANNEL ?? "chrome";

export default defineConfig({
  testDir: "e2e",
  timeout: 120_000,
  expect: { timeout: 30_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
  use: { baseURL: "http://127.0.0.1:3010", trace: "retain-on-failure", ...(channel ? { channel } : {}) },
  webServer: [
    {
      command: `"${python}" -m uvicorn app.main:app --host 127.0.0.1 --port 8010`,
      cwd: path.resolve(import.meta.dirname, "backend"),
      url: "http://127.0.0.1:8010/api/v1/health",
      reuseExistingServer: false,
      timeout: 120_000,
      env: {
        ENVIRONMENT: "test",
        DATA_DIR: dataDir,
        UPLOAD_DIR: path.join(dataDir, "uploads"),
        PROCESSED_DIR: path.join(dataDir, "processed"),
        RAG_DOCUMENTS_DIR: path.join(dataDir, "rag", "documents"),
        RAG_INDEX_DIR: path.join(dataDir, "rag", "index"),
        LOG_DIR: path.join(process.env.LEDGERIQ_E2E_DIR, "logs"),
        JWT_SECRET_KEY: randomBytes(32).toString("hex"),
        LLM_PROVIDER: "",
        LLM_API_KEY: "",
        RAG_EMBEDDING_BACKEND: "hashing",
      },
    },
    {
      command: "npx vite --port 3010 --strictPort --host 127.0.0.1",
      url: "http://127.0.0.1:3010",
      reuseExistingServer: false,
      timeout: 120_000,
      env: { LEDGERIQ_API_PROXY: "http://127.0.0.1:8010" },
    },
  ],
});
