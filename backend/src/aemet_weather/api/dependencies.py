"""What request handlers get from the app: the shared objects created at startup."""

from dataclasses import dataclass

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncEngine

from aemet_weather.service import WeatherService
from aemet_weather.settings import Settings


@dataclass(frozen=True, slots=True)
class Resources:
    """Created once at startup and shared by every request."""

    settings: Settings
    engine: AsyncEngine
    service: WeatherService


def get_resources(request: Request) -> Resources:
    """The app's resources, for use with `Depends`."""
    resources = getattr(request.app.state, "resources", None)
    if not isinstance(resources, Resources):
        raise TypeError("the app was started without its resources")
    return resources
