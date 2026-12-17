"""Async client for the RCS-MMS "Mobiler MenüService" web ordering API.

The API was reverse engineered from the web app at bestellung-boerdekueche-md.de.
All requests are JSON POSTs to one of three endpoints of the proxy:

* ``/login``  – login, returns a JWT
* ``/public`` – unauthenticated calls
* ``/call``   – authenticated calls, body carries ``token``

Every authenticated response carries a fresh token (JWT lifetime ~6 minutes).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

import aiohttp

from .codes import additives, allergens, extract_codes, ingredients, strip_codes

_LOGGER = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://proxy.mms-rcs.de"
SUCCESS_CODES = {7101, 7102}
TOKEN_MAX_AGE = 240  # seconds; server-side session timeout is 365 s
REQUEST_TIMEOUT = 30

CMD_LOGIN = "kunde/LoginAPI_1_5_1"
CMD_ZEITRAUM = "speiseplan/zeitraum"
CMD_SPEISEPLAN = "speiseplan/kundeAPI_1_5_1"
CMD_BESTELLUNGEN = "bestellungen/getAPI_1_5"
CMD_VALIDATE = "bestellungen/validate"
CMD_COMMIT = "bestellungen/commit"


class MmsError(Exception):
    """Base error."""


class MmsConnectionError(MmsError):
    """Server not reachable or invalid response."""


class MmsAuthError(MmsError):
    """Login failed."""


class MmsApiError(MmsError):
    """API returned an error code."""

    def __init__(self, message: str, code: Any = None, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.data = data


class MmsResponseError(MmsError):
    """The server answered with data this client does not understand (API changed?)."""


class MmsDeadlineError(MmsError):
    """An order or cancellation was requested after the deadline."""

    def __init__(self, message: str, items: list[str]) -> None:
        super().__init__(message)
        self.items = items


def clean_menu_text(text: str | None) -> str:
    """Remove [br] markers and allergen/additive codes like ``(a1,c,g``."""
    if not text:
        return ""
    text = strip_codes(text)
    text = text.replace("[br]", " ")
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s+([,.])", r"\1", text)
    return text.strip()


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None


@dataclass
class Account:
    """Data returned on login."""

    mandant_id: str
    kunden_nr: str
    besteller_id: str
    participant: str
    facility: str
    group: str
    closures: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class Menu:
    """One orderable menu on one day."""

    menu_id: int
    text_id: str
    group: int
    name: str
    short_name: str
    text: str
    price: float | None
    order_deadline: datetime | None
    cancel_deadline: datetime | None
    locked: bool
    quantity: int = 0

    @property
    def ordered(self) -> bool:
        return self.quantity > 0

    @property
    def clean_text(self) -> str:
        return clean_menu_text(self.text)

    @property
    def codes(self) -> list[str]:
        return extract_codes(self.text)

    @property
    def allergens(self) -> list[str]:
        return allergens(self.codes)

    @property
    def ingredients(self) -> list[str]:
        return ingredients(self.codes)

    @property
    def additives(self) -> list[str]:
        return additives(self.codes)

    def can_order(self, now: datetime) -> bool:
        return not self.locked and (self.order_deadline is None or now < self.order_deadline)

    def can_cancel(self, now: datetime) -> bool:
        return not self.locked and (self.cancel_deadline is None or now < self.cancel_deadline)


@dataclass
class Day:
    """A day of the menu plan with the customer's orders."""

    day: date
    holiday: bool
    closure: dict[str, Any] | None
    menus: dict[int, Menu] = field(default_factory=dict)  # key: menu group

    @property
    def closed(self) -> bool:
        return self.holiday or bool(self.closure)

    @property
    def ordered_menus(self) -> list[Menu]:
        return [m for m in sorted(self.menus.values(), key=lambda m: m.group) if m.ordered]


class MmsClient:
    """Client for one customer account."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        mandant_id: str,
        username: str,
        password: str,
        base_url: str = DEFAULT_BASE_URL,
    ) -> None:
        self._session = session
        self._mandant_id = mandant_id
        self._username = username
        self._password = password
        self._base_url = base_url.rstrip("/")
        self._token: str | None = None
        self._token_time = 0.0
        self._lock = asyncio.Lock()
        self.account: Account | None = None
        # last response per command, for diagnostics
        self.last_responses: dict[str, Any] = {}

    # ------------------------------------------------------------------ http
    async def _post(self, endpoint: str, command: str, parameter: dict[str, Any]) -> Any:
        body: dict[str, Any] = {"command": command, "client": "web", "parameter": parameter}
        if endpoint == "call":
            body["token"] = self._token
        try:
            async with self._session.post(
                f"{self._base_url}/{endpoint}",
                json=body,
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
            ) as resp:
                if resp.status in (401, 403):
                    raise MmsAuthError(f"HTTP {resp.status}")
                if resp.status >= 400:
                    raise MmsConnectionError(f"HTTP {resp.status} for {command}")
                data = await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, json.JSONDecodeError) as err:
            raise MmsConnectionError(f"{command}: {err}") from err
        if not isinstance(data, dict):
            raise MmsResponseError(f"Unexpected response for {command}")
        self.last_responses[command] = {k: v for k, v in data.items() if k != "token"}
        if data.get("token"):
            self._token = data["token"]
            self._token_time = time.monotonic()
        code = data.get("code")
        if code not in SUCCESS_CODES:
            msg = data.get("message") or data.get("msg") or data.get("content") or ""
            if endpoint == "login":
                raise MmsAuthError(f"Login failed (code {code}) {msg}".strip())
            raise MmsApiError(f"{command} failed (code {code}) {msg}".strip(), code, data)
        return data.get("content")

    async def login(self) -> Account:
        """Log in and store the token. Raises MmsAuthError on bad credentials."""
        content = await self._post(
            "login",
            CMD_LOGIN,
            {
                "mandantId": self._mandant_id,
                "login": self._username,
                "passwd": self._password,
                "lang": "de",
            },
        )
        if not self._token or not isinstance(content, dict):
            raise MmsAuthError("Login returned no token")
        if not content.get("bestellerId"):
            raise MmsResponseError("Login response has no bestellerId")
        participant = content.get("essensteilnehmer") or {}
        facility = content.get("einrichtung") or {}
        self.account = Account(
            mandant_id=self._mandant_id,
            kunden_nr=str(content.get("kundenNr") or self._username),
            besteller_id=content["bestellerId"],
            participant=" ".join(
                p for p in (participant.get("vorname"), participant.get("name")) if p
            ).strip()
            or str(content.get("kundenNr") or self._username),
            facility=facility.get("nameEinrichtung") or "",
            group=facility.get("nameGruppe") or "",
            closures=content.get("zustellPausen") or [],
        )
        return self.account

    async def _ensure_login(self) -> None:
        if self._token is None or self.account is None or time.monotonic() - self._token_time > TOKEN_MAX_AGE:
            await self.login()

    async def _call(self, command: str, parameter: dict[str, Any]) -> Any:
        await self._ensure_login()
        params = {"mandantId": self._mandant_id, **parameter}
        try:
            return await self._post("call", command, params)
        except (MmsAuthError, MmsApiError) as err:
            _LOGGER.debug("Call %s failed (%s), retrying after fresh login", command, err)
            await self.login()
            return await self._post("call", command, params)

    # ------------------------------------------------------------- read data
    async def get_plan_period(self) -> tuple[date, date]:
        """Date range for which a menu plan exists."""
        content = await self._post("public", CMD_ZEITRAUM, {"mandantId": self._mandant_id})
        return date.fromisoformat(content["von"]), date.fromisoformat(content["bis"])

    async def _raw_plan(self, start: date, end: date) -> dict[str, Any]:
        assert self.account
        return await self._call(
            CMD_SPEISEPLAN,
            {
                "bestellerId[0]": self.account.besteller_id,
                "von": start.isoformat(),
                "bis": end.isoformat(),
            },
        )

    async def _raw_orders(self, start: date, end: date) -> dict[str, Any]:
        assert self.account
        return await self._call(
            CMD_BESTELLUNGEN,
            {
                "bestellerId[0]": self.account.besteller_id,
                "von": start.isoformat(),
                "bis": end.isoformat(),
            },
        )

    async def get_days(self, start: date, end: date) -> dict[date, Day]:
        """Menu plan and current orders for a date range."""
        async with self._lock:
            await self._ensure_login()
            plan = await self._raw_plan(start, end)
            orders = await self._raw_orders(start, end)
        return self._merge(plan, orders)

    def _merge(self, plan: Any, orders: Any) -> dict[date, Day]:
        try:
            return self._merge_raw(plan, orders)
        except (KeyError, TypeError, ValueError, AttributeError) as err:
            raise MmsResponseError(f"Cannot parse menu plan/orders: {err!r}") from err

    def _merge_raw(self, plan: dict[str, Any], orders: dict[str, Any]) -> dict[date, Day]:
        assert self.account
        if "kunden" not in plan or "kunden" not in orders:
            raise KeyError("kunden")
        bid = self.account.besteller_id
        texts = plan.get("menuetexte") or {}
        plan_days = ((plan.get("kunden") or {}).get(bid) or {}).get("speisePlanTage") or {}
        order_days = ((orders.get("kunden") or {}).get(bid) or {}).get("tage") or {}
        days: dict[date, Day] = {}
        for ds, pday in plan_days.items():
            d = date.fromisoformat(ds)
            closure = pday.get("zustellPause") or None
            day = Day(day=d, holiday=bool(pday.get("feiertag")), closure=closure if closure else None)
            ordered = (order_days.get(ds) or {}).get("bestellMenues") or {}
            for mid, tm in (pday.get("tagesMenues") or {}).items():
                tid = tm.get("menueTextId")
                mt = texts.get(tid) or {}
                group = int(mt.get("menueGruppe") or mt.get("menueNr") or mid)
                om = ordered.get(str(mid)) or {}
                day.menus[group] = Menu(
                    menu_id=int(mid),
                    text_id=tid,
                    group=group,
                    name=tm.get("bezeichnung") or mt.get("bezeichnung") or str(mid),
                    short_name=tm.get("kurzBez") or mt.get("kurzBez") or "",
                    text=mt.get("menueText") or tm.get("bezeichnung") or "",
                    price=(tm.get("preis") or {}).get("betrag"),
                    order_deadline=_parse_dt(tm.get("bestellschluss")),
                    cancel_deadline=_parse_dt(tm.get("abbestellschluss")),
                    locked=bool(mt.get("gesperrt")),
                    quantity=int(om.get("mengeAlt") or 0),
                )
            days[d] = day
        return days

    # ------------------------------------------------------------ write data
    async def set_orders(
        self,
        changes: dict[date, dict[int, int]],
        now: datetime,
    ) -> dict[str, Any]:
        """Set order quantities.

        ``changes`` maps a date to ``{menu_group: quantity}``. Only differing
        quantities are sent. Deadlines are checked before anything is sent.
        Returns a summary of what was changed.
        """
        changes = {d: c for d, c in changes.items() if c}
        if not changes:
            return {"changed": [], "unchanged": []}
        start, end = min(changes), max(changes)
        async with self._lock:
            await self._ensure_login()
            assert self.account
            bid = self.account.besteller_id
            plan = await self._raw_plan(start, end)
            raw = await self._raw_orders(start, end)
            days = self._merge(plan, raw)
            kunde = (raw.get("kunden") or {}).get(bid)
            if not kunde:
                raise MmsResponseError("No order data returned for customer")

            # start from "no change" for every menu in the range
            for raw_day in (kunde.get("tage") or {}).values():
                for raw_menu in (raw_day.get("bestellMenues") or {}).values():
                    raw_menu["mengeNeu"] = raw_menu.get("mengeAlt", 0)

            changed: list[dict[str, Any]] = []
            unchanged: list[dict[str, Any]] = []
            late: list[str] = []
            for d, wanted in sorted(changes.items()):
                day = days.get(d)
                raw_day = (kunde.get("tage") or {}).get(d.isoformat())
                for group, qty in wanted.items():
                    menu = day.menus.get(group) if day else None
                    if menu is None or raw_day is None:
                        raise MmsApiError(f"No menu group {group} on {d.isoformat()}")
                    item = {"date": d.isoformat(), "group": group, "menu": menu.name, "quantity": qty}
                    if qty == menu.quantity:
                        unchanged.append(item)
                        continue
                    if qty > menu.quantity and not menu.can_order(now):
                        late.append(f"{d.isoformat()} {menu.name} (Bestellschluss {menu.order_deadline})")
                        continue
                    if qty < menu.quantity and not menu.can_cancel(now):
                        late.append(f"{d.isoformat()} {menu.name} (Abbestellschluss {menu.cancel_deadline})")
                        continue
                    raw_menu = (raw_day.get("bestellMenues") or {}).get(str(menu.menu_id))
                    if raw_menu is None:
                        raise MmsApiError(f"Menu {menu.menu_id} missing in orders for {d.isoformat()}")
                    raw_menu["mengeNeu"] = qty
                    changed.append({**item, "previous": menu.quantity})
            if late:
                raise MmsDeadlineError("Deadline passed: " + "; ".join(late), late)
            if not changed:
                return {"changed": [], "unchanged": unchanged}

            payload = {
                "bestellerId": bid,
                "bestellaenderungen": json.dumps(
                    {"kunden": {bid: kunde}, "menuetexte": raw.get("menuetexte") or {}},
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            }
            validated = await self._call(CMD_VALIDATE, payload)
            self._raise_on_order_errors(validated, bid, "validate")
            committed = await self._call(CMD_COMMIT, payload)
            self._raise_on_order_errors(committed, bid, "commit")

            # verify
            after = self._merge(plan, await self._raw_orders(start, end))
        failed = [
            c
            for c in changed
            if after[date.fromisoformat(c["date"])].menus[c["group"]].quantity != c["quantity"]
        ]
        if failed:
            raise MmsResponseError(f"Server did not apply all changes: {failed}")
        total = ((committed.get("kunden") or {}).get(bid) or {}).get("gesamtPreis") or {}
        return {"changed": changed, "unchanged": unchanged, "total": total.get("betrag")}

    @staticmethod
    def _raise_on_order_errors(content: Any, bid: str, step: str) -> None:
        if not isinstance(content, dict):
            raise MmsApiError(f"Unexpected {step} response")
        kunde = (content.get("kunden") or {}).get(bid) or {}
        errors: list[str] = []
        if kunde.get("error"):
            errors.append(str(kunde.get("errorMsg") or kunde.get("error")))
        for ds, day in (kunde.get("tage") or {}).items():
            for mid, menu in (day.get("bestellMenues") or {}).items():
                if menu.get("error"):
                    errors.append(f"{ds} menu {mid}: {menu.get('errorMsg') or menu.get('error')}")
        if errors:
            raise MmsApiError(f"Order {step} rejected: " + "; ".join(errors), data=content)


def date_range(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]
