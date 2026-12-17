"""Sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .api import Day, Menu
from .coordinator import MmsConfigEntry, MmsCoordinator, MmsData
from .entity import MmsEntity


def _day_attrs(day: Day | None) -> dict[str, Any]:
    if day is None:
        return {}
    return {
        "date": day.day.isoformat(),
        "closed": day.closed,
        "closure": (day.closure or {}).get("info") if day.closure else None,
        "menus": [
            {
                "name": m.name,
                "menu": m.clean_text,
                "price": m.price,
                "ordered": m.ordered,
                "allergens": m.allergens,
                "ingredients": m.ingredients,
                "additives": m.additives,
            }
            for m in sorted(day.menus.values(), key=lambda m: m.group)
        ],
    }


def _main_menu(day: Day | None) -> Menu | None:
    """The 'real' meal of a day (the one with a description)."""
    if day is None or day.closed:
        return None
    for menu in sorted(day.menus.values(), key=lambda m: m.group):
        if menu.clean_text and menu.clean_text != menu.name:
            return menu
    return None


def _main_menu_text(day: Day | None) -> str | None:
    menu = _main_menu(day)
    return menu.clean_text[:255] if menu else None


def _menu_day_attrs(day: Day | None) -> dict[str, Any]:
    """Day attributes plus allergens/ingredients/additives of the main meal."""
    attrs = _day_attrs(day)
    menu = _main_menu(day)
    if menu:
        attrs = {
            "allergens": menu.allergens,
            "ingredients": menu.ingredients,
            "additives": menu.additives,
            **attrs,
        }
    return attrs


def _ordered_names(day: Day | None) -> str | None:
    if day is None:
        return None
    names = [m.name for m in day.ordered_menus]
    return ", ".join(names) if names else "-"


def _next_deadline(data: MmsData, now: datetime) -> datetime | None:
    deadlines = [
        dl
        for day in data.days.values()
        if not day.closed
        for m in day.menus.values()
        for dl in (m.order_deadline, m.cancel_deadline)
        if dl and dl > now
    ]
    return min(deadlines) if deadlines else None


def _upcoming_total(data: MmsData, today: date) -> float:
    return round(
        sum(
            (m.price or 0) * m.quantity
            for d, day in data.days.items()
            if d >= today and not day.closed
            for m in day.menus.values()
        ),
        2,
    )


@dataclass(frozen=True, kw_only=True)
class MmsSensorDescription(SensorEntityDescription):
    value_fn: Callable[[MmsData], Any]
    attr_fn: Callable[[MmsData], dict[str, Any]] = lambda _: {}


def _today() -> date:
    return dt_util.now().date()


SENSORS: tuple[MmsSensorDescription, ...] = (
    MmsSensorDescription(
        key="ordered_today",
        translation_key="ordered_today",
        icon="mdi:food-fork-drink",
        value_fn=lambda d: _ordered_names(d.days.get(_today())),
        attr_fn=lambda d: _day_attrs(d.days.get(_today())),
    ),
    MmsSensorDescription(
        key="menu_today",
        translation_key="menu_today",
        icon="mdi:silverware-variant",
        value_fn=lambda d: _main_menu_text(d.days.get(_today())),
        attr_fn=lambda d: _menu_day_attrs(d.days.get(_today())),
    ),
    MmsSensorDescription(
        key="menu_next_day",
        translation_key="menu_next_day",
        icon="mdi:silverware-variant",
        value_fn=lambda d: _main_menu_text(d.next_plan_day(_today())),
        attr_fn=lambda d: _menu_day_attrs(d.next_plan_day(_today())),
    ),
    MmsSensorDescription(
        key="next_ordered_day",
        translation_key="next_ordered_day",
        device_class=SensorDeviceClass.DATE,
        value_fn=lambda d: day.day if (day := d.next_ordered_day(_today())) else None,
        attr_fn=lambda d: _day_attrs(d.next_ordered_day(_today())),
    ),
    MmsSensorDescription(
        key="next_deadline",
        translation_key="next_deadline",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda d: _next_deadline(d, dt_util.now()),
    ),
    MmsSensorDescription(
        key="upcoming_total",
        translation_key="upcoming_total",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement="EUR",
        suggested_display_precision=2,
        value_fn=lambda d: _upcoming_total(d, _today()),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MmsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(MmsSensor(coordinator, desc) for desc in SENSORS)


class MmsSensor(MmsEntity, SensorEntity):
    entity_description: MmsSensorDescription

    def __init__(self, coordinator: MmsCoordinator, description: MmsSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        return self.entity_description.attr_fn(self.coordinator.data) or None
