"""Data update coordinator."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    Day,
    Menu,
    MmsApiError,
    MmsAuthError,
    MmsClient,
    MmsConnectionError,
    MmsError,
    MmsResponseError,
)
from .const import (
    DOMAIN,
    ISSUE_API_CHANGED,
    ISSUE_TRACKER_URL,
    ISSUE_UNREACHABLE,
    UNREACHABLE_ISSUE_AFTER,
    UPDATE_INTERVAL,
    WINDOW_DAYS,
)

_LOGGER = logging.getLogger(__name__)

type MmsConfigEntry = ConfigEntry[MmsCoordinator]


@dataclass
class MmsData:
    """Snapshot of plan and orders."""

    days: dict[date, Day]
    groups: dict[int, str]  # menu group -> display name

    def next_changeable(self, group: int, now: datetime) -> tuple[Day, Menu] | None:
        """First upcoming day on which this menu can still be ordered and cancelled."""
        for d in sorted(self.days):
            day = self.days[d]
            if d < now.date() or day.closed:
                continue
            menu = day.menus.get(group)
            if menu and menu.can_order(now) and menu.can_cancel(now):
                return day, menu
        return None

    def next_ordered_day(self, today: date) -> Day | None:
        for d in sorted(self.days):
            if d >= today and self.days[d].ordered_menus and not self.days[d].closed:
                return self.days[d]
        return None

    def next_plan_day(self, after: date) -> Day | None:
        for d in sorted(self.days):
            if d > after and not self.days[d].closed and self.days[d].menus:
                return self.days[d]
        return None


class MmsCoordinator(DataUpdateCoordinator[MmsData]):
    """Fetches the menu plan and orders for the coming weeks."""

    config_entry: MmsConfigEntry

    def __init__(self, hass: HomeAssistant, entry: MmsConfigEntry, client: MmsClient) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.client = client
        self.failed_updates = 0

    # ------------------------------------------------------------- repairs
    def _issue_id(self, issue: str) -> str:
        return f"{issue}_{self.config_entry.entry_id}"

    def report_api_error(self, err: MmsError) -> None:
        """Raise a repair issue: the API answered in an unexpected way."""
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            self._issue_id(ISSUE_API_CHANGED),
            is_fixable=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key=ISSUE_API_CHANGED,
            translation_placeholders={
                "title": self.config_entry.title,
                "error": str(err)[:300],
                "url": ISSUE_TRACKER_URL,
            },
            learn_more_url=ISSUE_TRACKER_URL,
        )

    def _report_unreachable(self, err: MmsError) -> None:
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            self._issue_id(ISSUE_UNREACHABLE),
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_UNREACHABLE,
            translation_placeholders={
                "title": self.config_entry.title,
                "count": str(self.failed_updates),
                "error": str(err)[:300],
            },
        )

    def clear_issues(self) -> None:
        for issue in (ISSUE_API_CHANGED, ISSUE_UNREACHABLE):
            ir.async_delete_issue(self.hass, DOMAIN, self._issue_id(issue))

    async def _async_update_data(self) -> MmsData:
        today = dt_util.now().date()
        # include the current week so the calendar shows past days too
        start = today - timedelta(days=today.weekday())
        try:
            days = await self.client.get_days(start, today + timedelta(days=WINDOW_DAYS))
        except MmsAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (MmsResponseError, MmsApiError) as err:
            self.failed_updates += 1
            self.report_api_error(err)
            raise UpdateFailed(str(err)) from err
        except MmsConnectionError as err:
            self.failed_updates += 1
            if self.failed_updates >= UNREACHABLE_ISSUE_AFTER:
                self._report_unreachable(err)
            raise UpdateFailed(str(err)) from err
        except MmsError as err:
            self.failed_updates += 1
            raise UpdateFailed(str(err)) from err
        self.failed_updates = 0
        self.clear_issues()
        groups: dict[int, str] = dict(self.data.groups) if self.data else {}
        for day in days.values():
            for group, menu in day.menus.items():
                groups.setdefault(group, menu.name)
        return MmsData(days=days, groups=dict(sorted(groups.items())))
