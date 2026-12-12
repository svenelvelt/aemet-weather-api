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

/**
 * At most `limit` rows, keeping every `step`th one from the first. SVG charts
 * slow down with thousands of points; the table still shows every row.
 */
export function thinned<T>(rows: T[], limit: number): { rows: T[]; step: number } {
  const step = Math.ceil(rows.length / limit);
  if (step <= 1) {
    return { rows, step: 1 };
  }
  const kept = rows.filter((_, index) => index % step === 0);
  return { rows: kept, step };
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

export type SortColumn = "station" | "datetime" | Field;

export interface Sort {
  column: SortColumn;
  direction: "ascending" | "descending";
}

type Comparison = (first: TableRow, second: TableRow) => number;

/**
 * The rows sorted by one column. The sort is stable, so rows that tie keep the
 * API's order. Missing values go last in either direction.
 */
export function sortedRows(rows: TableRow[], sort: Sort): TableRow[] {
  const sign = sort.direction === "ascending" ? 1 : -1;
  const compare = comparisonFor(sort.column, sign);
  return rows.toSorted(compare);
}

function comparisonFor(column: SortColumn, sign: number): Comparison {
  switch (column) {
    case "station":
      return (first, second) => sign * first.station.localeCompare(second.station);
    case "datetime":
      // Every label carries its offset, so parsing gives the exact instant.
      return (first, second) =>
        sign * (Date.parse(first.point.datetime) - Date.parse(second.point.datetime));
    default:
      return (first, second) =>
        compareValues(first.point[column] ?? null, second.point[column] ?? null, sign);
  }
}

function compareValues(first: number | null, second: number | null, sign: number): number {
  if (first === second) {
    return 0;
  }
  if (first === null) {
    return 1;
  }
  if (second === null) {
    return -1;
  }
  return sign * (first - second);
}

/**
 * A value for the table: averages with two decimals (the API rounds them to
 * two), raw values with one (as AEMET measures them), so the columns line up.
 */
export function formatValue(value: number | null | undefined, aggregation: Aggregation): string {
  if (value === null || value === undefined) {
    return "–";
  }
  const decimals = aggregation === "none" ? 1 : 2;
  return value.toFixed(decimals);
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
