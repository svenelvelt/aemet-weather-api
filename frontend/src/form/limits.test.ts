import { expect, test } from "vitest";

import { problemWithRange } from "./limits";

test("a valid range has no warning", () => {
  expect(problemWithRange("2025-10-26T00:00", "2025-10-27T00:00", "hourly")).toBeNull();
});

test("an end that is not after the start is flagged", () => {
  expect(problemWithRange("2025-10-27T00:00", "2025-10-27T00:00", "hourly")).toBe(
    "The end must be later than the start.",
  );
});

test("raw values cover at most 31 days", () => {
  expect(problemWithRange("2025-10-01T00:00", "2025-11-01T00:00", "none")).toBeNull();
  expect(problemWithRange("2025-10-01T00:00", "2025-11-01T00:01", "none")).toBe(
    "10-minute values are available for periods of up to 31 days. Please shorten the period or select averages.",
  );
});

test("days are counted on the wall clock, like the API, whatever the clock changes", () => {
  // Madrid's October lasts 31 days and an hour, its March 31 days less an hour.
  expect(problemWithRange("2025-10-01T00:00", "2025-11-01T00:00", "none")).toBeNull();
  expect(problemWithRange("2025-03-02T00:00", "2025-04-02T00:01", "none")).not.toBeNull();
});

test("means cover at most 3653 days", () => {
  expect(problemWithRange("2015-01-01T00:00", "2025-01-01T00:00", "daily")).toBeNull();
  expect(problemWithRange("2015-01-01T00:00", "2025-01-02T00:00", "daily")).toBe(
    "Averages are available for periods of up to 3653 days (about 10 years). Please shorten the period.",
  );
});

test("an unfinished date gives no warning yet", () => {
  expect(problemWithRange("", "2025-10-27T00:00", "hourly")).toBeNull();
});
