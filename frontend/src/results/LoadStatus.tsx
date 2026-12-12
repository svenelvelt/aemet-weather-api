import type { Waiting } from "../api/loadWeather";
import type { WeatherState } from "../hooks/useWeather";
import styles from "./LoadStatus.module.css";

interface Props {
  state: WeatherState;
  onCancel: () => void;
}

/** What is happening with the request: loading, waiting for AEMET, failed, or notes on the answer. */
export function LoadStatus({ state, onCancel }: Props) {
  switch (state.status) {
    case "idle":
      return null;
    case "loading":
      return <p role="status">Loading…</p>;
    case "waiting":
      return <WaitingStatus waiting={state.waiting} onCancel={onCancel} />;
    case "failed":
      return (
        <p role="alert" className={styles.error}>
          {state.message}
        </p>
      );
    case "done":
      return <AnswerNotes stale={state.answer.stale} empty={isEmpty(state)} />;
  }
}

function WaitingStatus({ waiting, onCancel }: { waiting: Waiting; onCancel: () => void }) {
  return (
    <div className={styles.waiting}>
      {waiting.reason === "loading" ? (
        <>
          <p role="status">
            Loading data from AEMET: {waiting.monthsLoaded} of {waiting.monthsTotal} months. Next
            attempt in {waiting.seconds} s.
          </p>
          <progress value={waiting.monthsLoaded} max={waiting.monthsTotal} />
        </>
      ) : (
        <p role="status">AEMET is not responding. Next attempt in {waiting.seconds} s.</p>
      )}
      <button type="button" onClick={onCancel}>
        Cancel
      </button>
    </div>
  );
}

function AnswerNotes({ stale, empty }: { stale: boolean; empty: boolean }) {
  if (!stale && !empty) {
    return null;
  }
  return (
    <p role="status" className={styles.notice}>
      {stale && "Some months could not be updated from AEMET; the stored data is shown. "}
      {empty && "No data is available for this period."}
    </p>
  );
}

function isEmpty(state: Extract<WeatherState, { status: "done" }>): boolean {
  return state.answer.weather.results.every((result) => result.data.length === 0);
}
