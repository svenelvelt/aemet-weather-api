import type { Aggregation } from "../api/generated";

// The API's default limits (MAX_RANGE_DAYS_RAW and MAX_RANGE_DAYS_AGGREGATED).
// Only hints: the API checks the real limits and has the final say.
export const MAX_DAYS_RAW = 31;
const MAX_DAYS_AVERAGED = 3653;
/** The limit for averages in whole years, for people ("10 years"). */
export const MAX_YEARS_AVERAGED = Math.round(MAX_DAYS_AVERAGED / 365.25);
const MILLISECONDS_PER_DAY = 24 * 60 * 60 * 1000;

/** Why the API would refuse this range, or null when it looks fine (or isn't filled in yet). */
export function problemWithRange(
  start: string,
  end: string,
  aggregation: Aggregation,
): string | null {
  if (start === "" || end === "") {
    return null;
  }

  const days = elapsedDays(start, end);
  if (days <= 0) {
    return "The end must be later than the start.";
  }
  if (aggregation === "none" && days > MAX_DAYS_RAW) {
    return `10-minute values are available for periods of up to ${String(MAX_DAYS_RAW)} days. Please shorten the period or select averages.`;
  }
  if (days > MAX_DAYS_AVERAGED) {
    return `Averages are available for periods of up to ${String(MAX_DAYS_AVERAGED)} days (about ${String(MAX_YEARS_AVERAGED)} years). Please shorten the period.`;
  }
  return null;
}

/**
 * Days between two `datetime-local` values. Both are read as if they were UTC,
 * which is exact except across a summer-time change, where it is an hour off.
 */
function elapsedDays(start: string, end: string): number {
  const milliseconds = Date.parse(`${end}Z`) - Date.parse(`${start}Z`);
  return milliseconds / MILLISECONDS_PER_DAY;
}
