"""Repair issues and diagnostics."""

from __future__ import annotations

import json

from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from custom_components.mms_essen.const import DOMAIN, UNREACHABLE_ISSUE_AFTER
from custom_components.mms_essen.diagnostics import async_get_config_entry_diagnostics

from .fake_server import PASSWORD
from .test_init import setup  # noqa: F401  (fixture)


def _issue(hass: HomeAssistant, entry, name: str):
    return ir.async_get(hass).async_get_issue(DOMAIN, f"{name}_{entry.entry_id}")


async def test_api_change_creates_and_clears_issue(hass: HomeAssistant, setup, fake_mms) -> None:  # noqa: F811
    coordinator = setup.runtime_data
    assert _issue(hass, setup, "api_changed") is None

    fake_mms.break_plan = True
    await coordinator.async_refresh()
    assert not coordinator.last_update_success
    issue = _issue(hass, setup, "api_changed")
    assert issue is not None
    assert issue.severity is ir.IssueSeverity.ERROR
    assert "kunden" in issue.translation_placeholders["error"]

    fake_mms.break_plan = False
    await coordinator.async_refresh()
    assert coordinator.last_update_success
    assert _issue(hass, setup, "api_changed") is None


async def test_outage_issue_after_threshold(hass: HomeAssistant, setup, fake_mms) -> None:  # noqa: F811
    coordinator = setup.runtime_data
    fake_mms.http_error = True
    for i in range(UNREACHABLE_ISSUE_AFTER):
        assert _issue(hass, setup, "unreachable") is None, i
        await coordinator.async_refresh()
    issue = _issue(hass, setup, "unreachable")
    assert issue is not None and issue.severity is ir.IssueSeverity.WARNING
    assert _issue(hass, setup, "api_changed") is None

    fake_mms.http_error = False
    await coordinator.async_refresh()
    assert _issue(hass, setup, "unreachable") is None
    assert coordinator.failed_updates == 0


async def test_issue_removed_with_entry(hass: HomeAssistant, setup, fake_mms) -> None:  # noqa: F811
    fake_mms.break_plan = True
    await setup.runtime_data.async_refresh()
    assert _issue(hass, setup, "api_changed") is not None
    await hass.config_entries.async_remove(setup.entry_id)
    assert _issue(hass, setup, "api_changed") is None


async def test_diagnostics_redacted(hass: HomeAssistant, setup) -> None:  # noqa: F811
    diag = await async_get_config_entry_diagnostics(hass, setup)
    text = json.dumps(diag, ensure_ascii=False)
    for secret in (PASSWORD, "100000", "TESTBESTELLER", "TESTKUNDE", "Test Kind", "Kita Beispiel", "TOKEN"):
        assert secret not in text, secret
    assert diag["integration_version"] == "0.2.0"
    assert diag["entry"]["data"]["mandant_id"] == "105008-boerdekueche"
    assert diag["days"]["2026-12-18"]["menus"]["1"]["text"].startswith("Backfischfilet")
    assert "speiseplan/kundeAPI_1_5_1" in diag["last_responses"]
    assert diag["coordinator"]["last_update_success"] is True
