"""Diagnostics download (personal data removed)."""

from __future__ import annotations

import json
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from .const import DOMAIN
from .coordinator import MmsConfigEntry

REDACT = "**REDACTED**"
TO_REDACT = {
    CONF_PASSWORD,
    CONF_USERNAME,
    "passwd",
    "passwort",
    "token",
    "login",
    "kundeId",
    "kundenNr",
    "bestellerId",
    "essensteilnehmer",
    "vertragspartner",
    "rechnungskunde",
    "bankverbindung",
    "eMail",
    "telefon",
    "einrichtung",
    "einrichtungsVerlauf",
    "gruppeKunde",
    "rechnungsdaten",
    "domain",
}


def _scrub(obj: Any, secrets: list[str]) -> Any:
    """Redact known keys and replace IDs that also appear as dict keys."""
    text = json.dumps(obj, ensure_ascii=False, default=str)
    for secret in secrets:
        if secret and len(secret) >= 4:
            text = text.replace(secret, REDACT)
    return async_redact_data(json.loads(text), TO_REDACT)


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: MmsConfigEntry) -> dict[str, Any]:
    coordinator = entry.runtime_data
    client = coordinator.client
    account = client.account
    secrets = [
        entry.data.get(CONF_USERNAME, ""),
        entry.data.get(CONF_PASSWORD, ""),
    ]
    if account:
        secrets += [account.besteller_id, account.kunden_nr, account.participant]
    integration = await async_get_integration(hass, DOMAIN)

    days: dict[str, Any] = {}
    if coordinator.data:
        for d, day in sorted(coordinator.data.days.items()):
            days[d.isoformat()] = {
                "holiday": day.holiday,
                "closure": day.closure,
                "menus": {
                    group: {
                        "menu_id": m.menu_id,
                        "name": m.name,
                        "text": m.clean_text,
                        "codes": m.codes,
                        "price": m.price,
                        "order_deadline": m.order_deadline,
                        "cancel_deadline": m.cancel_deadline,
                        "locked": m.locked,
                        "quantity": m.quantity,
                    }
                    for group, m in sorted(day.menus.items())
                },
            }

    return _scrub(
        {
            "integration_version": str(integration.version),
            "entry": {
                "title": entry.title,
                "data": dict(entry.data),
                "unique_id": entry.unique_id,
            },
            "account": {
                "mandant_id": account.mandant_id if account else None,
                "has_facility": bool(account and account.facility),
                "closures": account.closures if account else None,
            },
            "coordinator": {
                "last_update_success": coordinator.last_update_success,
                "last_exception": repr(coordinator.last_exception) if coordinator.last_exception else None,
                "failed_updates": coordinator.failed_updates,
                "update_interval": str(coordinator.update_interval),
            },
            "groups": coordinator.data.groups if coordinator.data else None,
            "days": days,
            "last_responses": client.last_responses,
        },
        secrets,
    )
