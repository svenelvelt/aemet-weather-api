import type { DataPointOut, WeatherOut } from "../api/generated";

/** The hourly answer for 26 Oct 2025, the day summer time ended: 02:00 comes twice. */
export function endOfSummerTime(): WeatherOut {
  const juanCarlos: DataPointOut[] = [
    { datetime: "2025-10-26T01:00:00+02:00", temperature: -1.2, wind_speed: 5.1 },
    { datetime: "2025-10-26T02:00:00+02:00", temperature: -1.4, wind_speed: 6.1 },
    { datetime: "2025-10-26T02:00:00+01:00", temperature: -1.6, wind_speed: null },
    { datetime: "2025-10-26T03:00:00+01:00", temperature: -1.7, wind_speed: 5.8 },
  ];
  const gabriel: DataPointOut[] = [
    { datetime: "2025-10-26T02:00:00+01:00", temperature: -2.5, wind_speed: 3.3 },
    { datetime: "2025-10-26T01:00:00+02:00", temperature: -2.1, wind_speed: 3.0 },
  ];
  return {
    aggregation: "hourly",
    timezone: "Europe/Madrid",
    start: "2025-10-26T01:00:00+02:00",
    end: "2025-10-26T04:00:00+01:00",
    fields: ["temperature", "wind_speed"],
    results: [
      { station_id: "89064", station: "Juan Carlos I", data: juanCarlos },
      { station_id: "89070", station: "Gabriel de Castilla", data: gabriel },
    ],
  };
}

/** Raw 10-minute values for one station: `count` rows from midnight UTC on 1 Nov 2025. */
export function rawValues(count: number): WeatherOut {
  const data: DataPointOut[] = [];
  for (let index = 0; index < count; index++) {
    const minutes = index * 10;
    const hours = String(Math.floor(minutes / 60) % 24).padStart(2, "0");
    const day = String(1 + Math.floor(minutes / 1440)).padStart(2, "0");
    const minute = String(minutes % 60).padStart(2, "0");
    data.push({ datetime: `2025-11-${day}T${hours}:${minute}:00+01:00`, temperature: index });
  }
  return {
    aggregation: "none",
    timezone: "Europe/Madrid",
    start: "2025-11-01T00:00:00+01:00",
    end: "2025-11-30T00:00:00+01:00",
    fields: ["temperature"],
    results: [{ station_id: "89064", station: "Juan Carlos I", data }],
  };
}

/** The answer with each station named as AEMET names it, as the API sends it. */
export function namedByAemet(weather: WeatherOut): WeatherOut {
  const aemetNames = new Map([
    ["89064", "JCI Estacion meteorologica"],
    ["89070", "GdC Estacion meteorologica"],
  ]);
  const results = weather.results.map((result) => ({
    ...result,
    station: aemetNames.get(result.station_id) ?? result.station,
  }));
  return { ...weather, results };
}
