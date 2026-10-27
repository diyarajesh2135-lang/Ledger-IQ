import path from "node:path";
import { defineConfig } from "vitest/config";

// Unit tests for the React client (jsdom). End-to-end tests live in e2e/ and run with Playwright.
export default defineConfig({
  resolve: { alias: { "@": path.resolve(import.meta.dirname, "client", "src") } },
  test: {
    environment: "jsdom",
    include: ["client/src/**/*.test.{ts,tsx}"],
    setupFiles: ["client/src/test-setup.ts"],
    restoreMocks: true,
  },
});
