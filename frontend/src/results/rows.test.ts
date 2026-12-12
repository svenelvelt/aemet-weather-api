import { describe, expect, test } from "vitest";

import { endOfSummerTime } from "../test/weather";
import { chartRows, shortLabel, tableRows } from "./rows";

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
