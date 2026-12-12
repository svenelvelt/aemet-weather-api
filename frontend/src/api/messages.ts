import { ApiProblemError } from "./client";
import type { InvalidQueryOut, LoadingOut } from "./generated";

// The API's parameter names, as the form labels them.
const PARAM_LABELS: Record<string, string> = {
  start: "Start",
  end: "End",
  station: "Stations",
  aggregation: "Values",
  fields: "Fields",
};

/** A message for people about an error from loading data: what happened and what to do. */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiProblemError) {
    return problemMessage(error);
  }
  // fetch rejects with a TypeError when the network or the server can't be reached.
  if (error instanceof TypeError) {
    return "The service could not be reached. Please check your connection and try again.";
  }
  // A bug in the page: the details belong in the console, not in front of the user.
  return "An unexpected error occurred. Please reload the page and try again.";
}

function problemMessage(error: ApiProblemError): string {
  const problem = error.problem;
  switch (problem.type) {
    case "/problems/invalid-query":
      return invalidQueryMessage(problem);
    case "/problems/loading":
      return stillLoadingMessage(problem);
    case "/problems/source-unavailable":
      return "AEMET is currently unavailable, and the requested period has not been stored yet. Please try again later.";
    case "/problems/source-invalid-answer":
      return "AEMET returned data that could not be processed. Please try again later.";
    case "/problems/store-unavailable":
      return "The service is temporarily unavailable. Please try again in a moment.";
    case "/problems/internal-error":
      return internalErrorMessage(error.requestId);
    case "about:blank":
      return `The service returned an unexpected response (HTTP ${String(problem.status)}). Please try again later.`;
  }
}

function invalidQueryMessage(problem: InvalidQueryOut): string {
  const corrections = problem.errors.map((item) => {
    const name = PARAM_LABELS[item.param] ?? item.param;
    return `${name}: ${item.message}.`;
  });
  return `The request is not valid. Please correct the following: ${corrections.join(" ")}`;
}

function stillLoadingMessage(problem: LoadingOut): string {
  const progress = `${String(problem.months_loaded)} of ${String(problem.months_total)} months`;
  return `The data is still being loaded from AEMET (${progress}). Please try again in a few minutes; loading continues where it stopped.`;
}

function internalErrorMessage(requestId: string | null): string {
  if (requestId === null) {
    return "An unexpected error occurred. If it persists, please report it.";
  }
  return `An unexpected error occurred. If it persists, please report it with reference ${requestId}.`;
}
