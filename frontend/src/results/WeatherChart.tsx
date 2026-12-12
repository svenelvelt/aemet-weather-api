import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { Field, WeatherOut } from "../api/generated";
import { fieldHeading, valueWithUnit } from "../fields";
import { chartRows, shortLabel, thinned, type ChartRow } from "./rows";
import styles from "./WeatherChart.module.css";

const CHART_HEIGHT = 260;
// About one point per pixel of a wide screen: more only slows the chart down.
const MAX_POINTS = 1500;
// One colour per station, in request order; told apart by colour-blind readers too.
const STATION_COLOURS = ["#0b6bcb", "#d55e00", "#009e73", "#cc79a7"];

/** One line chart per requested field, with a line per station. */
export function WeatherChart({ weather }: { weather: WeatherOut }) {
  return (
    <section>
      {weather.fields.map((field) => (
        <FieldChart key={field} weather={weather} field={field} />
      ))}
    </section>
  );
}

function FieldChart({ weather, field }: { weather: WeatherOut; field: Field }) {
  const allRows = chartRows(weather, field);
  const { rows, step } = thinned(allRows, MAX_POINTS);

  return (
    <figure className={styles.figure}>
      <h3>{fieldHeading(field)}</h3>
      <ResponsiveContainer width="100%" height={CHART_HEIGHT}>
        <LineChart data={rows}>
          <CartesianGrid strokeDasharray="3 3" />
          {/* Categories, not a time axis: a browser time axis would merge the two
              02:00 hours of the day summer time ends. */}
          <XAxis
            dataKey="datetime"
            type="category"
            tickFormatter={(label: string) => shortLabel(label, weather.aggregation)}
            minTickGap={24}
          />
          <YAxis domain={["auto", "auto"]} />
          <Tooltip formatter={valueWithUnit(field)} />
          {/* In request order, like the table, not sorted by name. */}
          <Legend itemSorter={null} />
          {weather.results.map((result, index) => (
            <Line
              key={result.station_id}
              name={result.station}
              dataKey={(row: ChartRow) => row.values[result.station_id]}
              stroke={STATION_COLOURS[index % STATION_COLOURS.length]}
              dot={false}
              isAnimationActive={false}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
      {step > 1 && (
        <figcaption className={styles.caption}>
          Showing 1 in {step} points ({rows.length} of {allRows.length}). The table has all of them.
        </figcaption>
      )}
    </figure>
  );
}
