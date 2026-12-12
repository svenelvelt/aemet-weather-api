import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { sleepFor } from "./sleep";

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
});

test("resolves after the given seconds, not before", async () => {
  let done = false;
  void sleepFor(7, new AbortController().signal).then(() => {
    done = true;
  });

  await vi.advanceTimersByTimeAsync(6_999);
  const before = done;
  await vi.advanceTimersByTimeAsync(1);

  expect([before, done]).toEqual([false, true]);
});

test("stops at once when cancelled", async () => {
  const controller = new AbortController();
  const sleeping = sleepFor(60, controller.signal);

  controller.abort();

  await expect(sleeping).rejects.toMatchObject({ name: "AbortError" });
});

test("does not start when already cancelled", async () => {
  const controller = new AbortController();
  controller.abort();

  await expect(sleepFor(60, controller.signal)).rejects.toMatchObject({ name: "AbortError" });
});
