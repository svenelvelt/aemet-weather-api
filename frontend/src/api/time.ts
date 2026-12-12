// The API's format, without an offset: the API then reads it as Europe/Madrid time.
const WALL_TIME = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?$/;
const WITHOUT_SECONDS = "YYYY-MM-DDTHH:MM".length;

/**
 * A `datetime-local` input's value as the API's start or end, in Madrid time.
 *
 * Passed on as typed, only adding the seconds the API requires. It never goes
 * through `Date`, which would shift it into the browser's own time zone.
 */
export function toApiTime(inputValue: string): string {
  if (!WALL_TIME.test(inputValue)) {
    throw new Error(`not a date and time: "${inputValue}"`);
  }

  if (inputValue.length === WITHOUT_SECONDS) {
    return `${inputValue}:00`;
  }
  return inputValue;
}
