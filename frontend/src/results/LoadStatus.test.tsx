import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";

import { endOfSummerTime } from "../test/weather";
import { LoadStatus } from "./LoadStatus";

test("shows nothing before the first request", () => {
  const { container } = render(<LoadStatus state={{ status: "idle" }} onCancel={vi.fn()} />);

  expect(container).toBeEmptyDOMElement();
});

test("says it is loading", () => {
  render(<LoadStatus state={{ status: "loading" }} onCancel={vi.fn()} />);

  expect(screen.getByRole("status")).toHaveTextContent("Loading…");
});

test("shows how many months have loaded from AEMET, and can be cancelled", async () => {
  const onCancel = vi.fn();
  const waiting = { reason: "loading", monthsLoaded: 3, monthsTotal: 12, seconds: 7 } as const;
  render(<LoadStatus state={{ status: "waiting", waiting }} onCancel={onCancel} />);

  expect(screen.getByRole("status")).toHaveTextContent(
    "Loading data from AEMET: 3 of 12 months. Next attempt in 7 s.",
  );
  expect(screen.getByRole("progressbar")).toHaveAttribute("value", "3");
  await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(onCancel).toHaveBeenCalledOnce();
});

test("says when AEMET isn't answering", () => {
  const waiting = { reason: "source-unavailable", seconds: 5 } as const;
  render(<LoadStatus state={{ status: "waiting", waiting }} onCancel={vi.fn()} />);

  expect(screen.getByRole("status")).toHaveTextContent(
    "AEMET is not responding. Next attempt in 5 s.",
  );
});

test("shows a failure as an alert", () => {
  render(<LoadStatus state={{ status: "failed", message: "It broke." }} onCancel={vi.fn()} />);

  expect(screen.getByRole("alert")).toHaveTextContent("It broke.");
});

test("warns when some data could not be refreshed", () => {
  const answer = { weather: endOfSummerTime(), stale: true };
  render(<LoadStatus state={{ status: "done", answer }} onCancel={vi.fn()} />);

  expect(screen.getByRole("status")).toHaveTextContent(
    "Some months could not be updated from AEMET; the stored data is shown.",
  );
});

test("says when there are no observations", () => {
  const weather = { ...endOfSummerTime(), results: [] };
  render(
    <LoadStatus state={{ status: "done", answer: { weather, stale: false } }} onCancel={vi.fn()} />,
  );

  expect(screen.getByRole("status")).toHaveTextContent("No data is available for this period.");
});

test("says nothing more about a fresh answer with data", () => {
  const answer = { weather: endOfSummerTime(), stale: false };
  const { container } = render(
    <LoadStatus state={{ status: "done", answer }} onCancel={vi.fn()} />,
  );

  expect(container).toBeEmptyDOMElement();
});
