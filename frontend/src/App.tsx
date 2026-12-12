import { lazy, Suspense, useMemo } from "react";

import type { StationOut } from "./api/generated";
import styles from "./App.module.css";
import { QueryForm } from "./form/QueryForm";
import { useStations } from "./hooks/useStations";
import { useWeather } from "./hooks/useWeather";
import { AnswerSummary } from "./results/AnswerSummary";
import { LoadStatus } from "./results/LoadStatus";
import { withStationNames } from "./results/stationNames";
import { WeatherTable } from "./results/WeatherTable";

// Loaded on first use: the chart library is most of the page's code.
const WeatherChart = lazy(async () => {
  const chartModule = await import("./results/WeatherChart");
  return { default: chartModule.WeatherChart };
});

// One empty list, not a new one per render, so the memoised answer below stays the same.
const NO_STATIONS: StationOut[] = [];

export function App() {
  const stations = useStations();
  const { state, load, cancel } = useWeather();

  const busy = state.status === "loading" || state.status === "waiting";
  const answer = state.status === "done" ? state.answer.weather : null;
  const stationList = stations.status === "ready" ? stations.stations : NO_STATIONS;
  // Memoised: the table keeps its page and sort only while the answer is the same object.
  const weather = useMemo(() => {
    if (answer === null) {
      return null;
    }
    return withStationNames(answer, stationList);
  }, [answer, stationList]);
  const hasData = weather?.results.some((result) => result.data.length > 0) ?? false;

  return (
    <main className={styles.page}>
      <header className={styles.header}>
        <h1>AEMET Antarctic weather</h1>
        <p>Weather at the Spanish Antarctic stations. All times are Madrid time.</p>
      </header>

      <section className={styles.card}>
        {stations.status === "loading" && <p role="status">Loading stations…</p>}
        {stations.status === "failed" && <p role="alert">{stations.message}</p>}
        {stations.status === "ready" && (
          <QueryForm stations={stations.stations} busy={busy} onSubmit={load} />
        )}
        <LoadStatus state={state} onCancel={cancel} />
      </section>

      {weather !== null && hasData && (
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
      )}
    </main>
  );
}
