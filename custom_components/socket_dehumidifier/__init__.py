"""The Socket Dehumidifier component."""
from __future__ import annotations

import importlib

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.typing import ConfigType

DOMAIN = "socket_dehumidifier"
PLATFORMS = [Platform.HUMIDIFIER]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the Socket Dehumidifier component without blocking the event loop."""
    for platform in PLATFORMS:
        await hass.async_add_import_executor_job(
            importlib.import_module, f"{__name__}.{platform}"
        )
    return True


