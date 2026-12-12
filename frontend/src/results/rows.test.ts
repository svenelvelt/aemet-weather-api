import { describe, expect, test } from "vitest";

import { endOfSummerTime } from "../test/weather";
import { chartRows, formatValue, shortLabel, sortedRows, tableRows, thinned } from "./rows";

describe("chartRows", () => {
  test("keeps both 02:00 hours of the day summer time ends, in time order", () => {
    const rows = chartRows(endOfSummerTime(), "temperature");

    expect(rows.map((row) => row.datetime)).toEqual([
      "2025-10-26T01:00:00+02:00",
      "2025-10-26T02:00:00+02:00",
      "2025-10-26T02:00:00+01:00",
      "2025-10-26T03:00:00+01:00",
    ]);
  });

  test("puts each station's value for the field in the row for its time", () => {
    const rows = chartRows(endOfSummerTime(), "temperature");

    expect(rows[2]?.values).toEqual({ "89064": -1.6, "89070": -2.5 });
    expect(rows[3]?.values).toEqual({ "89064": -1.7 });
  });

  test("a missing reading is null", () => {
    const rows = chartRows(endOfSummerTime(), "wind_speed");

    expect(rows[2]?.values["89064"]).toBeNull();
  });
});

describe("tableRows", () => {
  test("lists each station's rows in turn, as the API ordered them", () => {
    const rows = tableRows(endOfSummerTime());

    expect(rows.map((row) => `${row.station} ${row.point.datetime}`)).toEqual([
      "Juan Carlos I 2025-10-26T01:00:00+02:00",
      "Juan Carlos I 2025-10-26T02:00:00+02:00",
      "Juan Carlos I 2025-10-26T02:00:00+01:00",
      "Juan Carlos I 2025-10-26T03:00:00+01:00",
      "Gabriel de Castilla 2025-10-26T02:00:00+01:00",
      "Gabriel de Castilla 2025-10-26T01:00:00+02:00",
    ]);
    expect(new Set(rows.map((row) => row.key)).size).toBe(rows.length);
  });
});

describe("shortLabel", () => {
  const label = "2025-10-26T02:00:00+01:00";

  test.each([
    ["none", "10-26 02:00+01:00"],
    ["hourly", "10-26 02:00+01:00"],
    ["daily", "2025-10-26"],
    ["monthly", "2025-10"],
  ] as const)("for %s data is %s", (aggregation, expected) => {
    expect(shortLabel(label, aggregation)).toBe(expected);
  });
});

describe("thinned", () => {
  const numbers = Array.from({ length: 10 }, (_, index) => index);

  test("keeps every row when there are few enough", () => {
    expect(thinned(numbers, 10)).toEqual({ rows: numbers, step: 1 });
  });

  test("keeps every nth row, from the first, to stay within the limit", () => {
    expect(thinned(numbers, 4)).toEqual({ rows: [0, 3, 6, 9], step: 3 });
  });
});

describe("sortedRows", () => {
  const rows = tableRows(endOfSummerTime());
  const describeRow = (row: (typeof rows)[number]) =>
    `${row.station} ${row.point.datetime} ${String(row.point.wind_speed ?? "–")}`;

  test("by a field, smallest first, with missing values last", () => {
    const sorted = sortedRows(rows, { column: "wind_speed", direction: "ascending" });

    expect(sorted.map((row) => row.point.wind_speed ?? null)).toEqual([
      3.0,
      3.3,
      5.1,
      5.8,
      6.1,
      null,
    ]);
  });

  test("by a field, largest first, still with missing values last", () => {
    const sorted = sortedRows(rows, { column: "wind_speed", direction: "descending" });

    expect(sorted.map((row) => row.point.wind_speed ?? null)).toEqual([
      6.1,
      5.8,
      5.1,
      3.3,
      3.0,
      null,
    ]);
  });

  test("by time, in the order things happened, both 02:00 hours in turn", () => {
    const sorted = sortedRows(rows, { column: "datetime", direction: "ascending" });

    expect(sorted.map((row) => row.point.datetime)).toEqual([
      "2025-10-26T01:00:00+02:00",
      "2025-10-26T01:00:00+02:00",
      "2025-10-26T02:00:00+02:00",
      "2025-10-26T02:00:00+01:00",
      "2025-10-26T02:00:00+01:00",
      "2025-10-26T03:00:00+01:00",
    ]);
  });

  test("by station name, keeping each station's rows in their order", () => {
    const sorted = sortedRows(rows, { column: "station", direction: "ascending" });

    expect(sorted.map(describeRow)).toEqual([
      "Gabriel de Castilla 2025-10-26T02:00:00+01:00 3.3",
      "Gabriel de Castilla 2025-10-26T01:00:00+02:00 3",
      "Juan Carlos I 2025-10-26T01:00:00+02:00 5.1",
      "Juan Carlos I 2025-10-26T02:00:00+02:00 6.1",
      "Juan Carlos I 2025-10-26T02:00:00+01:00 –",
      "Juan Carlos I 2025-10-26T03:00:00+01:00 5.8",
    ]);
  });

  test("rows with equal values keep the API's order", () => {
    const weather = endOfSummerTime();
    const level = weather.results.map((result) => ({
      ...result,
      data: result.data.map((point) => ({ ...point, temperature: 0 })),
    }));
    const tied = tableRows({ ...weather, results: level });

    const sorted = sortedRows(tied, { column: "temperature", direction: "descending" });

    expect(sorted).toEqual(tied);
  });
});

describe("formatValue", () => {
  test("shows averages with two decimals, so they line up", () => {
    expect(formatValue(-2.4, "hourly")).toBe("-2.40");
    expect(formatValue(1007, "daily")).toBe("1007.00");
  });

  test("shows raw values with one decimal, as AEMET measures them", () => {
    expect(formatValue(-2, "none")).toBe("-2.0");
  });

  test("shows a missing value as a dash", () => {
    expect(formatValue(null, "hourly")).toBe("–");
    expect(formatValue(undefined, "none")).toBe("–");
  });
});
