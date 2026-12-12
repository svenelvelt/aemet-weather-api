import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";

import { QueryForm } from "./QueryForm";

const STATIONS = [
  { id: "89064", name: "Juan Carlos I" },
  { id: "89070", name: "Gabriel de Castilla" },
];

test("by default asks for every station and field, hourly, on the day summer time ended", async () => {
  const onSubmit = vi.fn();
  render(<QueryForm stations={STATIONS} busy={false} onSubmit={onSubmit} />);

  await userEvent.click(screen.getByRole("button", { name: "Show weather" }));

  expect(onSubmit).toHaveBeenCalledWith({
    start: "2025-10-26T00:00:00",
    end: "2025-10-27T00:00:00",
    stations: ["89064", "89070"],
    aggregation: "hourly",
    fields: ["temperature", "pressure", "wind_speed"],
  });
});

test("sends the chosen times, stations, aggregation and fields", async () => {
  const user = userEvent.setup();
  const onSubmit = vi.fn();
  render(<QueryForm stations={STATIONS} busy={false} onSubmit={onSubmit} />);

  await user.clear(screen.getByLabelText(/Start/));
  await user.type(screen.getByLabelText(/Start/), "2025-03-30T00:00");
  await user.clear(screen.getByLabelText(/End/));
  await user.type(screen.getByLabelText(/End/), "2025-03-31T00:00");
  await user.click(screen.getByLabelText("Gabriel de Castilla"));
  await user.selectOptions(screen.getByLabelText("Values"), "daily");
  await user.click(screen.getByLabelText("Pressure"));
  await user.click(screen.getByRole("button", { name: "Show weather" }));

  expect(onSubmit).toHaveBeenCalledWith({
    start: "2025-03-30T00:00:00",
    end: "2025-03-31T00:00:00",
    stations: ["89064"],
    aggregation: "daily",
    fields: ["temperature", "wind_speed"],
  });
});

test("can't be sent without a station", async () => {
  const user = userEvent.setup();
  render(<QueryForm stations={STATIONS} busy={false} onSubmit={vi.fn()} />);

  await user.click(screen.getByLabelText("Juan Carlos I"));
  await user.click(screen.getByLabelText("Gabriel de Castilla"));

  expect(screen.getByRole("button", { name: "Show weather" })).toBeDisabled();
  expect(screen.getByText("Please select at least one station.")).toBeInTheDocument();
});

test("can't be sent again while a request is running", () => {
  render(<QueryForm stations={STATIONS} busy={true} onSubmit={vi.fn()} />);

  expect(screen.getByRole("button", { name: "Show weather" })).toBeDisabled();
});

test("sends stations and fields in their usual order, whatever order they were ticked in", async () => {
  const user = userEvent.setup();
  const onSubmit = vi.fn();
  render(<QueryForm stations={STATIONS} busy={false} onSubmit={onSubmit} />);

  await user.click(screen.getByLabelText("Juan Carlos I"));
  await user.click(screen.getByLabelText("Juan Carlos I"));
  await user.click(screen.getByLabelText("Temperature"));
  await user.click(screen.getByLabelText("Temperature"));
  await user.click(screen.getByRole("button", { name: "Show weather" }));

  expect(onSubmit).toHaveBeenCalledWith(
    expect.objectContaining({
      stations: ["89064", "89070"],
      fields: ["temperature", "pressure", "wind_speed"],
    }),
  );
});

test("warns about a range the API would refuse, and can't be sent", async () => {
  const user = userEvent.setup();
  render(<QueryForm stations={STATIONS} busy={false} onSubmit={vi.fn()} />);

  await user.selectOptions(screen.getByLabelText("Values"), "none");
  await user.clear(screen.getByLabelText(/End/));
  await user.type(screen.getByLabelText(/End/), "2025-12-31T00:00");

  expect(screen.getByText(/available for periods of up to 31 days/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Show weather" })).toBeDisabled();
});

test("can't be sent without a start or an end", async () => {
  const user = userEvent.setup();
  render(<QueryForm stations={STATIONS} busy={false} onSubmit={vi.fn()} />);

  await user.clear(screen.getByLabelText(/Start/));

  expect(screen.getByRole("button", { name: "Show weather" })).toBeDisabled();
});

test("marks the dates as invalid while the range would be refused", async () => {
  const user = userEvent.setup();
  render(<QueryForm stations={STATIONS} busy={false} onSubmit={vi.fn()} />);
  expect(screen.getByLabelText(/Start/)).toHaveAttribute("aria-invalid", "false");

  await user.clear(screen.getByLabelText(/End/));
  await user.type(screen.getByLabelText(/End/), "2025-10-25T00:00");

  expect(screen.getByLabelText(/Start/)).toHaveAttribute("aria-invalid", "true");
  expect(screen.getByLabelText(/End/)).toHaveAttribute("aria-invalid", "true");
  expect(screen.getByLabelText(/End/)).toHaveAccessibleDescription(
    "The end must be later than the start.",
  );
});

test("marks the stations as invalid when none is ticked", async () => {
  const user = userEvent.setup();
  render(<QueryForm stations={STATIONS} busy={false} onSubmit={vi.fn()} />);

  await user.click(screen.getByLabelText("Juan Carlos I"));
  await user.click(screen.getByLabelText("Gabriel de Castilla"));

  expect(screen.getByLabelText("Juan Carlos I")).toHaveAttribute("aria-invalid", "true");
  expect(screen.getByLabelText("Juan Carlos I")).toHaveAccessibleDescription(
    "Please select at least one station.",
  );
});
