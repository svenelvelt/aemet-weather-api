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
import { fieldHeading } from "../fields";
import { chartRows, shortLabel, type ChartRow } from "./rows";

const CHART_HEIGHT = 260;

// One colour per station, in request order; distinct for colour-blind readers.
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
  const rows = chartRows(weather, field);

  return (
    <figure>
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
          <Tooltip />
          <Legend />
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
    </figure>
  );
}
