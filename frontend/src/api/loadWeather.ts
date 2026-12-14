import { ApiProblemError, fetchWeather, type WeatherAnswer, type WeatherQuery } from "./client";
import { sleepFor } from "./sleep";

/** Why the answer is still on its way, and how long until the next attempt. */
export type Waiting =
  | { reason: "loading"; monthsLoaded: number; monthsTotal: number; seconds: number }
  | { reason: "source-unavailable"; seconds: number };

export interface LoadOptions {
  signal: AbortSignal;
  onWait: (waiting: Waiting) => void;
  sleep?: (seconds: number, signal: AbortSignal) => Promise<void>;
  maxAttempts?: number;
}

// The API's rate limit loads about 15 months a minute, and the page asks again
// every 20 to 40 s, so ten years of two stations (240 months) takes about
// 16 minutes and up to about 48 rounds; 60 leaves room for a few AEMET hiccups.
const MAX_ATTEMPTS = 60;
// When the API names no wait: AEMET's rate limit resets every minute.
const DEFAULT_WAIT_SECONDS = 5;

/**
 * The weather for `query`, asking again while the API is still loading months
 * from AEMET or AEMET is briefly unavailable (both 503 with `Retry-After`).
 *
 * Gives up after `maxAttempts` answers, at once on any other error, and when
 * `signal` is aborted.
 */
export async function loadWeather(
  query: WeatherQuery,
  { signal, onWait, sleep = sleepFor, maxAttempts = MAX_ATTEMPTS }: LoadOptions,
): Promise<WeatherAnswer> {
  for (let attempt = 1; attempt < maxAttempts; attempt++) {
    try {
      return await fetchWeather(query, signal);
    } catch (error) {
      const waiting = waitingFor(error);
      if (waiting === null) {
        throw error;
      }
      onWait(waiting);
      await sleep(waiting.seconds, signal);
    }
  }
  return fetchWeather(query, signal);
}

/** What to wait for before asking again, or null when asking again won't help. */
function waitingFor(error: unknown): Waiting | null {
  if (!(error instanceof ApiProblemError)) {
    return null;
  }

  const seconds = error.retryAfterSeconds ?? DEFAULT_WAIT_SECONDS;
  const problem = error.problem;
  switch (problem.type) {
    case "/problems/loading":
      return {
        reason: "loading",
        monthsLoaded: problem.months_loaded,
        monthsTotal: problem.months_total,
        seconds,
      };
    case "/problems/source-unavailable":
      return { reason: "source-unavailable", seconds };
    default:
      return null;
  }
}
