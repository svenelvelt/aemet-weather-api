import { renderHook } from "@testing-library/react";
import { expect, test } from "vitest";

import { endOfSummerTime, namedByAemet } from "../test/weather";
import type { StationsState } from "./useStations";
import { useShownWeather } from "./useShownWeather";
import type { WeatherState } from "./useWeather";

const STATIONS: StationsState = {
  status: "ready",
  stations: [
    { id: "89064", name: "Juan Carlos I" },
    { id: "89070", name: "Gabriel de Castilla" },
  ],
};

function done(): WeatherState {
  return { status: "done", answer: { weather: namedByAemet(endOfSummerTime()), stale: false } };
}

test("shows nothing until an answer is there", () => {
  const { result } = renderHook(() => useShownWeather({ status: "loading" }, STATIONS));

  expect(result.current).toBeNull();
});

test("shows the answer with the station list's names", () => {
  const { result } = renderHook(() => useShownWeather(done(), STATIONS));

  const names = result.current?.results.map((series) => series.station);
  expect(names).toEqual(["Juan Carlos I", "Gabriel de Castilla"]);
});

test("gives the same object while the answer and stations stay the same", () => {
  // The table keeps its page and sort only while it gets the same answer object.
  const state = done();
  const { result, rerender } = renderHook(() => useShownWeather(state, STATIONS));
  const first = result.current;

  rerender();

  expect(result.current).toBe(first);
});
