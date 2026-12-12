import type { StationOut, WeatherOut } from "../api/generated";

/**
 * The answer with each station named as the station list names it.
 *
 * The API's `station` is the name AEMET gives the station, a label such as
 * "JCI Estacion meteorologica"; the page shows the plainer names of the list.
 * A station missing from the list keeps the API's name.
 */
export function withStationNames(weather: WeatherOut, stations: StationOut[]): WeatherOut {
  const names = new Map(stations.map((station) => [station.id, station.name]));
  const results = weather.results.map((result) => ({
    ...result,
    station: names.get(result.station_id) ?? result.station,
  }));
  return { ...weather, results };
}
