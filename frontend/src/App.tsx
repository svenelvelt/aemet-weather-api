import { QueryForm } from "./form/QueryForm";
import { useStations } from "./hooks/useStations";
import { useWeather } from "./hooks/useWeather";
import { LoadStatus } from "./results/LoadStatus";
import { WeatherChart } from "./results/WeatherChart";
import { WeatherTable } from "./results/WeatherTable";

export function App() {
  const stations = useStations();
  const { state, load, cancel } = useWeather();

  const busy = state.status === "loading" || state.status === "waiting";
  const weather = state.status === "done" ? state.answer.weather : null;

  return (
    <main>
      <h1>AEMET Antarctic weather</h1>
      <p>Observations from the Spanish Antarctic stations, in Europe/Madrid time.</p>

      {stations.status === "loading" && <p role="status">Loading stations…</p>}
      {stations.status === "failed" && <p role="alert">{stations.message}</p>}
      {stations.status === "ready" && (
        <QueryForm stations={stations.stations} busy={busy} onSubmit={load} />
      )}

      <LoadStatus state={state} onCancel={cancel} />
      {weather !== null && (
        <>
          <h2>Charts</h2>
          <WeatherChart weather={weather} />
          <h2>Table</h2>
          <WeatherTable weather={weather} />
        </>
      )}
    </main>
  );
}
