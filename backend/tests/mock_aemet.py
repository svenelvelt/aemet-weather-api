"""AEMET's two steps over HTTP, mocked with respx, for tests that run the real client."""

import json
import re
from datetime import UTC, datetime

import httpx
import respx

from aemet_weather.domain.ranges import month_of
from tests.builders import TEN_MINUTES

BASE_URL = "https://opendata.aemet.example/opendata"
DATOS_HOST = "https://datos.aemet.example"


class MockAemet:
    """AEMET's two steps over HTTP: an index answer with a `datos` link, then the records.

    Each month gets a reading every 10 minutes; the temperature is the day of the
    month, so daily means are easy to check.
    """

    def __init__(self, router: respx.MockRouter) -> None:
        index_url = re.escape(BASE_URL) + (
            r"/api/antartida/datos/fechaini/(?P<first>[^/]+)/fechafin/[^/]+/estacion/(?P<station>\w+)"
        )
        datos_url = re.escape(DATOS_HOST) + r"/(?P<station>\w+)/(?P<first>[^/]+)"
        self.index = router.get(url__regex=index_url).mock(side_effect=self._index)
        self.datos = router.get(url__regex=datos_url).mock(side_effect=self._datos)

    def _index(self, request: httpx.Request, station: str, first: str) -> httpx.Response:
        answer = {"descripcion": "exito", "estado": 200, "datos": f"{DATOS_HOST}/{station}/{first}"}
        return httpx.Response(200, json=answer, headers={"Remaining-request-endpoint": "18"})

    def _datos(self, request: httpx.Request, station: str, first: str) -> httpx.Response:
        start = datetime.strptime(first, "%Y-%m-%dT%H:%M:%SUTC").replace(tzinfo=UTC)
        month = month_of(start)
        records = []
        observed_at = month.start
        while observed_at < month.end:
            records.append(_record(station, observed_at))
            observed_at += TEN_MINUTES
        body = json.dumps(records).encode("iso-8859-15")
        return httpx.Response(200, content=body)


def _record(station: str, observed_at: datetime) -> dict[str, object]:
    return {
        "identificacion": station,
        "nombre": "JCI Estacion meteorologica",
        "fhora": observed_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "temp": float(observed_at.day),
        "pres": 990.0,
        "vel": "NaN",
    }
