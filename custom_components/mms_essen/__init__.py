"""Order and cancel kindergarten/school meals via RCS-MMS ("Mobiler MenüService")."""

from __future__ import annotations

from homeassistant.const import CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import DEFAULT_BASE_URL, MmsAuthError, MmsClient, MmsError
from .const import CONF_BASE_URL, CONF_MANDANT_ID, DOMAIN, ISSUE_API_CHANGED, ISSUE_UNREACHABLE
from .coordinator import MmsConfigEntry, MmsCoordinator
from .services import async_setup_services

PLATFORMS = [Platform.CALENDAR, Platform.SENSOR, Platform.SWITCH]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: MmsConfigEntry) -> bool:
    client = MmsClient(
        async_get_clientsession(hass),
        entry.data[CONF_MANDANT_ID],
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
        entry.data.get(CONF_BASE_URL, DEFAULT_BASE_URL),
    )
    try:
        await client.login()
    except MmsAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except MmsError as err:
        raise ConfigEntryNotReady(str(err)) from err

    coordinator = MmsCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: MmsConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: MmsConfigEntry) -> None:
    for issue in (ISSUE_API_CHANGED, ISSUE_UNREACHABLE):
        ir.async_delete_issue(hass, DOMAIN, f"{issue}_{entry.entry_id}")
