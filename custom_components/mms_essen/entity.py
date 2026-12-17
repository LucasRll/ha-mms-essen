"""Base entity."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import MmsCoordinator


class MmsEntity(CoordinatorEntity[MmsCoordinator]):
    """Entity bound to one meal participant (customer account)."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: MmsCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        account = coordinator.client.account
        self._attr_unique_id = f"{entry.unique_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.unique_id or entry.entry_id)},
            name=account.participant if account else entry.title,
            manufacturer="RCS-MMS",
            model=" / ".join(p for p in (account.facility, account.group) if p) if account else None,
            entry_type=DeviceEntryType.SERVICE,
        )
