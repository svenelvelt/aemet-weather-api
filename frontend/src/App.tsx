import styles from "./App.module.css";
import { QueryForm } from "./form/QueryForm";
import { useShownWeather } from "./hooks/useShownWeather";
import { useStations } from "./hooks/useStations";
import { useWeather } from "./hooks/useWeather";
import { LoadStatus } from "./results/LoadStatus";
import { Results } from "./results/Results";

export function App() {
  const stations = useStations();
  const { state, load, cancel } = useWeather();
  const weather = useShownWeather(state, stations);
  const busy = state.status === "loading" || state.status === "waiting";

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

      {weather !== null && <Results weather={weather} />}
    </main>
  );
}
