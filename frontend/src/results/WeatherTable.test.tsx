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

function bodyRow(index: number) {
  const row = bodyRows()[index];
  if (row === undefined) {
    throw new Error(`the table has no row ${String(index)}`);
  }
  return row;
}

test("shows the times exactly as the API sent them, both 02:00 hours included", () => {
  render(<WeatherTable weather={endOfSummerTime()} />);

  expect(screen.getByText("2025-10-26T02:00:00+02:00")).toBeInTheDocument();
  expect(screen.getAllByText("2025-10-26T02:00:00+01:00")).toHaveLength(2);
});

test("has a column per requested field, and shows a missing value as a dash", () => {
  render(<WeatherTable weather={endOfSummerTime()} />);

  // Accessible names leave out the sort arrow, which is only decoration.
  const names = ["Station", "Time (Madrid)", "Temperature (°C)", "Wind speed (m/s)"];
  const headers = screen.getAllByRole("columnheader");
  expect(headers).toHaveLength(names.length);
  names.forEach((name, index) => {
    expect(headers[index]).toHaveAccessibleName(name);
  });
  expect(within(bodyRow(3)).getByText("–")).toBeInTheDocument();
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

test("a column header sorts every row by that column, and sorts back the other way", async () => {
  const user = userEvent.setup();
  render(<WeatherTable weather={rawValues(250)} />);
  const header = screen.getByRole("columnheader", { name: /Temperature/ });

  await user.click(screen.getByRole("button", { name: /Temperature/ }));

  expect(header).toHaveAttribute("aria-sort", "ascending");
  expect(within(bodyRow(0)).getByText("0.0")).toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: /Temperature/ }));

  expect(header).toHaveAttribute("aria-sort", "descending");
  expect(within(bodyRow(0)).getByText("249.0")).toBeInTheDocument();
});

test("sorting goes back to the first page", async () => {
  const user = userEvent.setup();
  render(<WeatherTable weather={rawValues(250)} />);
  await user.click(screen.getByRole("button", { name: "Next" }));

  await user.click(screen.getByRole("button", { name: /Station/ }));

  expect(screen.getByText("Rows 1–100 of 250")).toBeInTheDocument();
});

test("rows start sorted by time, so the stations' readings for each hour sit together", () => {
  render(<WeatherTable weather={endOfSummerTime()} />);

  expect(screen.getByRole("columnheader", { name: /Time/ })).toHaveAttribute(
    "aria-sort",
    "ascending",
  );
  const times = bodyRows().map((row) => within(row).getAllByRole("cell")[1]?.textContent);
  expect(times).toEqual([
    "2025-10-26T01:00:00+02:00",
    "2025-10-26T01:00:00+02:00",
    "2025-10-26T02:00:00+02:00",
    "2025-10-26T02:00:00+01:00",
    "2025-10-26T02:00:00+01:00",
    "2025-10-26T03:00:00+01:00",
  ]);
});

test("a first click on Time shows the newest rows first", async () => {
  render(<WeatherTable weather={endOfSummerTime()} />);

  await userEvent.click(screen.getByRole("button", { name: /Time/ }));

  expect(screen.getByRole("columnheader", { name: /Time/ })).toHaveAttribute(
    "aria-sort",
    "descending",
  );
});
