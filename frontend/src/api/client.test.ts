import { http, HttpResponse } from "msw";
import { describe, expect, test } from "vitest";

import { server } from "../test/server";
import { ApiProblemError, fetchStations, fetchWeather, type WeatherQuery } from "./client";
import type { WeatherOut } from "./generated";

const QUERY: WeatherQuery = {
  start: "2025-10-26T00:00:00",
  end: "2025-10-27T00:00:00",
  stations: ["89064", "89070"],
  aggregation: "hourly",
  fields: ["temperature", "wind_speed"],
};

const WEATHER: WeatherOut = {
  aggregation: "hourly",
  timezone: "Europe/Madrid",
  start: "2025-10-26T00:00:00+02:00",
  end: "2025-10-27T00:00:00+01:00",
  fields: ["temperature", "wind_speed"],
  results: [],
};

function problemResponse(body: object, status: number, headers: Record<string, string> = {}) {
  return HttpResponse.json(body, {
    status,
    headers: { "Content-Type": "application/problem+json", ...headers },
  });
}

describe("fetchWeather", () => {
  test("sends each station and field as its own parameter, times unchanged", async () => {
    let sent: URLSearchParams | null = null;
    server.use(
      http.get("/api/v1/weather", ({ request }) => {
        sent = new URL(request.url).searchParams;
        return HttpResponse.json(WEATHER);
      }),
    );

    await fetchWeather(QUERY, new AbortController().signal);

    expect(sent).not.toBeNull();
    const params = sent as unknown as URLSearchParams;
    expect(params.get("start")).toBe("2025-10-26T00:00:00");
    expect(params.get("end")).toBe("2025-10-27T00:00:00");
    expect(params.getAll("station")).toEqual(["89064", "89070"]);
    expect(params.get("aggregation")).toBe("hourly");
    expect(params.getAll("fields")).toEqual(["temperature", "wind_speed"]);
  });

  test("returns the weather, fresh unless the API says it is stale", async () => {
    server.use(http.get("/api/v1/weather", () => HttpResponse.json(WEATHER)));

    const answer = await fetchWeather(QUERY, new AbortController().signal);

    expect(answer).toEqual({ weather: WEATHER, stale: false });
  });

  test("reports stale data", async () => {
    server.use(
      http.get("/api/v1/weather", () =>
        HttpResponse.json(WEATHER, { headers: { "X-Data-Stale": "true" } }),
      ),
    );

    const answer = await fetchWeather(QUERY, new AbortController().signal);

    expect(answer.stale).toBe(true);
  });

  test("an error answer becomes an ApiProblemError with its wait and request id", async () => {
    const loading = {
      type: "/problems/loading",
      title: "Data is being loaded from AEMET",
      status: 503,
      detail: "Loaded 1 of 2 months; retry after 20 s.",
      months_loaded: 1,
      months_total: 2,
    };
    server.use(
      http.get("/api/v1/weather", () =>
        problemResponse(loading, 503, { "Retry-After": "20", "X-Request-ID": "abc" }),
      ),
    );

    const error = await fetchWeather(QUERY, new AbortController().signal).catch(
      (caught: unknown) => caught,
    );

    expect(error).toBeInstanceOf(ApiProblemError);
    const problem = error as ApiProblemError;
    expect(problem.problem).toEqual(loading);
    expect(problem.retryAfterSeconds).toBe(20);
    expect(problem.requestId).toBe("abc");
  });

  test("an error that is not problem details still becomes an ApiProblemError", async () => {
    server.use(
      http.get(
        "/api/v1/weather",
        () => new HttpResponse("<html>Bad Gateway</html>", { status: 502 }),
      ),
    );

    const error = await fetchWeather(QUERY, new AbortController().signal).catch(
      (caught: unknown) => caught,
    );

    const problem = (error as ApiProblemError).problem;
    expect(problem.type).toBe("about:blank");
    expect(problem.status).toBe(502);
    expect(problem.detail).toBe("The service sent an unexpected answer (HTTP 502).");
    expect((error as ApiProblemError).retryAfterSeconds).toBeNull();
  });

  test("a Retry-After that is not a number of seconds is ignored", async () => {
    server.use(
      http.get(
        "/api/v1/weather",
        () =>
          new HttpResponse(null, {
            status: 503,
            headers: { "Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT" },
          }),
      ),
    );

    const error = await fetchWeather(QUERY, new AbortController().signal).catch(
      (caught: unknown) => caught,
    );

    expect((error as ApiProblemError).retryAfterSeconds).toBeNull();
    expect((error as ApiProblemError).problem.type).toBe("about:blank");
  });
});

describe("fetchStations", () => {
  test("returns the station catalogue", async () => {
    const stations = [{ id: "89064", name: "Juan Carlos I" }];
    server.use(http.get("/api/v1/stations", () => HttpResponse.json(stations)));

    const answer = await fetchStations(new AbortController().signal);

    expect(answer).toEqual(stations);
  });

  test("an error answer becomes an ApiProblemError", async () => {
    const problem = {
      type: "/problems/store-unavailable",
      title: "The database is unavailable",
      status: 503,
      detail: "Retry after 10 s.",
    };
    server.use(http.get("/api/v1/stations", () => problemResponse(problem, 503)));

    await expect(fetchStations(new AbortController().signal)).rejects.toBeInstanceOf(
      ApiProblemError,
    );
  });
});
