"""Services: order / cancel meals for a date range."""

from __future__ import annotations

from datetime import date
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util
from homeassistant.util import slugify

from .api import MmsDeadlineError, MmsError, MmsResponseError, date_range
from .const import (
    ATTR_CONFIG_ENTRY_ID,
    ATTR_END_DATE,
    ATTR_MENUS,
    ATTR_SKIP_LATE,
    ATTR_START_DATE,
    DOMAIN,
    MAX_SERVICE_DAYS,
    SERVICE_CANCEL,
    SERVICE_ORDER,
)
from .coordinator import MmsConfigEntry

SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Required(ATTR_START_DATE): cv.date,
        vol.Optional(ATTR_END_DATE): cv.date,
        vol.Optional(ATTR_MENUS): vol.All(cv.ensure_list, [cv.string]),
        vol.Optional(ATTR_SKIP_LATE, default=False): cv.boolean,
    }
)


def _entry(hass: HomeAssistant, entry_id: str | None) -> MmsConfigEntry:
    entries = [e for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED]
    if entry_id:
        entries = [e for e in entries if e.entry_id == entry_id]
    if len(entries) != 1:
        raise ServiceValidationError(
            "Please specify config_entry_id"
            if len(entries) > 1
            else "No matching loaded MMS Essensbestellung entry"
        )
    return entries[0]


def _match_groups(wanted: list[str] | None, groups: dict[int, str]) -> set[int]:
    if not wanted:
        return set(groups)
    result: set[int] = set()
    for w in wanted:
        key = slugify(w)
        hits = {g for g, name in groups.items() if slugify(name) == key or str(g) == w.strip()}
        if not hits:
            raise ServiceValidationError(
                f"Unknown menu '{w}'. Available: " + ", ".join(f"{slugify(n)} ({n})" for n in groups.values())
            )
        result |= hits
    return result


async def _handle(call: ServiceCall, quantity: int) -> ServiceResponse:
    hass = call.hass
    entry = _entry(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))
    coordinator = entry.runtime_data
    start: date = call.data[ATTR_START_DATE]
    end: date = call.data.get(ATTR_END_DATE) or start
    if end < start:
        raise ServiceValidationError("end_date is before start_date")
    if (end - start).days + 1 > MAX_SERVICE_DAYS:
        raise ServiceValidationError(f"At most {MAX_SERVICE_DAYS} days per call")
    groups = _match_groups(call.data.get(ATTR_MENUS), coordinator.data.groups)
    skip_late = call.data[ATTR_SKIP_LATE]
    now = dt_util.now()

    try:
        days = await coordinator.client.get_days(start, end)
    except MmsResponseError as err:
        coordinator.report_api_error(err)
        raise HomeAssistantError(str(err)) from err
    except MmsError as err:
        raise HomeAssistantError(str(err)) from err

    changes: dict[date, dict[int, int]] = {}
    skipped: list[dict[str, Any]] = []
    for d in date_range(start, end):
        day = days.get(d)
        if day is None or not day.menus:
            continue  # weekend or no plan
        if day.closed:
            skipped.append({"date": d.isoformat(), "reason": "closed"})
            continue
        for g in sorted(groups):
            menu = day.menus.get(g)
            if menu is None or menu.quantity == quantity:
                continue
            ok = menu.can_order(now) if quantity > menu.quantity else menu.can_cancel(now)
            if not ok and skip_late:
                skipped.append({"date": d.isoformat(), "menu": menu.name, "reason": "deadline"})
                continue
            changes.setdefault(d, {})[g] = quantity

    try:
        result = await coordinator.client.set_orders(changes, now)
    except MmsDeadlineError as err:
        raise ServiceValidationError(str(err)) from err
    except MmsResponseError as err:
        coordinator.report_api_error(err)
        raise HomeAssistantError(str(err)) from err
    except MmsError as err:
        raise HomeAssistantError(str(err)) from err
    finally:
        await coordinator.async_request_refresh()

    return {
        "changed": [{k: v for k, v in c.items() if k != "group"} for c in result["changed"]],
        "skipped": skipped,
    }


async def _order(call: ServiceCall) -> ServiceResponse:
    return await _handle(call, 1)


async def _cancel(call: ServiceCall) -> ServiceResponse:
    return await _handle(call, 0)


def async_setup_services(hass: HomeAssistant) -> None:
    hass.services.async_register(
        DOMAIN, SERVICE_ORDER, _order, schema=SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )
    hass.services.async_register(
        DOMAIN, SERVICE_CANCEL, _cancel, schema=SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )
