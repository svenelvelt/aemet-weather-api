import type {
  Aggregation,
  Field,
  InvalidQueryOut,
  LoadingOut,
  ProblemOut,
  StationOut,
  WeatherOut,
} from "./generated";

/** Every error answer the API sends, told apart by `type`. */
export type Problem = InvalidQueryOut | LoadingOut | ProblemOut;

export interface WeatherQuery {
  /** Madrid wall time, `YYYY-MM-DDTHH:MM:SS` (see `toApiTime`). */
  start: string;
  end: string;
  stations: string[];
  aggregation: Aggregation;
  /** Empty means all fields. */
  fields: Field[];
}

export interface WeatherAnswer {
  weather: WeatherOut;
  /** Some stored months could not be refreshed from AEMET (`X-Data-Stale`). */
  stale: boolean;
}

/** An error answer from the API, with its problem details. */
export class ApiProblemError extends Error {
  readonly problem: Problem;
  /** From the `Retry-After` header, when the API says how long to wait. */
  readonly retryAfterSeconds: number | null;
  readonly requestId: string | null;

  constructor(problem: Problem, retryAfterSeconds: number | null, requestId: string | null) {
    super(problem.title);
    this.name = "ApiProblemError";
    this.problem = problem;
    this.retryAfterSeconds = retryAfterSeconds;
    this.requestId = requestId;
  }
}

export async function fetchWeather(
  query: WeatherQuery,
  signal: AbortSignal,
): Promise<WeatherAnswer> {
  const url = apiUrl("/api/v1/weather", weatherParams(query));
  const response = await fetch(url, { signal });

  if (!response.ok) {
    throw await problemFrom(response);
  }

  const weather = (await response.json()) as WeatherOut;
  const stale = response.headers.get("X-Data-Stale") === "true";
  return { weather, stale };
}

export async function fetchStations(signal: AbortSignal): Promise<StationOut[]> {
  const url = apiUrl("/api/v1/stations", new URLSearchParams());
  const response = await fetch(url, { signal });

  if (!response.ok) {
    throw await problemFrom(response);
  }
  return (await response.json()) as StationOut[];
}

/** Same origin as the page: nginx (or Vite when developing) passes /api on to the API. */
function apiUrl(path: string, params: URLSearchParams): URL {
  const url = new URL(path, window.location.origin);
  url.search = params.toString();
  return url;
}

function weatherParams(query: WeatherQuery): URLSearchParams {
  const params = new URLSearchParams();
  params.set("start", query.start);
  params.set("end", query.end);
  params.set("aggregation", query.aggregation);
  for (const station of query.stations) {
    params.append("station", station);
  }
  for (const field of query.fields) {
    params.append("fields", field);
  }
  return params;
}

async function problemFrom(response: Response): Promise<ApiProblemError> {
  const retryAfter = retryAfterSeconds(response.headers.get("Retry-After"));
  const requestId = response.headers.get("X-Request-ID");
  const problem = isProblemDetails(response)
    ? ((await response.json()) as Problem)
    : unexpectedAnswer(response.status);
  return new ApiProblemError(problem, retryAfter, requestId);
}

function isProblemDetails(response: Response): boolean {
  const contentType = response.headers.get("Content-Type") ?? "";
  return contentType.startsWith("application/problem+json");
}

/** An error that didn't come from the API itself, such as a proxy's HTML error page. */
function unexpectedAnswer(status: number): ProblemOut {
  return {
    type: "about:blank",
    title: "Unexpected answer",
    status,
    detail: `The service sent an unexpected answer (HTTP ${String(status)}).`,
  };
}

function retryAfterSeconds(header: string | null): number | null {
  if (header === null) {
    return null;
  }
  const seconds = Number(header);
  return Number.isFinite(seconds) ? seconds : null;
}
