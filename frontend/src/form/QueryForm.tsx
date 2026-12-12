import { useId, useState, type SyntheticEvent } from "react";

import type { WeatherQuery } from "../api/client";
import type { Aggregation, Field, StationOut } from "../api/generated";
import { toApiTime } from "../api/time";
import { FIELD_LABELS, FIELD_ORDER } from "../fields";
import { rangeWarning } from "./limits";
import styles from "./QueryForm.module.css";

const AGGREGATIONS: readonly { id: Aggregation; label: string }[] = [
  { id: "none", label: "Every 10 minutes" },
  { id: "hourly", label: "Hourly averages" },
  { id: "daily", label: "Daily averages" },
  { id: "monthly", label: "Monthly averages" },
];

// The day summer time ended in 2025: hourly, it shows 02:00 twice.
const DEFAULT_START = "2025-10-26T00:00";
const DEFAULT_END = "2025-10-27T00:00";

interface Props {
  stations: StationOut[];
  busy: boolean;
  onSubmit: (query: WeatherQuery) => void;
}

/** What to ask for: stations, a time range in Madrid time, aggregation and fields. */
export function QueryForm({ stations, busy, onSubmit }: Props) {
  const [stationIds, setStationIds] = useState(() => stations.map((station) => station.id));
  const [start, setStart] = useState(DEFAULT_START);
  const [end, setEnd] = useState(DEFAULT_END);
  const [aggregation, setAggregation] = useState<Aggregation>("hourly");
  const [fields, setFields] = useState<Field[]>(() => [...FIELD_ORDER]);

  const messageId = useId();

  const noStation = stationIds.length === 0;
  const stationProblem = noStation ? "Please select at least one station." : null;
  const rangeProblem = rangeWarning(start, end, aggregation);
  const problems = [stationProblem, rangeProblem].filter((problem) => problem !== null);
  const incomplete = noStation || start === "" || end === "";
  const canSend = !busy && !incomplete && rangeProblem === null;
  // Invalid fields point screen readers to the message next to the button.
  const stationsInvalid = { "aria-invalid": noStation, "aria-describedby": describedBy(noStation) };
  const rangeInvalid = rangeProblem !== null;
  const datesInvalid = {
    "aria-invalid": rangeInvalid,
    "aria-describedby": describedBy(rangeInvalid),
  };

  function describedBy(invalid: boolean): string | undefined {
    return invalid ? messageId : undefined;
  }

  function submit(event: SyntheticEvent) {
    event.preventDefault();
    // Kept in the catalogue's order, whatever order they were ticked in.
    const chosenStations = stations.map((s) => s.id).filter((id) => stationIds.includes(id));
    const chosenFields = FIELD_ORDER.filter((id) => fields.includes(id));
    onSubmit({
      start: toApiTime(start),
      end: toApiTime(end),
      stations: chosenStations,
      aggregation,
      fields: chosenFields,
    });
  }

  return (
    <form className={styles.form} onSubmit={submit}>
      <fieldset className={noStation ? styles.invalid : undefined}>
        <legend>Stations</legend>
        {stations.map((station) => (
          <label key={station.id} className={styles.check}>
            <input
              type="checkbox"
              checked={stationIds.includes(station.id)}
              {...stationsInvalid}
              onChange={() => {
                setStationIds(toggled(stationIds, station.id));
              }}
            />
            {station.name}
          </label>
        ))}
      </fieldset>

      <fieldset className={rangeInvalid ? styles.invalid : undefined}>
        <legend>Time range</legend>
        <label className={styles.field}>
          Start
          <input
            type="datetime-local"
            required
            value={start}
            {...datesInvalid}
            onChange={(event) => {
              setStart(event.target.value);
            }}
          />
        </label>
        <label className={styles.field}>
          End (not included)
          <input
            type="datetime-local"
            required
            value={end}
            {...datesInvalid}
            onChange={(event) => {
              setEnd(event.target.value);
            }}
          />
        </label>
        <p className={styles.hint}>
          Madrid time. Up to 31 days of 10-minute values, or 10 years of averages.
        </p>
      </fieldset>

      <fieldset>
        <legend>Data</legend>
        <label className={styles.field}>
          Values
          <select
            value={aggregation}
            onChange={(event) => {
              setAggregation(event.target.value as Aggregation);
            }}
          >
            {AGGREGATIONS.map((option) => (
              <option key={option.id} value={option.id}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
        {FIELD_ORDER.map((field) => (
          <label key={field} className={styles.check}>
            <input
              type="checkbox"
              checked={fields.includes(field)}
              onChange={() => {
                setFields(toggled(fields, field));
              }}
            />
            {FIELD_LABELS[field]}
          </label>
        ))}
        <p className={styles.hint}>None ticked means all.</p>
      </fieldset>

      <div className={styles.actions}>
        <button type="submit" disabled={!canSend}>
          Show weather
        </button>
        <p id={messageId} className={styles.message} aria-live="polite">
          {problems.join(" ")}
        </p>
      </div>
    </form>
  );
}

function toggled<T>(items: T[], item: T): T[] {
  if (items.includes(item)) {
    return items.filter((candidate) => candidate !== item);
  }
  return [...items, item];
}
