# AEMET response fixtures

Real responses from the AEMET OpenData Antarctic endpoint, captured on 2026-12-10, so tests
run against the true payload shape without calling the API.

| File | Request | What it shows |
|---|---|---|
| `index_success.json` | step 1 for station `89064`, 2025-01-15T00:00:00 to 2025-01-16T00:00:00 UTC | `estado` 200 with the `datos` and `metadatos` links |
| `index_no_data.json` | step 1 for station `89064`, 2026-03-28 | "no data" arrives as HTTP 200 with `estado` 404 in the body |
| `datos_89064_2025-01-15.json` | step 2 (the `datos` link) of the request above | 145 ten-minute records; both ends of the range are included |

Changes from the originals: the `datos` and `metadatos` links in `index_success.json` were
short-lived signed URLs and are replaced by placeholders. Everything else is byte for byte as
received (the data is declared as ISO-8859-15), so these files are excluded from the
whitespace hooks in `.pre-commit-config.yaml`.

Data © AEMET. Authorised use and reproduction citing AEMET as the author
(https://www.aemet.es/es/nota_legal).
