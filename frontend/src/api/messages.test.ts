import { expect, test } from "vitest";

import { ApiProblemError } from "./client";
import { errorMessage } from "./messages";

test("an invalid query names each wrong parameter", () => {
  const error = new ApiProblemError(
    {
      type: "/problems/invalid-query",
      title: "Invalid request",
      status: 422,
      detail: "Check these query parameters: start, end.",
      errors: [
        { param: "start", message: "must be before end" },
        { param: "end", message: "is too far from start" },
      ],
    },
    null,
    null,
  );

  expect(errorMessage(error)).toBe(
    "Invalid request: start must be before end; end is too far from start.",
  );
});

test("an internal error gives the request id to quote", () => {
  const error = new ApiProblemError(
    {
      type: "/problems/internal-error",
      title: "Internal server error",
      status: 500,
      detail: "Something went wrong on our side.",
    },
    null,
    "req-42",
  );

  expect(errorMessage(error)).toBe(
    "Internal server error. Something went wrong on our side. Request id: req-42.",
  );
});

test("an internal error without a request id says so", () => {
  const error = new ApiProblemError(
    {
      type: "/problems/internal-error",
      title: "Internal server error",
      status: 500,
      detail: "Something went wrong on our side.",
    },
    null,
    null,
  );

  expect(errorMessage(error)).toContain("Request id: unknown.");
});

test("other problems show their title and detail", () => {
  const error = new ApiProblemError(
    {
      type: "/problems/source-unavailable",
      title: "AEMET is unavailable",
      status: 503,
      detail: "AEMET did not answer; retry after 30 s.",
    },
    30,
    null,
  );

  expect(errorMessage(error)).toBe("AEMET is unavailable. AEMET did not answer; retry after 30 s.");
});

test("a network failure says the service could not be reached", () => {
  expect(errorMessage(new TypeError("Failed to fetch"))).toBe(
    "The service could not be reached. Check your connection and try again.",
  );
});

test("anything else is reported plainly", () => {
  expect(errorMessage(new Error("boom"))).toBe("Something went wrong: boom");
  expect(errorMessage("odd")).toBe("Something went wrong: odd");
});
