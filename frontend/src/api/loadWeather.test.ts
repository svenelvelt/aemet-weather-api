import { http, HttpResponse } from "msw";
import { expect, test, vi } from "vitest";

import { server } from "../test/server";
import { ApiProblemError, type WeatherQuery } from "./client";
import type { WeatherOut } from "./generated";
import { loadWeather, type Waiting } from "./loadWeather";

const QUERY: WeatherQuery = {
  start: "2025-10-01T00:00:00",
  end: "2025-12-01T00:00:00",
  stations: ["89064"],
  aggregation: "daily",
  fields: [],
};

const WEATHER: WeatherOut = {
  aggregation: "daily",
  timezone: "Europe/Madrid",
  start: "2025-10-01T00:00:00+02:00",
  end: "2025-12-01T00:00:00+01:00",
  fields: ["temperature", "pressure", "wind_speed"],
  results: [],
};

function loading(monthsLoaded: number) {
  const body = {
    type: "/problems/loading",
    title: "Data is being loaded from AEMET",
    status: 503,
    detail: `Loaded ${String(monthsLoaded)} of 2 months.`,
    months_loaded: monthsLoaded,
    months_total: 2,
  };
  return HttpResponse.json(body, {
    status: 503,
    headers: { "Content-Type": "application/problem+json", "Retry-After": "7" },
  });
}

function problem(type: string, status: number) {
  const body = { type, title: "Something", status, detail: "Something happened." };
  return HttpResponse.json(body, {
    status,
    headers: { "Content-Type": "application/problem+json" },
  });
}

/** Answers the weather requests in turn, one response per request. */
function answerInTurn(...responses: (() => Response)[]) {
  let index = 0;
  server.use(
    http.get("/api/v1/weather", () => {
      const respond = responses[Math.min(index, responses.length - 1)];
      index += 1;
      if (respond === undefined) {
        throw new Error("no responses given");
      }
      return respond();
    }),
  );
}

function options(waits: Waiting[], sleep = vi.fn(() => Promise.resolve())) {
  return {
    signal: new AbortController().signal,
    onWait: (waiting: Waiting) => waits.push(waiting),
    sleep,
  };
}

test("keeps asking while months load, reporting progress and waiting Retry-After", async () => {
  answerInTurn(
    () => loading(0),
    () => loading(1),
    () => HttpResponse.json(WEATHER),
  );
  const waits: Waiting[] = [];
  const sleep = vi.fn(() => Promise.resolve());

  const answer = await loadWeather(QUERY, options(waits, sleep));

  expect(answer.weather).toEqual(WEATHER);
  expect(waits).toEqual([
    { reason: "loading", monthsLoaded: 0, monthsTotal: 2, seconds: 7 },
    { reason: "loading", monthsLoaded: 1, monthsTotal: 2, seconds: 7 },
  ]);
  expect(sleep).toHaveBeenCalledTimes(2);
  expect(sleep).toHaveBeenCalledWith(7, expect.any(AbortSignal));
});

test("waits and asks again while AEMET is unavailable", async () => {
  answerInTurn(
    () => problem("/problems/source-unavailable", 503),
    () => HttpResponse.json(WEATHER),
  );
  const waits: Waiting[] = [];

  await loadWeather(QUERY, options(waits));

  // Without Retry-After, a default wait.
  expect(waits).toEqual([{ reason: "source-unavailable", seconds: 5 }]);
});

test.each([
  ["/problems/invalid-query", 422],
  ["/problems/store-unavailable", 503],
  ["/problems/internal-error", 500],
])("gives up at once on %s", async (type, status) => {
  answerInTurn(() => problem(type, status));
  const waits: Waiting[] = [];

  await expect(loadWeather(QUERY, options(waits))).rejects.toBeInstanceOf(ApiProblemError);
  expect(waits).toEqual([]);
});

test("gives up after the last attempt, with the last answer's problem", async () => {
  answerInTurn(() => loading(1));
  const waits: Waiting[] = [];

  const attempt = loadWeather(QUERY, { ...options(waits), maxAttempts: 3 });

  await expect(attempt).rejects.toBeInstanceOf(ApiProblemError);
  expect(waits).toHaveLength(2);
});

test("stops when cancelled while waiting", async () => {
  answerInTurn(() => loading(0));
  const controller = new AbortController();

  const attempt = loadWeather(QUERY, {
    signal: controller.signal,
    onWait: () => {
      controller.abort();
    },
  });

  await expect(attempt).rejects.toMatchObject({ name: "AbortError" });
});

test("an error that is not from the API is passed on without waiting", async () => {
  server.use(http.get("/api/v1/weather", () => HttpResponse.error()));
  const waits: Waiting[] = [];

  await expect(loadWeather(QUERY, options(waits))).rejects.toBeInstanceOf(TypeError);
  expect(waits).toEqual([]);
});
