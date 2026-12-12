import { describe, expect, test } from "vitest";

import { ApiProblemError, type Problem } from "./client";
import { errorMessage } from "./messages";

function apiError(problem: Problem, requestId: string | null = null): ApiProblemError {
  return new ApiProblemError(problem, null, requestId);
}

const BASE = { title: "Title from the API", detail: "Detail from the API." };

describe("errors from the API", () => {
  test("an invalid request names each field to correct", () => {
    const error = apiError({
      ...BASE,
      type: "/problems/invalid-query",
      status: 422,
      errors: [
        { param: "end", message: "must be after start" },
        { param: "station", message: "unknown ['1']; known: 89064, 89070" },
      ],
    });

    expect(errorMessage(error)).toBe(
      "The request is not valid. Please correct the following: " +
        "End: must be after start. Stations: unknown ['1']; known: 89064, 89070.",
    );
  });

  test("an unknown parameter keeps its own name", () => {
    const error = apiError({
      ...BASE,
      type: "/problems/invalid-query",
      status: 422,
      errors: [{ param: "colour", message: "not allowed" }],
    });

    expect(errorMessage(error)).toContain("colour: not allowed.");
  });

  test("data still loading after every attempt says how far it got", () => {
    const error = apiError({
      ...BASE,
      type: "/problems/loading",
      status: 503,
      months_loaded: 5,
      months_total: 24,
    });

    expect(errorMessage(error)).toBe(
      "The data is still being loaded from AEMET (5 of 24 months). " +
        "Please try again in a few minutes; loading continues where it stopped.",
    );
  });

  test.each([
    [
      "/problems/source-unavailable",
      503,
      "AEMET is currently unavailable, and the requested period has not been stored yet. Please try again later.",
    ],
    [
      "/problems/source-invalid-answer",
      502,
      "AEMET returned data that could not be processed. Please try again later.",
    ],
    [
      "/problems/store-unavailable",
      503,
      "The service is temporarily unavailable. Please try again in a moment.",
    ],
    [
      "about:blank",
      502,
      "The service returned an unexpected response (HTTP 502). Please try again later.",
    ],
  ] as const)("%s is explained plainly", (type, status, message) => {
    expect(errorMessage(apiError({ ...BASE, type, status }))).toBe(message);
  });

  test("an internal error gives a reference to quote", () => {
    const error = apiError({ ...BASE, type: "/problems/internal-error", status: 500 }, "req-42");

    expect(errorMessage(error)).toBe(
      "An unexpected error occurred. If it persists, please report it with reference req-42.",
    );
  });

  test("an internal error without a request id asks only to report it", () => {
    const error = apiError({ ...BASE, type: "/problems/internal-error", status: 500 });

    expect(errorMessage(error)).toBe(
      "An unexpected error occurred. If it persists, please report it.",
    );
  });
});

describe("other errors", () => {
  test("a network failure says the service could not be reached", () => {
    expect(errorMessage(new TypeError("Failed to fetch"))).toBe(
      "The service could not be reached. Please check your connection and try again.",
    );
  });

  test("anything else is reported without internal details", () => {
    const message = "An unexpected error occurred. Please reload the page and try again.";

    expect(errorMessage(new Error("boom"))).toBe(message);
    expect(errorMessage("odd")).toBe(message);
  });
});
