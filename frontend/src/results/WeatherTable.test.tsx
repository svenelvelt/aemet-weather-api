import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";

import { endOfSummerTime, rawValues } from "../test/weather";
import { WeatherTable } from "./WeatherTable";

function bodyRows() {
  const table = screen.getByRole("table");
  const groups = within(table).getAllByRole("rowgroup");
  const body = groups[1];
  if (body === undefined) {
    throw new Error("the table has no body");
  }
  return within(body).getAllByRole("row");
}

test("shows the times exactly as the API sent them, both 02:00 hours included", () => {
  render(<WeatherTable weather={endOfSummerTime()} />);

  expect(screen.getByText("2025-10-26T02:00:00+02:00")).toBeInTheDocument();
  expect(screen.getAllByText("2025-10-26T02:00:00+01:00")).toHaveLength(2);
});

test("has a column per requested field, and shows a missing value as a dash", () => {
  render(<WeatherTable weather={endOfSummerTime()} />);

  const headers = screen.getAllByRole("columnheader").map((cell) => cell.textContent);
  expect(headers).toEqual(["Station", "Time (Madrid)", "Temperature (°C)", "Wind speed (m/s)"]);
  const thirdRow = bodyRows()[2];
  if (thirdRow === undefined) {
    throw new Error("the table has fewer than three rows");
  }
  expect(within(thirdRow).getByText("–")).toBeInTheDocument();
});

test("shows 100 rows a page", async () => {
  const user = userEvent.setup();
  render(<WeatherTable weather={rawValues(250)} />);

  expect(bodyRows()).toHaveLength(100);
  expect(screen.getByText("Rows 1–100 of 250")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();

  await user.click(screen.getByRole("button", { name: "Next" }));
  await user.click(screen.getByRole("button", { name: "Next" }));

  expect(bodyRows()).toHaveLength(50);
  expect(screen.getByText("Rows 201–250 of 250")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();

  await user.click(screen.getByRole("button", { name: "Previous" }));
  expect(screen.getByText("Rows 101–200 of 250")).toBeInTheDocument();
});

test("goes back to the first page for a new answer", async () => {
  const user = userEvent.setup();
  const { rerender } = render(<WeatherTable weather={rawValues(250)} />);
  await user.click(screen.getByRole("button", { name: "Next" }));

  rerender(<WeatherTable weather={rawValues(150)} />);

  expect(screen.getByText("Rows 1–100 of 150")).toBeInTheDocument();
});
