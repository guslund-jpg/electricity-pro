"""Frozen public price evidence and isolated HA restart support, without an API."""

from contextlib import asynccontextmanager
import json
from pathlib import Path

from homeassistant.helpers import frame
from pytest_homeassistant_custom_component.common import async_test_home_assistant

from custom_components.electricity_pro.saved_grid_prices import ImportedTerms


def saved_terms(operator="goteborg"):
    path = Path(__file__).parent / "fixtures/saved-grid-prices" / f"{operator}.json"
    return ImportedTerms.from_dict(json.loads(path.read_text()))


@asynccontextmanager
async def core(config_dir):
    async with async_test_home_assistant(config_dir=config_dir) as hass:
        frame.async_setup(hass)
        try:
            yield hass
        finally:
            await hass.async_stop(force=True)
