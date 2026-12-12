import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";

import { endOfSummerTime } from "../test/weather";
import { AnswerSummary } from "./AnswerSummary";

test("says which stations, aggregation and range the answer covers", () => {
  render(<AnswerSummary weather={endOfSummerTime()} />);

  expect(screen.getByText(/Juan Carlos I, Gabriel de Castilla/)).toHaveTextContent(
    "Juan Carlos I, Gabriel de Castilla · Hourly averages · " +
      "2025-10-26T01:00:00+02:00 to 2025-10-26T04:00:00+01:00",
  );
});

test("names raw values as such", () => {
  const weather = { ...endOfSummerTime(), aggregation: "none" as const };

  render(<AnswerSummary weather={weather} />);

  expect(screen.getByText(/Every 10 minutes/)).toBeInTheDocument();
});
