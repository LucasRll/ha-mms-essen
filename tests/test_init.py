"""Integration tests in a Home Assistant test instance."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.mms_essen.const import DOMAIN

from .fake_server import PASSWORD

NOW = datetime(2026, 12, 17, 11, 0, tzinfo=ZoneInfo("Europe/Berlin"))


@pytest.fixture
async def setup(hass: HomeAssistant, fake_mms, freezer):
    freezer.move_to(NOW)
    await hass.config.async_set_time_zone("Europe/Berlin")
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="105008-boerdekueche_100000",
        title="Test Kind",
        data={
            "mandant_id": "105008-boerdekueche",
            "username": "100000",
            "password": PASSWORD,
            "base_url": fake_mms.url,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _eid(hass, platform, key):
    return er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"105008-boerdekueche_100000_{key}")


async def test_config_flow(hass: HomeAssistant, fake_mms) -> None:
    with patch("custom_components.mms_essen.config_flow.DEFAULT_BASE_URL", fake_mms.url):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert result["type"] is FlowResultType.FORM
        bad = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"mandant_id": "105008-boerdekueche", "username": "100000", "password": "x"}
        )
        assert bad["errors"] == {"base": "invalid_auth"}
        ok = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"mandant_id": "105008-boerdekueche", "username": "100000", "password": PASSWORD},
        )
        assert ok["type"] is FlowResultType.CREATE_ENTRY
        assert ok["title"] == "Test Kind"
        assert ok["result"].unique_id == "105008-boerdekueche_100000"


async def test_entities(hass: HomeAssistant, setup) -> None:
    assert setup.state is ConfigEntryState.LOADED
    states = {
        s.entity_id: s for s in hass.states.async_all() if s.entity_id.split(".")[1].startswith("test_kind")
    }
    assert len(states) == 10
    # nothing ordered for today (17.12.) in the captured data
    assert hass.states.get(_eid(hass, "sensor", "ordered_today")).state == "-"
    assert hass.states.get(_eid(hass, "sensor", "next_ordered_day")).state == "2026-12-18"
    assert hass.states.get(_eid(hass, "sensor", "menu_today")).state.startswith("Pancakes")
    menu = hass.states.get(_eid(hass, "sensor", "menu_next_day"))
    assert menu.state.startswith("Backfischfilet")
    assert menu.attributes["allergens"] == ["Gluten (Weizen)", "Fisch", "Milch", "Haselnüsse"]
    assert menu.attributes["additives"] == ["mit Farbstoff"]
    # next changeable day for Vesper is 18.12. (deadline 07:30), not ordered yet
    vesper = hass.states.get(_eid(hass, "switch", "next_day_3"))
    assert vesper.state == "off"
    assert vesper.attributes["date"] == "2026-12-18"
    fr = hass.states.get(_eid(hass, "switch", "next_day_2"))
    assert fr.state == "on"
    cal = hass.states.get(_eid(hass, "calendar", "calendar"))
    assert cal is not None


async def test_switch_orders(hass: HomeAssistant, setup, fake_mms) -> None:
    eid = _eid(hass, "switch", "next_day_3")
    await hass.services.async_call("switch", "turn_on", {"entity_id": eid}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(eid).state == "on"
    assert any(c["command"] == "bestellungen/commit" for c in fake_mms.calls)


async def test_service_cancel_range(hass: HomeAssistant, setup, fake_mms) -> None:
    resp = await hass.services.async_call(
        DOMAIN,
        "cancel",
        {"start_date": "2027-01-11", "end_date": "2027-01-17", "menus": ["vesper"]},
        blocking=True,
        return_response=True,
    )
    assert [c["date"] for c in resp["changed"]] == [
        "2027-01-11",
        "2027-01-12",
        "2027-01-13",
        "2027-01-14",
        "2027-01-15",
    ]
    assert all(c["menu"] == "Vesper" and c["quantity"] == 0 for c in resp["changed"])
    resp = await hass.services.async_call(
        DOMAIN,
        "order",
        {"start_date": "2026-12-23", "end_date": "2026-12-23"},
        blocking=True,
        return_response=True,
    )
    assert resp["changed"] == [] and resp["skipped"][0]["reason"] == "closed"


async def test_service_deadline(hass: HomeAssistant, setup) -> None:
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "cancel", {"start_date": "2026-12-14"}, blocking=True, return_response=True
        )
    resp = await hass.services.async_call(
        DOMAIN, "cancel", {"start_date": "2026-12-14", "skip_late": True}, blocking=True, return_response=True
    )
    assert resp["changed"] == [] and len(resp["skipped"]) == 3


async def test_unknown_menu(hass: HomeAssistant, setup) -> None:
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "order",
            {"start_date": "2027-01-11", "menus": ["pizza"]},
            blocking=True,
            return_response=True,
        )
