"""On-demand reads from reviewed public Eltariff endpoints, never background polling."""

import json
from datetime import datetime
from decimal import Decimal

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .eltariff import OPERATORS, EltariffError, TariffPreview, tariff_previews

MAX_RESPONSE_BYTES = 2 * 1024 * 1024
_TIMEOUT = aiohttp.ClientTimeout(total=15)
_HEADERS = {
    "Accept": "application/json",
    "User-Agent": "Electricity-Pro (Home Assistant tariff preview)",
}


async def _read(session: aiohttp.ClientSession, url: str) -> object:
    async with session.get(
        url, headers=_HEADERS, timeout=_TIMEOUT, allow_redirects=False
    ) as response:
        if response.status in (401, 403):
            raise EltariffError("authentication")
        if response.status != 200:
            raise EltariffError("cannot_connect")
        payload = bytearray()
        async for chunk in response.content.iter_chunked(65536):
            payload.extend(chunk)
            if len(payload) > MAX_RESPONSE_BYTES:
                raise EltariffError("invalid_response")
        try:
            return json.loads(payload, parse_float=Decimal)
        except ValueError as error:
            raise EltariffError("invalid_response") from error


async def async_tariff_previews(
    hass: HomeAssistant, operator_key: str, at: datetime
) -> tuple[TariffPreview, ...]:
    operator = OPERATORS.get(operator_key)
    if operator is None:
        raise EltariffError("invalid_operator")
    session = async_get_clientsession(hass)
    try:
        info = await _read(session, f"{operator.base_url}/info")
        response = await _read(session, f"{operator.base_url}/tariffs")
        return await hass.async_add_executor_job(
            tariff_previews, operator, info, response, at
        )
    except (aiohttp.ClientError, TimeoutError) as error:
        raise EltariffError("cannot_connect") from error
