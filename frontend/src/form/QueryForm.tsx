import { useState, type SyntheticEvent } from "react";

import type { WeatherQuery } from "../api/client";
import type { Aggregation, Field, StationOut } from "../api/generated";
import { toApiTime } from "../api/time";
import { FIELD_LABELS, FIELD_ORDER } from "../fields";
import styles from "./QueryForm.module.css";

const AGGREGATIONS: readonly { id: Aggregation; label: string }[] = [
  { id: "none", label: "None (10-minute values)" },
  { id: "hourly", label: "Hourly means" },
  { id: "daily", label: "Daily means" },
  { id: "monthly", label: "Monthly means" },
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

  const noStation = stationIds.length === 0;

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
      <fieldset>
        <legend>Stations</legend>
        {stations.map((station) => (
          <label key={station.id}>
            <input
              type="checkbox"
              checked={stationIds.includes(station.id)}
              onChange={() => {
                setStationIds(toggled(stationIds, station.id));
              }}
            />
            {station.name}
          </label>
        ))}
        {noStation && <p className={styles.hint}>Choose at least one station.</p>}
      </fieldset>

      <fieldset>
        <legend>Time range (Europe/Madrid)</legend>
        <label>
          Start
          <input
            type="datetime-local"
            required
            value={start}
            onChange={(event) => {
              setStart(event.target.value);
            }}
          />
        </label>
        <label>
          End, not included
          <input
            type="datetime-local"
            required
            value={end}
            onChange={(event) => {
              setEnd(event.target.value);
            }}
          />
        </label>
      </fieldset>

      <fieldset>
        <legend>Values</legend>
        <label>
          Aggregation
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
          <label key={field}>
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
        <p className={styles.hint}>No field ticked shows all three.</p>
      </fieldset>

      <button type="submit" disabled={busy || noStation}>
        Show weather
      </button>
    </form>
  );
}

function toggled<T>(items: T[], item: T): T[] {
  if (items.includes(item)) {
    return items.filter((candidate) => candidate !== item);
  }
  return [...items, item];
}
