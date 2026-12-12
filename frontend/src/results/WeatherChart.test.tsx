import { render, screen } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";

import { endOfSummerTime } from "../test/weather";
import { WeatherChart } from "./WeatherChart";

// jsdom does no layout, so every element measures 0 × 0 and Recharts would draw
// nothing. Give the charts' containers a size, as a browser would.
beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(800);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(260);
});

test("draws one chart per requested field", () => {
  render(<WeatherChart weather={endOfSummerTime()} />);

  const headings = screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
  expect(headings).toEqual(["Temperature (°C)", "Wind speed (m/s)"]);
});

test("labels the x axis with both 02:00 hours of the day summer time ends", () => {
  const { container } = render(<WeatherChart weather={endOfSummerTime()} />);

  const ticks = [...container.querySelectorAll(".recharts-cartesian-axis-tick-value")].map(
    (tick) => tick.textContent,
  );
  expect(ticks).toContain("10-26 02:00+02:00");
  expect(ticks).toContain("10-26 02:00+01:00");
});

test("draws a line per station", () => {
  const { container } = render(<WeatherChart weather={endOfSummerTime()} />);

  const firstChart = container.querySelector("figure");
  expect(firstChart?.querySelectorAll(".recharts-line")).toHaveLength(2);
});
