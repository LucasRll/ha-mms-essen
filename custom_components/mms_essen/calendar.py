"""Calendar with ordered meals and closure periods."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .api import Menu
from .coordinator import MmsConfigEntry, MmsCoordinator
from .entity import MmsEntity


def _describe(menu: Menu) -> str:
    lines = [f"{menu.name}: {menu.clean_text}" if menu.clean_text != menu.name else menu.name]
    if menu.allergens:
        lines.append("Allergene: " + ", ".join(menu.allergens))
    if menu.ingredients:
        lines.append("Inhaltsstoffe: " + ", ".join(menu.ingredients))
    if menu.additives:
        lines.append("Zusatzstoffe: " + ", ".join(menu.additives))
    return "\n".join(lines)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MmsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([MmsCalendar(entry.runtime_data)])


class MmsCalendar(MmsEntity, CalendarEntity):
    _attr_translation_key = "meals"

    def __init__(self, coordinator: MmsCoordinator) -> None:
        super().__init__(coordinator, "calendar")

    def _events(self) -> list[CalendarEvent]:
        events: list[CalendarEvent] = []
        closures: dict[tuple[str, str], str] = {}
        for d in sorted(self.coordinator.data.days):
            day = self.coordinator.data.days[d]
            if day.closure:
                key = (day.closure.get("von", d.isoformat()), day.closure.get("bis", d.isoformat()))
                closures[key] = day.closure.get("info") or "Zustellpause"
                continue
            menus = day.ordered_menus
            if not menus:
                continue
            events.append(
                CalendarEvent(
                    start=d,
                    end=d + timedelta(days=1),
                    summary="Essen: " + ", ".join(m.name for m in menus),
                    description="\n\n".join(_describe(m) for m in menus),
                    uid=f"{self.unique_id}_{d.isoformat()}",
                )
            )
        for (start, end), info in closures.items():
            events.append(
                CalendarEvent(
                    start=date.fromisoformat(start),
                    end=date.fromisoformat(end) + timedelta(days=1),
                    summary=info,
                    uid=f"{self.unique_id}_closure_{start}",
                )
            )
        return sorted(events, key=lambda e: e.start)

    @property
    def event(self) -> CalendarEvent | None:
        today = dt_util.now().date()
        for ev in self._events():
            if ev.end > today:
                return ev
        return None

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        s, e = start_date.date(), end_date.date()
        return [ev for ev in self._events() if ev.end > s and ev.start <= e]
