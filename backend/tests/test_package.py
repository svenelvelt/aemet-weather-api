from importlib.metadata import version

import aemet_weather


def test_package_reports_its_installed_version() -> None:
    assert aemet_weather.__version__ == version("aemet-weather")
