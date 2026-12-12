import { describe, expect, test } from "vitest";

import { endOfSummerTime, namedByAemet } from "../test/weather";
import { withStationNames } from "./stationNames";

const STATIONS = [{ id: "89064", name: "Juan Carlos I" }];

function stationNames(weather: ReturnType<typeof endOfSummerTime>): string[] {
  return weather.results.map((result) => result.station);
}

describe("withStationNames", () => {
  test("names each result as the station list does, and keeps the API's name otherwise", () => {
    const answer = namedByAemet(endOfSummerTime());

    const named = withStationNames(answer, STATIONS);

    expect(stationNames(named)).toEqual(["Juan Carlos I", "GdC Estacion meteorologica"]);
  });

  test("keeps the data and leaves the answer itself untouched", () => {
    const answer = namedByAemet(endOfSummerTime());

    const named = withStationNames(answer, STATIONS);

    expect(named.results.map((result) => result.data)).toEqual(
      answer.results.map((result) => result.data),
    );
    expect(stationNames(answer)).toEqual([
      "JCI Estacion meteorologica",
      "GdC Estacion meteorologica",
    ]);
  });
});
