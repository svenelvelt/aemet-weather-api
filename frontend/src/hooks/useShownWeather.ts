import { useMemo } from "react";

import type { StationOut, WeatherOut } from "../api/generated";
import { withStationNames } from "../results/stationNames";
import type { StationsState } from "./useStations";
import type { WeatherState } from "./useWeather";

// One empty list, not a new one per render, so the memoised answer stays the same.
const NO_STATIONS: StationOut[] = [];

/**
 * The answer to show, with the station list's names, or null while there is none.
 *
 * Memoised: the table keeps its page and sort only while it gets the same
 * answer object.
 */
export function useShownWeather(state: WeatherState, stations: StationsState): WeatherOut | null {
  const answer = state.status === "done" ? state.answer.weather : null;
  const stationList = stations.status === "ready" ? stations.stations : NO_STATIONS;

  return useMemo(() => {
    if (answer === null) {
      return null;
    }
    return withStationNames(answer, stationList);
  }, [answer, stationList]);
}
