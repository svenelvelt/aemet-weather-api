import { lazy, Suspense } from "react";

import type { WeatherOut } from "../api/generated";
import styles from "../App.module.css";
import { AnswerSummary } from "./AnswerSummary";
import { WeatherTable } from "./WeatherTable";

// Loaded on first use: the chart library is most of the page's code.
const WeatherChart = lazy(async () => {
  const chartModule = await import("./WeatherChart");
  return { default: chartModule.WeatherChart };
});

/** The answer as charts and a table; nothing when no station has data. */
export function Results({ weather }: { weather: WeatherOut }) {
  const hasData = weather.results.some((result) => result.data.length > 0);
  if (!hasData) {
    return null;
  }

  return (
    <>
      <section className={styles.card}>
        <h2>Charts</h2>
        <AnswerSummary weather={weather} />
        <Suspense fallback={<p role="status">Loading charts…</p>}>
          <WeatherChart weather={weather} />
        </Suspense>
      </section>
      <section className={styles.card}>
        <h2>Table</h2>
        <WeatherTable weather={weather} />
      </section>
    </>
  );
}
