import { useState } from "react";

import type { WeatherOut } from "../api/generated";
import { fieldHeading } from "../fields";
import { tableRows } from "./rows";
import styles from "./WeatherTable.module.css";

const PAGE_SIZE = 100;

/** Every row of the answer, 100 to a page, with times exactly as the API sent them. */
export function WeatherTable({ weather }: { weather: WeatherOut }) {
  // The page belongs to one answer: a new answer starts again at the first page.
  const [paging, setPaging] = useState({ weather, page: 0 });
  const page = paging.weather === weather ? paging.page : 0;

  const rows = tableRows(weather);
  const first = page * PAGE_SIZE;
  const shown = rows.slice(first, first + PAGE_SIZE);
  const last = first + shown.length;

  function goTo(nextPage: number) {
    setPaging({ weather, page: nextPage });
  }

  return (
    <section>
      <table className={styles.table}>
        <thead>
          <tr>
            <th>Station</th>
            <th>Time (Madrid)</th>
            {weather.fields.map((field) => (
              <th key={field}>{fieldHeading(field)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {shown.map((row) => (
            <tr key={row.key}>
              <td>{row.station}</td>
              <td>{row.point.datetime}</td>
              {weather.fields.map((field) => (
                <td key={field}>{row.point[field] ?? "–"}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <nav className={styles.pages}>
        <button
          type="button"
          disabled={page === 0}
          onClick={() => {
            goTo(page - 1);
          }}
        >
          Previous
        </button>
        <span>
          Rows {first + 1}–{last} of {rows.length}
        </span>
        <button
          type="button"
          disabled={last >= rows.length}
          onClick={() => {
            goTo(page + 1);
          }}
        >
          Next
        </button>
      </nav>
    </section>
  );
}
