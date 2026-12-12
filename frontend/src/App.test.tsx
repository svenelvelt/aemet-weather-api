import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { expect, test } from "vitest";

import { App } from "./App";
import { server } from "./test/server";
import { endOfSummerTime, namedByAemet } from "./test/weather";

const STATIONS = [
  { id: "89064", name: "Juan Carlos I" },
  { id: "89070", name: "Gabriel de Castilla" },
];

test("the page is titled with what it shows", () => {
  server.use(http.get("/api/v1/stations", () => HttpResponse.json(STATIONS)));

  render(<App />);

  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("AEMET Antarctic weather");
});

test("asking for the weather shows a chart and a table of the answer", async () => {
  server.use(
    http.get("/api/v1/stations", () => HttpResponse.json(STATIONS)),
    http.get("/api/v1/weather", () =>
      HttpResponse.json(endOfSummerTime(), { headers: { "X-Data-Stale": "true" } }),
    ),
  );
  render(<App />);

  await userEvent.click(await screen.findByRole("button", { name: "Show weather" }));

  const table = await screen.findByRole("table");
  expect(within(table).getAllByText("2025-10-26T02:00:00+01:00")).toHaveLength(2);
  expect(await screen.findByRole("heading", { name: "Temperature (°C)" })).toBeInTheDocument();
  expect(screen.getByText(/the stored data is shown/)).toBeInTheDocument();
});

test("says when the stations can't be loaded", async () => {
  server.use(http.get("/api/v1/stations", () => HttpResponse.error()));

  render(<App />);

  expect(await screen.findByRole("alert")).toHaveTextContent("The service could not be reached");
});

test("shows no charts or table for an answer without observations", async () => {
  const empty = { ...endOfSummerTime(), results: [] };
  server.use(
    http.get("/api/v1/stations", () => HttpResponse.json(STATIONS)),
    http.get("/api/v1/weather", () => HttpResponse.json(empty)),
  );
  render(<App />);

  await userEvent.click(await screen.findByRole("button", { name: "Show weather" }));

  expect(await screen.findByText("No data is available for this period.")).toBeInTheDocument();
  expect(screen.queryByRole("table")).not.toBeInTheDocument();
});

test("names the stations as the station list does, not with AEMET's labels", async () => {
  const answer = namedByAemet(endOfSummerTime());
  server.use(
    http.get("/api/v1/stations", () => HttpResponse.json(STATIONS)),
    http.get("/api/v1/weather", () => HttpResponse.json(answer)),
  );
  render(<App />);

  await userEvent.click(await screen.findByRole("button", { name: "Show weather" }));

  const table = await screen.findByRole("table");
  expect(within(table).getAllByText("Juan Carlos I")).not.toHaveLength(0);
  expect(within(table).getAllByText("Gabriel de Castilla")).not.toHaveLength(0);
  expect(screen.queryByText(/Estacion meteorologica/)).not.toBeInTheDocument();
});
