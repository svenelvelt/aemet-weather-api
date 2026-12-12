import { act, renderHook, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { expect, test } from "vitest";

import type { WeatherQuery } from "../api/client";
import { server } from "../test/server";
import { endOfSummerTime } from "../test/weather";
import { useWeather } from "./useWeather";

const QUERY: WeatherQuery = {
  start: "2025-10-26T00:00:00",
  end: "2025-10-27T00:00:00",
  stations: ["89064"],
  aggregation: "hourly",
  fields: [],
};

test("starts idle and ends with the answer", async () => {
  server.use(http.get("/api/v1/weather", () => HttpResponse.json(endOfSummerTime())));
  const { result } = renderHook(() => useWeather());
  expect(result.current.state).toEqual({ status: "idle" });

  act(() => {
    result.current.load(QUERY);
  });

  expect(result.current.state).toEqual({ status: "loading" });
  await waitFor(() => {
    expect(result.current.state.status).toBe("done");
  });
});

test("reports progress while months load from AEMET", async () => {
  // The second answer waits until the test has seen the progress.
  let allowSecondAnswer = () => {
    // Replaced below, once the promise exists.
  };
  const secondAnswerAllowed = new Promise<void>((resolve) => {
    allowSecondAnswer = resolve;
  });
  let calls = 0;
  server.use(
    http.get("/api/v1/weather", async () => {
      calls += 1;
      if (calls > 1) {
        await secondAnswerAllowed;
        return HttpResponse.json(endOfSummerTime());
      }
      const loading = {
        type: "/problems/loading",
        title: "Data is being loaded from AEMET",
        status: 503,
        detail: "Loaded 1 of 3 months.",
        months_loaded: 1,
        months_total: 3,
      };
      return HttpResponse.json(loading, {
        status: 503,
        headers: { "Content-Type": "application/problem+json", "Retry-After": "0" },
      });
    }),
  );
  const { result } = renderHook(() => useWeather());

  act(() => {
    result.current.load(QUERY);
  });
  await waitFor(() => {
    expect(result.current.state).toEqual({
      status: "waiting",
      waiting: { reason: "loading", monthsLoaded: 1, monthsTotal: 3, seconds: 0 },
    });
  });
  allowSecondAnswer();

  await waitFor(() => {
    expect(result.current.state.status).toBe("done");
  });
  expect(calls).toBe(2);
});

test("a failure ends with a message for people", async () => {
  server.use(http.get("/api/v1/weather", () => HttpResponse.error()));
  const { result } = renderHook(() => useWeather());

  act(() => {
    result.current.load(QUERY);
  });

  await waitFor(() => {
    expect(result.current.state).toEqual({
      status: "failed",
      message: "The service could not be reached. Please check your connection and try again.",
    });
  });
});

test("cancelling goes back to idle and ignores the answer", async () => {
  server.use(http.get("/api/v1/weather", () => HttpResponse.json(endOfSummerTime())));
  const { result } = renderHook(() => useWeather());

  act(() => {
    result.current.load(QUERY);
    result.current.cancel();
  });
  await new Promise((resolve) => setTimeout(resolve, 20));

  expect(result.current.state).toEqual({ status: "idle" });
});
