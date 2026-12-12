import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterAll, afterEach, beforeAll } from "vitest";

import { server } from "./server";

// A request no test expected is a bug in the test or the code, so it fails loudly.
beforeAll(() => {
  server.listen({ onUnhandledFrame: "error" });
});
afterEach(() => {
  server.resetHandlers();
  cleanup();
});
afterAll(() => {
  server.close();
});

// jsdom has no ResizeObserver; Recharts' ResponsiveContainer needs one to exist.
class NoResizeObserver {
  observe(): void {
    // Sizes never change in jsdom: nothing to report.
  }
  unobserve(): void {
    // Nothing was observed.
  }
  disconnect(): void {
    // Nothing to stop.
  }
}
globalThis.ResizeObserver = NoResizeObserver;
