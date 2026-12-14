# AEMET Antarctic weather API

A Python web service that serves historical weather from AEMET's two Spanish Antarctic
stations, Juan Carlos I and Gabriel de Castilla: temperature, pressure and wind speed,
as 10-minute values or as hourly, daily or monthly averages in Madrid time, correct on
the days the clocks change. A small web page on top shows the data as charts and a table.

The users are the FAA team studying new assets (for example a wind farm in Antarctica)
and other teams, traders included, calling it many times a day. AEMET publishes new data
only now and then, is sometimes slow or down, and has a tight rate limit. So I built the
service around one idea: **fetch each month from AEMET once, keep it in Postgres, and
answer from there.** Repeated requests never reach AEMET, and when AEMET is down the
stored data is still served.

## Contents

- [Quick start](#quick-start)
- [Using the API](#using-the-api)
- [Time zones and daylight saving time](#time-zones-and-daylight-saving-time)
- [How it works](#how-it-works)
- [Robustness](#robustness)
- [Design decisions and trade-offs](#design-decisions-and-trade-offs)
- [The frontend](#the-frontend)
- [Testing and quality checks](#testing-and-quality-checks)
- [Logging, tracing and performance](#logging-tracing-and-performance)
- [Running it on Azure](#running-it-on-azure)
- [Development](#development)
- [Assumptions](#assumptions)
- [Limitations and future work](#limitations-and-future-work)

## Quick start

You need Docker with Compose, and an AEMET OpenData API key
([register here](https://opendata.aemet.es/centrodedescargas/inicio)).

```bash
cp .env.example .env        # then set AEMET_API_KEY and POSTGRES_PASSWORD
docker compose up --build
```

This starts Postgres, runs the database migrations once, then starts the API and the web page:

| What | Where |
|---|---|
| Web page | http://localhost:8080 (set `WEB_PORT` in `.env` if 8080 is taken) |
| API | http://localhost:8000/api/v1/weather |
| API docs (Swagger UI / ReDoc) | http://localhost:8000/docs, http://localhost:8000/redoc |
| Health checks | http://localhost:8000/health/live, http://localhost:8000/health/ready |

Both ports are bound to `127.0.0.1` only. `scripts/smoke-test.sh` checks a running stack
from the outside without calling AEMET; CI runs it against the images it builds.

The first request for a period fetches its months from AEMET and takes a few seconds; the
same period is then answered from the database in milliseconds.

## Using the API

### `GET /api/v1/weather`

| Parameter | Required | Values |
|---|---|---|
| `start`, `end` | yes | `YYYY-MM-DDTHH:MM:SS`, optionally followed by `Z` or an offset like `+02:00`. Without an offset, the time is Madrid time. The period is `[start, end)`: `end` is not included. |
| `station` | yes, repeatable | `89064` (Juan Carlos I), `89070` (Gabriel de Castilla); `GET /api/v1/stations` lists them |
| `aggregation` | no | `none` (default, the 10-minute values), `hourly`, `daily`, `monthly` |
| `fields` | no, repeatable | `temperature`, `pressure`, `wind_speed`; none means all three |

The night the clocks went back in 2025, hourly, for Juan Carlos I (real data):

```bash
curl 'http://localhost:8000/api/v1/weather?station=89064&start=2025-10-26T01:00:00&end=2025-10-26T04:00:00&aggregation=hourly&fields=temperature&fields=wind_speed'
```

```json
{
  "aggregation": "hourly",
  "timezone": "Europe/Madrid",
  "start": "2025-10-26T01:00:00+02:00",
  "end": "2025-10-26T04:00:00+01:00",
  "fields": ["temperature", "wind_speed"],
  "results": [
    {
      "station_id": "89064",
      "station": "JCI Estacion meteorologica",
      "data": [
        { "datetime": "2025-10-26T01:00:00+02:00", "temperature": -2.25, "wind_speed": 2.93 },
        { "datetime": "2025-10-26T02:00:00+02:00", "temperature": -2.25, "wind_speed": 2.88 },
        { "datetime": "2025-10-26T02:00:00+01:00", "temperature": -2.32, "wind_speed": 3.55 },
        { "datetime": "2025-10-26T03:00:00+01:00", "temperature": -2.45, "wind_speed": 3.32 }
      ]
    }
  ]
}
```

- The 02:00 hour appears twice: once in summer time, once in winter time.
- `start` and `end` echo how the request was read, so a time sent without an offset shows
  which instant it became.
- `station` is AEMET's name for the station (`nombre`), as the brief maps it; `station_id`
  is the stable key.
- `results` follow the order of the `station` parameters, and each point carries only the
  requested fields. Averages are rounded to two decimals, 10-minute values are passed
  through, and a missing value is `null`.
- `X-Data-Stale: true` means some months couldn't be rechecked with AEMET just now, so the
  stored data was served.
- Every answer has an `X-Request-ID` header; send your own and it is kept, so your logs and
  the service's can be matched.

A period can be up to **31 days** of 10-minute values, or **3653 days (about 10 years)** of
averages. Both limits are settings, counted in Madrid calendar days, so a whole October fits
although its 25-hour day makes it an hour longer.

### Errors

Every error is an [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457) problem details answer
(`application/problem+json`). Programs should branch on `type`; `title` and `detail` are for
people.

```json
{
  "type": "/problems/invalid-query",
  "title": "Invalid request",
  "status": 422,
  "detail": "Check these query parameters: start.",
  "errors": [
    { "param": "start", "message": "invalid datetime '2025-10-26': expected YYYY-MM-DDTHH:MM:SS, optionally followed by Z or ±HH:MM" }
  ]
}
```

| `type` | Status | Meaning | What to do |
|---|---|---|---|
| `/problems/invalid-query` | 422 | Parameters are wrong; `errors` lists each one. | Fix them. |
| `/problems/loading` | 503 | Months are still being fetched from AEMET within its rate limit; `months_loaded` of `months_total` are done. | Repeat the request after `Retry-After`; it continues where it stopped. |
| `/problems/source-unavailable` | 503 | AEMET is down or refusing calls, and some months were never stored. | Retry after `Retry-After`. |
| `/problems/source-invalid-answer` | 502 | AEMET sent data that couldn't be read (logged). | Retrying won't help until AEMET fixes it. |
| `/problems/store-unavailable` | 503 | The database can't be reached, usually briefly. | Retry after `Retry-After`. |
| `/problems/internal-error` | 500 | A bug; details are logged, not sent. | Quote the `X-Request-ID`. |
| `about:blank` | 404, 405, … | Unknown path or wrong method (a 405 keeps `Allow`). | Fix the URL or method. |

A rejected AEMET key is a configuration problem, not the caller's: it is logged as
`CRITICAL` and callers get `/problems/source-unavailable`.

### Other endpoints

- `GET /api/v1/stations`: the known stations with plain names, e.g.
  `{"id": "89064", "name": "Juan Carlos I"}`.
- `GET /health/live` (the process is up) and `GET /health/ready` (the database answers).
  None of these call AEMET, so probes never spend its quota.

## Time zones and daylight saving time

This is where energy software usually goes wrong, so I treated it most carefully: a Madrid
day has 23 or 25 hours twice a year, and trading works with exactly those local days.

- **Every instant inside the service is UTC.** Madrid time is applied only when reading a
  time without an offset, when making buckets, and when writing the answer.
- **Buckets follow Madrid's clock** and are labelled with their start. Hourly buckets are
  real hours: two 02:00 rows on 26 October 2025, none on 30 March 2025. A day runs from local
  midnight to local midnight (23, 24 or 25 hours); a month is a Madrid calendar month.
- **Bucket starts come from Python's `zoneinfo`**, not from a library's resampling; pandas
  then assigns readings to buckets and averages them. The brief's examples (25 October and
  29 March 2026) are tests, and against real AEMET data 26 October 2025 gives 25 hourly rows
  and 30 March 2025 gives 23.
- **The server's time zone doesn't matter.** No code reads it (ruff's `DTZ` rules forbid
  naive datetimes), CI runs all tests under `UTC`, `Europe/Madrid`, `America/New_York` and
  `Pacific/Auckland`, and Hypothesis property tests check it on generated data.

| Case | What happens |
|---|---|
| No offset, in the repeated hour (`2025-10-26T02:30:00`) | The **first** 02:30 (`+02:00`), as `zoneinfo` reads it. Send `+01:00` for the second. |
| No offset, in the skipped hour (`2025-03-30T02:30:00`) | Read with the offset before the change, i.e. the instant `03:30+02:00`. |
| Empty buckets | Returned with `null` values, so the series is regular and gaps show. |
| A period starting mid-bucket (hourly from `10:30`) | The `10:00` bucket averages 10:30–10:50 and keeps its `10:00` label. |
| Missing values | Left out of the mean; no values at all gives `null`. |

## How it works

```mermaid
flowchart TD
    caller(["Caller or web page"]) -->|GET /api/v1/weather| api

    subgraph app ["FastAPI app"]
        api["api/<br/>check the query, map errors<br/>to problem details"]
        api --> plan["WeatherService<br/>split the period into UTC months"]
        plan --> fresh{"Month stored<br/>and fresh?"}
        fresh -->|no| flight["Single flight<br/>one shared fetch per month"]
        flight --> retry["Retry<br/>backoff with jitter"]
        retry --> breaker["Circuit breaker"]
        breaker --> limiter["Rate limiter<br/>15 calls a minute, all replicas"]
        limiter --> client["AEMET client"]
        client --> save["Replace the month<br/>in one transaction"]
        save --> read
        fresh -->|yes| read["Read start to end<br/>from the store"]
        read --> agg["Aggregate in Madrid time<br/>pandas, in a worker thread"]
    end

    client -->|two-step download| aemet[("AEMET OpenData")]
    limiter -.-> db
    save -.-> db
    read -.-> db[("Postgres<br/>observations, chunks,<br/>upstream_calls")]
    agg --> answer(["JSON answer in Madrid time"])
```

Solid arrows are the path of a request; dotted arrows are database access. A month that is
stored and fresh skips the whole fetch path, which is how repeated requests are answered
without calling AEMET.

Dependencies point inwards. `domain/` is pure Python with no I/O (models, time rules,
aggregation, freshness rules). `service.py` reaches the store, the rate limiter and AEMET
only through the Protocols in `ports.py`, so unit tests use small fakes. Nothing outside
`storage/` imports SQLAlchemy, and nothing outside `aemet/` knows AEMET's format.

```
backend/src/aemet_weather/
  domain/      models, time rules, aggregation, freshness rules (pure)
  aemet/       AEMET client and record parsing
  storage/     Postgres tables, store and rate limiter
  resilience/  retry, circuit breaker, single flight
  api/         routes, query parsing, schemas, problem details, middleware
  ports.py     the Protocols the service depends on
  service.py   the use case: months → freshness → fetch → read → aggregate
frontend/src/  api/ (client, loading loop, generated types), form/, results/
```

**Whole months.** AEMET returns at most one month per call, so I fetch whole UTC calendar
months. Requests then share stored months, and any period inside a stored month never needs
AEMET again.

**A store, not a cache.** Published history doesn't change, so stored months don't expire.
Postgres keeps them across restarts, shares them between replicas and still has them when
AEMET is down. The `chunks` table records each fetched month, which tells "AEMET has no data
for this month" apart from "we never asked". A month is checked again only when a request
needs it (there is no background job spending quota):

| Month | Checked again |
|---|---|
| Never stored | Fetched by the first request that needs it |
| Current, or ended 30 days ago or less ("recent") | After 6 hours ("new data a few times per day") |
| Has data, no longer recent, but last fetched while it was | Once more: AEMET may have added readings since |
| Has data, last fetched after it stopped being recent | Never |
| No data, ended 30 days to 2 years ago (may await publication) | After 7 days |
| No data, ended more than 2 years ago | Never: a real gap |
| In the future, or before the station's first data | Never fetched |

## Robustness

| Concept | Where | Why |
|---|---|---|
| Stored months | `service.py`, `domain/chunks.py` | Repeats are answered from Postgres; AEMET is called once per month. |
| Shared sliding-window rate limit | `storage/upstream_limiter.py` | At most 15 AEMET calls in any 60 s **across all replicas**: a Postgres advisory lock and the database clock. A per-minute counter would allow 30 around a minute boundary. AEMET documents 40/min, but its quota header started at about 20 in my tests. The table also logs every call, kept for 7 days. |
| Quota header | `service.py` | When AEMET says fewer than 3 calls remain, no new fetches start. |
| Call budget per request | `service.py` | At most 10 AEMET calls per request, 4 at a time. A cold 10-year range answers `/problems/loading` with progress instead of using up the shared quota. |
| Request deadline | `service.py` | A request waits for AEMET at most 20 s; running fetches finish in the background and the retry finds them stored. |
| Single flight | `resilience/single_flight.py` | Concurrent requests for one month share one fetch, which survives a caller disconnecting. |
| Retries with backoff and jitter | `resilience/retry.py` | Up to 3 attempts, only for timeouts, connection errors, 5xx and expired download links. Never for 429: the quota resets each minute and refused calls still count. |
| Circuit breaker | `resilience/circuit_breaker.py` | After 5 failures in a row, AEMET is left alone for 60 s, then one trial call decides. |
| Stored data when AEMET fails | `service.py` | A month stored before is served with `X-Data-Stale`; only months never stored fail. |
| Atomic month replace | `storage/postgres.py` | One transaction per month: re-fetching is idempotent and a crash never leaves half a month. |
| Typed errors | `aemet/errors.py`, `api/errors.py` | AEMET reports errors inside HTTP 200 bodies; they become typed exceptions, mapped to problem types in one place. |
| Strict validation | `domain/time_rules.py`, `api/query.py` | Only the brief's datetime format; no Unix timestamps or date-only strings. |
| Dependency injection | `ports.py`, `main.py` | Real adapters are wired at startup, fakes in tests; a clock is injected wherever "now" matters. |
| Secrets kept out | `settings.py`, `logs.py` | The key is a `SecretStr` sent as a header; a test checks it never reaches the logs. Signed download links are kept out of logs and traces. |

## Design decisions and trade-offs

- **Postgres as the store.** Redis suits expiring caches; this data is expensive to fetch
  and never changes, so it belongs in a durable, shared store, which also hosts the shared
  rate limiter and audit log. SQLAlchemy Core rather than the ORM: the queries are a range
  read and a bulk replace. Alembic migrations run as their own step, never on startup.
- **One request fails as a whole.** If one station can't be loaded, the request answers 503
  rather than silently dropping it: partial results are easy to misread in trading.
- **One name per station, as AEMET gives it.** AEMET sends `nombre` with each month's
  readings; I store it with the month and answer with the latest one, so a station has the
  same name for any period, even one without data. Only a station AEMET has never sent
  readings for falls back to the configured name. `station_id` is the stable key.
- **Problem details**, not FastAPI's `{"detail": …}`: one standard shape for every error,
  which clients and gateways such as API Management know, with a `type` per kind so the
  three 503s can be told apart without parsing text.
- **Versioning in the path** (`/api/v1`). A v2 would be its own app with its own OpenAPI
  document, so operation ids (`get_weather`) carry no version.
- **No coordination between replicas for a month's first fetch.** Two replicas may both
  fetch the same cold month once; the shared limiter caps the total and the replace keeps
  the data correct. Leases would remove that at the cost of the hardest concurrency code
  in the project, so I'd add them only if the audit log showed duplicates mattering.
- **No in-memory mode.** The service always runs on Postgres, tests included
  (testcontainers): a mode nobody runs in production isn't really tested.

## The frontend

A small React page in TypeScript (Vite) in `frontend/`: choose stations, a period, the kind
of values and the fields; see a chart per field and a table of every row (100 a page,
sortable).

- **The browser never converts times.** The page sends Madrid times as the API expects and
  shows the API's labels unchanged. The chart's x axis is those labels, not a time axis,
  which would merge the two 02:00 rows. It works the same in any browser time zone.
- **Types come from the API.** `export-openapi` writes the OpenAPI document and
  `@hey-api/openapi-ts` generates TypeScript types; CI fails if they drift from the backend.
- **Loading shows progress** ("X of Y months"), waits for `Retry-After` and retries a
  bounded number of times.
- **The form refuses what the API would**, marking the group with the problem.
- **Stations show their plain names** from `/api/v1/stations` ("Juan Carlos I"), matched by
  `station_id`, rather than AEMET's labels in the data.
- **Large answers stay fast:** at most 1,500 points per chart, and the chart library loads
  only when needed.

In Compose, nginx serves the page and passes `/api/` to the API: one origin, no CORS. The
image runs as a non-root user.

## Testing and quality checks

I wrote the code test-first; most commits add a test and the code that makes it pass.

| Level | How |
|---|---|
| Domain | pytest, plus Hypothesis property tests for the time rules and bucket counts |
| AEMET client | respx: the two-step download, each `estado`, `"NaN"`, repeated times, ISO-8859-15, retries, the key as a header; recorded real responses in `tests/fixtures/` |
| Service | Fakes and an injected clock: freshness, retries, breaker, single flight, stale data, resumable loading, the event loop staying free |
| Postgres | testcontainers (Postgres 18): migrations, the month replace, range reads, the rate limiter under concurrency and across a minute boundary, one end-to-end test |
| HTTP API | httpx against the app: parameters, problem details, headers, the OpenAPI document |
| Frontend | Vitest, Testing Library and MSW |

460 backend tests (about 25 s; Docker for the Postgres ones) and 107 frontend tests, both
at 100% line and branch coverage with a 90% gate.

**CI** (GitHub Actions) on every push: a gitleaks secret scan; ruff, `ruff format` and
`mypy --strict`; the backend tests under four time zones and Python 3.13 and 3.14; the
frontend's ESLint (typescript-eslint, strict type-checked), types, tests and build; the API types
drift check; `pip-audit` and `npm audit`; and both images built, the Compose stack
started and the smoke test run against it. Pre-commit hooks run the same checks, and
Dependabot proposes dependency, Actions and base image updates weekly.

## Logging, tracing and performance

- **Logs** are JSON lines in containers, text locally (`LOG_FORMAT`). Lines carry the request
  id, each request ends with a summary line, and every AEMET call, retry, circuit change,
  rate-limit wait and stale answer is logged (never the key). The `upstream_calls` table is a
  queryable audit trail of the last 7 days of AEMET calls.
- **Tracing** with OpenTelemetry (FastAPI, httpx, SQLAlchemy) is optional: set
  `OTEL_ENABLED=true` and `COMPOSE_PROFILES=tracing`, and Compose starts Jaeger at
  http://localhost:16686. On Azure the traces would go to Application Insights.
- **Performance.** 10 years of daily averages for one station (about 526,000 rows) take
  **1.9 s**. `EXPLAIN ANALYZE` shows a primary-key range scan taking 38 ms; the rest is
  Python (moving rows, building objects, 0.38 s of pandas). The largest answer the limits
  allow, hourly averages of both stations over 10 years, takes **4.6 s**: 175,000 points,
  16.5 MB of JSON. Reading and averaging run in a worker thread, so a long request doesn't
  hold up others or the health checks (tests check that the event loop keeps running).
  Building the JSON does run on the event loop and pauses it for up to 0.5 s at that size.
  If it ever needs to be faster: read straight into pandas, or average in SQL with
  `date_trunc('day', observed_at, 'Europe/Madrid')` (truncating an already converted
  timestamp gets DST days wrong); and for answers that large, a shorter range limit for
  hourly averages, or paging.

## Running it on Azure

A design, not deployed here. The service runs as several replicas: its only in-process state
(the circuit breaker, single flight) affects efficiency, not correctness.

- **API:** Container Apps (or AKS), two or more replicas, with the health endpoints as
  probes; migrations as a Container Apps job before each release.
- **Database:** Azure Database for PostgreSQL Flexible Server, Postgres 18, a small
  burstable tier (a few million rows).
- **Secrets:** the AEMET key and database password in Key Vault, read via managed identity.
- **Monitoring:** OpenTelemetry to Application Insights; alerts on 5xx, open circuits and
  AEMET quota.
- **In front:** API Management for authentication and per-caller rate limits.
- **Cost** is mostly the minimum replicas and the database tier, since stored data keeps
  AEMET traffic and database growth small. All of it would be Terraform or Bicep, deployed
  from the pipeline.

## Development

Backend (needs [uv](https://docs.astral.sh/uv/), and Docker for the Postgres tests):

```bash
cd backend
uv sync
uv run pytest --cov                  # everything, with coverage
uv run pytest -m "not integration"   # the quick loop, no Docker
uv run ruff check && uv run ruff format --check && uv run mypy
```

Frontend (Node 26, see `frontend/.nvmrc`):

```bash
cd frontend
npm ci
npm run dev           # http://localhost:5173, /api goes to the API on port 8000
npm run coverage
npm run lint && npm run typecheck && npm run format:check
```

After changing the API, regenerate the frontend's types (CI checks them):

```bash
cd backend && uv run export-openapi ../frontend/openapi.json
cd ../frontend && npm run generate:api
```

Git hooks: `uvx pre-commit install`. All settings are environment variables (see
`.env.example` and `backend/src/aemet_weather/settings.py`): the rate limit, refresh times,
range limits, call budget, deadline and station list.

## Assumptions

- **"Adds new data a few times per day."** AEMET's metadata says the Antarctic data is
  published yearly, and whole recent years were already there in my tests. I followed the
  brief anyway: recent months are rechecked every 6 hours, which costs a few calls a day at most.
- **Stations.** AEMET has no endpoint listing the Antarctic stations, so the service has a
  configured list (`STATIONS`): it rejects unknown ids without calling AEMET, knows each
  station's first data, and names stations before any data is stored. The names are AEMET's
  from its API specification, without the "Estación Meteorológica" every station here shares.
  The specification lists four stations; the two
  defaults are the meteorological ones the brief names. I checked the two radiometric
  stations (89064R, 89064RA) with live calls: they report radiation every 30 minutes and
  none of temperature, pressure or wind, so they are left out.
- **First data.** Months before 1988 (Juan Carlos I) and 2005 (Gabriel de Castilla) are never
  fetched; I found those dates with a few live calls.
- **Means.** The aggregations return the mean, as the brief asks (see the wind note below).

## Limitations and future work

- **Wind energy needs more than the mean speed.** Power grows with the cube of the speed: a
  bucket of 0 and 10 m/s averages 5 m/s but holds about four times the energy of a steady
  5 m/s. For feasibility studies I'd add the maximum, the mean of v³, or a power-curve
  estimate, plus gusts (`velx`) and direction (`ddd`) from AEMET's data.
- **HTTP caching.** Answers for long-past periods never change, so they could carry
  `Cache-Control` or an `ETag`, letting clients and API Management answer repeats; recent
  periods would get a short lifetime matching the 6-hour refresh.
- **Bulk history.** A cold 10-year range loads through repeated requests; an asynchronous
  load job or a scheduled backfill would suit it better once usage is known.
- **Months that keep failing** are tried again on later requests (rate-limited and logged);
  remembering them would save the calls. Such errors don't open the circuit, on purpose.
- **Manual refresh** means deleting a month's row in `chunks`; an admin endpoint would be cleaner.
- **The frontend checks the default limits**; it should read them from the API.
- **Also:** opt-in partial answers, leases between replicas, metrics dashboards, Playwright
  tests against the Compose stack, infrastructure as code, and serving the API docs' scripts
  locally instead of from FastAPI's default CDN.
