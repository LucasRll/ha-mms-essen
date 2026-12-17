"""Config flow."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import DEFAULT_BASE_URL, Account, MmsAuthError, MmsClient, MmsError
from .const import CONF_BASE_URL, CONF_MANDANT_ID, DEFAULT_MANDANT_ID, DOMAIN


class MmsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle setup."""

    VERSION = 1

    async def _try_login(self, data: Mapping[str, Any]) -> tuple[Account | None, str | None]:
        client = MmsClient(
            async_get_clientsession(self.hass),
            data[CONF_MANDANT_ID],
            data[CONF_USERNAME],
            data[CONF_PASSWORD],
            data.get(CONF_BASE_URL, DEFAULT_BASE_URL),
        )
        try:
            return await client.login(), None
        except MmsAuthError:
            return None, "invalid_auth"
        except MmsError:
            return None, "cannot_connect"

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input[CONF_MANDANT_ID] = user_input[CONF_MANDANT_ID].strip()
            user_input[CONF_USERNAME] = user_input[CONF_USERNAME].strip()
            account, error = await self._try_login(user_input)
            if account:
                await self.async_set_unique_id(f"{account.mandant_id}_{account.kunden_nr}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=account.participant, data=user_input)
            errors["base"] = error or "unknown"
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_MANDANT_ID,
                    default=(user_input or {}).get(CONF_MANDANT_ID, DEFAULT_MANDANT_ID),
                ): str,
                vol.Required(CONF_USERNAME, default=(user_input or {}).get(CONF_USERNAME, "")): str,
                vol.Required(CONF_PASSWORD): str,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**entry.data, CONF_PASSWORD: user_input[CONF_PASSWORD]}
            account, error = await self._try_login(data)
            if account:
                return self.async_update_reload_and_abort(entry, data=data)
            errors["base"] = error or "unknown"
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): str}),
            description_placeholders={"username": entry.data[CONF_USERNAME]},
            errors=errors,
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**entry.data, **user_input}
            account, error = await self._try_login(data)
            if account:
                await self.async_set_unique_id(f"{account.mandant_id}_{account.kunden_nr}")
                self._abort_if_unique_id_mismatch()
                return self.async_update_reload_and_abort(entry, data=data)
            errors["base"] = error or "unknown"
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_USERNAME, default=entry.data[CONF_USERNAME]): str,
                    vol.Required(CONF_PASSWORD): str,
                }
            ),
            errors=errors,
        )
