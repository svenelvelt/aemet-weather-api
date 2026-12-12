import { AGGREGATION_LABELS } from "../aggregations";
import type { WeatherOut } from "../api/generated";

/** What the answer covers, in the API's own words and times. */
export function AnswerSummary({ weather }: { weather: WeatherOut }) {
  const stations = weather.results.map((result) => result.station).join(", ");
  const aggregation = AGGREGATION_LABELS[weather.aggregation];
  const range = `${weather.start} to ${weather.end}`;

  return (
    <p>
      {stations} · {aggregation} · {range}
    </p>
  );
}
