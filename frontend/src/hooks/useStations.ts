import { useEffect, useState } from "react";

import { fetchStations } from "../api/client";
import type { StationOut } from "../api/generated";
import { errorMessage } from "../api/messages";

export type StationsState =
  | { status: "loading" }
  | { status: "ready"; stations: StationOut[] }
  | { status: "failed"; message: string };

/** The stations that can be asked for, loaded once. */
export function useStations(): StationsState {
  const [state, setState] = useState<StationsState>({ status: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    fetchStations(controller.signal).then(
      (stations) => {
        setState({ status: "ready", stations });
      },
      (error: unknown) => {
        if (!controller.signal.aborted) {
          setState({ status: "failed", message: errorMessage(error) });
        }
      },
    );
    return () => {
      controller.abort();
    };
  }, []);

  return state;
}
