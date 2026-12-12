import { expect, test } from "vitest";

import { fieldHeading, valueWithUnit } from "./fields";

test("a field's heading carries its unit", () => {
  expect(fieldHeading("wind_speed")).toBe("Wind speed (m/s)");
});

test("a value is shown with its field's unit", () => {
  const format = valueWithUnit("temperature");

  expect(format(-1.4)).toBe("-1.4 °C");
});
