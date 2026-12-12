import type { Aggregation, DataPointOut, Field, WeatherOut } from "../api/generated";

/** One point in time on a chart, with each station's value, keyed by station id. */
export interface ChartRow {
  datetime: string;
  values: Record<string, number | null>;
}

export interface TableRow {
  key: string;
  station: string;
  point: DataPointOut;
}

/**
 * One row per point in time with each station's value for `field`, in time order.
 *
 * Rows are keyed by the API's own label. On the day summer time ends, the two
 * 02:00 hours differ only in their offset, so they stay two rows.
 */
export function chartRows(weather: WeatherOut, field: Field): ChartRow[] {
  const rows = new Map<string, ChartRow>();
  for (const result of weather.results) {
    for (const point of result.data) {
      const row = rows.get(point.datetime) ?? { datetime: point.datetime, values: {} };
      row.values[result.station_id] = point[field] ?? null;
      rows.set(point.datetime, row);
    }
  }
  return [...rows.values()].sort(byInstant);
}

function byInstant(first: ChartRow, second: ChartRow): number {
  // Every label carries its offset, so parsing gives the exact instant.
  return Date.parse(first.datetime) - Date.parse(second.datetime);
}

/** Each station's rows in turn, in the order the API sent them. */
export function tableRows(weather: WeatherOut): TableRow[] {
  const rows: TableRow[] = [];
  for (const result of weather.results) {
    for (const point of result.data) {
      const key = `${result.station_id} ${point.datetime}`;
      rows.push({ key, station: result.station, point });
    }
  }
  return rows;
}

/**
 * A short axis label cut from the API's label, keeping the offset where hours
 * matter. Cut as text, never through `Date`, so it stays Madrid time.
 */
export function shortLabel(datetime: string, aggregation: Aggregation): string {
  const date = datetime.slice(0, "YYYY-MM-DD".length);
  const time = datetime.slice("YYYY-MM-DDT".length, "YYYY-MM-DDTHH:MM".length);
  const offset = datetime.slice("YYYY-MM-DDTHH:MM:SS".length);

  switch (aggregation) {
    case "monthly":
      return date.slice(0, "YYYY-MM".length);
    case "daily":
      return date;
    default:
      return `${date.slice("YYYY-".length)} ${time}${offset}`;
  }
}
