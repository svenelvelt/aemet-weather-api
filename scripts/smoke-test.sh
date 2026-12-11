#!/usr/bin/env bash
# Checks a running API from the outside, without calling AEMET: readiness,
# the station list, and an invalid query answered as problem details.
#
# Usage: scripts/smoke-test.sh [base URL]   (default http://127.0.0.1:8000)
set -euo pipefail

base_url="${1:-http://127.0.0.1:8000}"
wait_seconds=60

fail() {
    echo "FAIL: $*" >&2
    exit 1
}

wait_until_ready() {
    # Gives up after wait_seconds: the database or the migrations never came up.
    for _ in $(seq "$wait_seconds"); do
        if curl --silent --fail --output /dev/null "$base_url/health/ready"; then
            return 0
        fi
        sleep 1
    done
    fail "not ready after ${wait_seconds} s"
}

check_stations() {
    local body
    body="$(curl --silent --fail "$base_url/api/v1/stations")"
    [[ "$body" == *'"id":"89064"'* ]] || fail "stations: 89064 missing in $body"
    [[ "$body" == *'"id":"89070"'* ]] || fail "stations: 89070 missing in $body"
}

check_invalid_query() {
    # An unknown station is refused before anything reaches AEMET.
    local headers
    headers="$(curl --silent --output /dev/null --dump-header - \
        "$base_url/api/v1/weather?station=99999&start=2025-01-01T00:00:00&end=2025-01-02T00:00:00")"
    [[ "$headers" == *" 422 "* ]] || fail "invalid query: expected 422, got: $headers"
    grep --quiet --ignore-case "^content-type: application/problem+json" <<<"$headers" \
        || fail "invalid query: not problem+json"
    grep --quiet --ignore-case "^x-request-id: " <<<"$headers" \
        || fail "invalid query: no X-Request-ID"
}

wait_until_ready
check_stations
check_invalid_query
echo "smoke test passed: $base_url"
