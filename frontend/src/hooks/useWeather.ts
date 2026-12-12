import { useCallback, useEffect, useRef, useState } from "react";

import type { WeatherAnswer, WeatherQuery } from "../api/client";
import { loadWeather, type Waiting } from "../api/loadWeather";
import { errorMessage } from "../api/messages";

export type WeatherState =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "waiting"; waiting: Waiting }
  | { status: "done"; answer: WeatherAnswer }
  | { status: "failed"; message: string };

/**
 * Load the weather for a query, one request at a time: a new `load` or `cancel`
 * abandons the request before it, and leaving the page abandons the last one.
 */
export function useWeather() {
  const [state, setState] = useState<WeatherState>({ status: "idle" });
  const running = useRef<AbortController | null>(null);

  const cancel = useCallback(() => {
    running.current?.abort();
    running.current = null;
    setState({ status: "idle" });
  }, []);

  const load = useCallback((query: WeatherQuery) => {
    running.current?.abort();
    const controller = new AbortController();
    running.current = controller;
    setState({ status: "loading" });

    const onWait = (waiting: Waiting) => {
      setState({ status: "waiting", waiting });
    };
    loadWeather(query, { signal: controller.signal, onWait }).then(
      (answer) => {
        setState({ status: "done", answer });
      },
      (error: unknown) => {
        if (!controller.signal.aborted) {
          setState({ status: "failed", message: errorMessage(error) });
        }
      },
    );
  }, []);

  useEffect(() => {
    return () => running.current?.abort();
  }, []);

  return { state, load, cancel };
}
