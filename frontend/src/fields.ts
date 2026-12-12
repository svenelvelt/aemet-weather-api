import type { Field } from "./api/generated";

/** The fields the API can return, in the order they are shown. */
export const FIELD_ORDER: readonly Field[] = ["temperature", "pressure", "wind_speed"];

// Records, so the compiler checks that every field has a label and a unit.
export const FIELD_LABELS: Record<Field, string> = {
  temperature: "Temperature",
  pressure: "Pressure",
  wind_speed: "Wind speed",
};

const FIELD_UNITS: Record<Field, string> = {
  temperature: "°C",
  pressure: "hPa",
  wind_speed: "m/s",
};

/** "Temperature (°C)" */
export function fieldHeading(field: Field): string {
  return `${FIELD_LABELS[field]} (${FIELD_UNITS[field]})`;
}
