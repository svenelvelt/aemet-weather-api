import type { Aggregation } from "./api/generated";

/** The aggregations, in the order the form offers them. */
export const AGGREGATION_ORDER: readonly Aggregation[] = ["none", "hourly", "daily", "monthly"];

// A Record, so the compiler checks that every aggregation has a label.
export const AGGREGATION_LABELS: Record<Aggregation, string> = {
  none: "Every 10 minutes",
  hourly: "Hourly averages",
  daily: "Daily averages",
  monthly: "Monthly averages",
};
