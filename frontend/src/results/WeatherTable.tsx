import { useState } from "react";

import type { WeatherOut } from "../api/generated";
import { fieldHeading } from "../fields";
import { formatValue, sortedRows, tableRows, type Sort, type SortColumn } from "./rows";
import styles from "./WeatherTable.module.css";

const PAGE_SIZE = 100;
// Oldest first, so the stations' readings for the same time sit next to each other.
const BY_TIME: Sort = { column: "datetime", direction: "ascending" };

/** Which page and sort are shown; both belong to one answer. */
interface View {
  weather: WeatherOut;
  page: number;
  sort: Sort;
}

/**
 * Every row of the answer, 100 to a page, with times exactly as the API sent
 * them. Sorted by time at first; a column header sorts all rows by that
 * column, and a second click reverses.
 */
export function WeatherTable({ weather }: { weather: WeatherOut }) {
  const [savedView, setView] = useState<View>({ weather, page: 0, sort: BY_TIME });
  // A new answer starts again sorted by time, on the first page.
  const view = savedView.weather === weather ? savedView : { weather, page: 0, sort: BY_TIME };

  const rows = sortedRows(tableRows(weather), view.sort);
  const first = view.page * PAGE_SIZE;
  const shown = rows.slice(first, first + PAGE_SIZE);
  const last = first + shown.length;

  const columns: { id: SortColumn; label: string }[] = [
    { id: "station", label: "Station" },
    { id: "datetime", label: "Time (Madrid)" },
    ...weather.fields.map((field) => ({
      id: field,
      label: fieldHeading(field),
    })),
  ];

  function sortBy(column: SortColumn) {
    setView({ weather, page: 0, sort: nextSort(view.sort, column) });
  }

  function goTo(page: number) {
    setView({ ...view, page });
  }

  return (
    <section>
      <div className={styles.scroller}>
        <table className={styles.table}>
          <thead>
            <tr>
              {columns.map((column) => (
                <th key={column.id} aria-sort={ariaSort(view.sort, column.id)}>
                  <button
                    type="button"
                    className={styles.sortButton}
                    onClick={() => {
                      sortBy(column.id);
                    }}
                  >
                    {column.label}
                    <span aria-hidden="true">{sortArrow(view.sort, column.id)}</span>
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((row) => (
              <tr key={row.key}>
                <td>{row.station}</td>
                <td>{row.point.datetime}</td>
                {weather.fields.map((field) => (
                  <td key={field}>{formatValue(row.point[field], weather.aggregation)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <nav className={styles.pages}>
        <button
          type="button"
          disabled={view.page === 0}
          onClick={() => {
            goTo(view.page - 1);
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
            goTo(view.page + 1);
          }}
        >
          Next
        </button>
      </nav>
    </section>
  );
}

/** Ascending on a new column; the other way round on the same one. */
function nextSort(current: Sort, column: SortColumn): Sort {
  if (current.column === column && current.direction === "ascending") {
    return { column, direction: "descending" };
  }
  return { column, direction: "ascending" };
}

function ariaSort(sort: Sort, column: SortColumn): "ascending" | "descending" | "none" {
  if (sort.column !== column) {
    return "none";
  }
  return sort.direction;
}

function sortArrow(sort: Sort, column: SortColumn): string {
  const direction = ariaSort(sort, column);
  if (direction === "none") {
    return "";
  }
  return direction === "ascending" ? " ▲" : " ▼";
}
