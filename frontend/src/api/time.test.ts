import { expect, test } from "vitest";

import { toApiTime } from "./time";

test("a time without seconds gets them, and no offset is added", () => {
  expect(toApiTime("2025-10-26T02:00")).toBe("2025-10-26T02:00:00");
});

test("a time with seconds is sent as typed", () => {
  expect(toApiTime("2025-10-26T02:30:15")).toBe("2025-10-26T02:30:15");
});

test("anything else is refused", () => {
  expect(() => toApiTime("")).toThrow("not a date and time");
  expect(() => toApiTime("2025-10-26")).toThrow("not a date and time");
});
