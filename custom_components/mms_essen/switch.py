"""Switches: order a menu for the next day that can still be changed."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .api import MmsError, MmsResponseError
from .coordinator import MmsConfigEntry, MmsCoordinator
from .entity import MmsEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MmsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    known: set[int] = set()

    @callback
    def _add_new() -> None:
        new = [g for g in coordinator.data.groups if g not in known]
        known.update(new)
        if new:
            async_add_entities(MmsNextDaySwitch(coordinator, g) for g in new)

    _add_new()
    entry.async_on_unload(coordinator.async_add_listener(_add_new))


class MmsNextDaySwitch(MmsEntity, SwitchEntity):
    """On = menu ordered for the next changeable delivery day."""

    _attr_translation_key = "next_day"

    def __init__(self, coordinator: MmsCoordinator, group: int) -> None:
        super().__init__(coordinator, f"next_day_{group}")
        self._group = group
        self._attr_translation_placeholders = {"menu": coordinator.data.groups[group]}

    def _target(self):
        return self.coordinator.data.next_changeable(self._group, dt_util.now())

    @property
    def available(self) -> bool:
        return super().available and self._target() is not None

    @property
    def is_on(self) -> bool | None:
        target = self._target()
        return target[1].ordered if target else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        target = self._target()
        if not target:
            return None
        day, menu = target
        return {
            "date": day.day.isoformat(),
            "menu": menu.clean_text,
            "price": menu.price,
            "allergens": menu.allergens,
            "ingredients": menu.ingredients,
            "additives": menu.additives,
            "order_deadline": menu.order_deadline.isoformat() if menu.order_deadline else None,
            "cancel_deadline": menu.cancel_deadline.isoformat() if menu.cancel_deadline else None,
        }

    async def _set(self, quantity: int) -> None:
        target = self._target()
        if not target:
            raise HomeAssistantError("No upcoming day can be changed")
        try:
            await self.coordinator.client.set_orders({target[0].day: {self._group: quantity}}, dt_util.now())
        except MmsResponseError as err:
            self.coordinator.report_api_error(err)
            raise HomeAssistantError(str(err)) from err
        except MmsError as err:
            raise HomeAssistantError(str(err)) from err
        finally:
            await self.coordinator.async_request_refresh()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(1)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(0)
