import { renderHook, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { expect, test } from "vitest";

import { server } from "../test/server";
import { useStations } from "./useStations";

test("loads the station catalogue", async () => {
  const stations = [{ id: "89064", name: "Juan Carlos I" }];
  server.use(http.get("/api/v1/stations", () => HttpResponse.json(stations)));

  const { result } = renderHook(() => useStations());

  expect(result.current).toEqual({ status: "loading" });
  await waitFor(() => {
    expect(result.current).toEqual({ status: "ready", stations });
  });
});

test("says when the catalogue can't be loaded", async () => {
  server.use(http.get("/api/v1/stations", () => HttpResponse.error()));

  const { result } = renderHook(() => useStations());

  await waitFor(() => {
    expect(result.current.status).toBe("failed");
  });
});
