import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  server: {
    // Same origin as in production, where nginx proxies /api: no CORS needed.
    proxy: { "/api": "http://127.0.0.1:8000" },
    // Coverage reports are written here by the tests; they are not part of the page.
    watch: { ignored: ["**/coverage/**"] },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["src/test/setup.ts"],
    // Spies and stubs never leak from one test into the next.
    restoreMocks: true,
    coverage: {
      include: ["src/**/*.{ts,tsx}"],
      exclude: ["src/main.tsx", "src/api/generated/**", "src/test/**"],
      // The same gate as the backend's.
      thresholds: { lines: 90, functions: 90, branches: 90, statements: 90 },
    },
  },
});
