import { ApiProblemError } from "./client";

/** A sentence for people about an error from loading data. */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiProblemError) {
    return problemMessage(error);
  }
  // fetch rejects with a TypeError when the network or server can't be reached.
  if (error instanceof TypeError) {
    return "The service could not be reached. Check your connection and try again.";
  }
  if (error instanceof Error) {
    return `Something went wrong: ${error.message}`;
  }
  return `Something went wrong: ${String(error)}`;
}

function problemMessage(error: ApiProblemError): string {
  const problem = error.problem;
  switch (problem.type) {
    case "/problems/invalid-query": {
      const wrong = problem.errors.map((item) => `${item.param} ${item.message}`);
      return `${problem.title}: ${wrong.join("; ")}.`;
    }
    case "/problems/internal-error":
      return `${problem.title}. ${problem.detail} Request id: ${error.requestId ?? "unknown"}.`;
    default:
      return `${problem.title}. ${problem.detail}`;
  }
}
