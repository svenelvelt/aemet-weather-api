import type { Aggregation, WeatherOut } from "../api/generated";

const AGGREGATION_NAMES: Record<Aggregation, string> = {
  none: "Every 10 minutes",
  hourly: "Hourly averages",
  daily: "Daily averages",
  monthly: "Monthly averages",
};

/** What the answer covers, in the API's own words and times. */
export function AnswerSummary({ weather }: { weather: WeatherOut }) {
  const stations = weather.results.map((result) => result.station).join(", ");
  const aggregation = AGGREGATION_NAMES[weather.aggregation];
  const range = `${weather.start} to ${weather.end}`;

  return (
    <p>
      {stations} · {aggregation} · {range}
    </p>
  );
}
