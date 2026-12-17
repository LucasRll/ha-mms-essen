"""Tests for the API client against replayed data."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone

import aiohttp
import pytest
from aiohttp.test_utils import TestServer

from custom_components.mms_essen.api import (
    MmsApiError,
    MmsAuthError,
    MmsClient,
    MmsDeadlineError,
    clean_menu_text,
)

from .fake_server import FIXTURES, PASSWORD, FakeMms

MANDANT = "105008-boerdekueche"
NOW = datetime(2026, 12, 17, 11, 0, tzinfo=timezone.utc)


@pytest.fixture
async def env():
    fake = FakeMms()
    server = TestServer(fake.app(), host="127.0.0.1")
    await server.start_server()
    session = aiohttp.ClientSession()
    client = MmsClient(session, MANDANT, "100000", PASSWORD, str(server.make_url("")))
    yield fake, client
    await session.close()
    await server.close()


def test_clean_menu_text() -> None:
    assert (
        clean_menu_text(
            "Backfischfilet(a1,d (Alaska-Seelachs im Backteig)[br]mit Zitronen-Butter-Soße(a1,g "
            "[br]und selbstgemachtem Kartoffelpüree(g, [br]dazu Nachtisch(3,g,h2 "
        )
        == "Backfischfilet (Alaska-Seelachs im Backteig) mit Zitronen-Butter-Soße und "
        "selbstgemachtem Kartoffelpüree dazu Nachtisch"
    )
    assert clean_menu_text('Pancakes "American Style"(a1,c,g [br]mit Kompott') == (
        'Pancakes "American Style" mit Kompott'
    )
    assert clean_menu_text("Geflügelklopse(a1 [br]mit Soße(a1,g und Kartoffeln [br]dazu Rote Bete(5 ") == (
        "Geflügelklopse mit Soße und Kartoffeln dazu Rote Bete"
    )


async def test_login_and_days(env) -> None:
    fake, client = env
    acc = await client.login()
    assert acc.participant == "Test Kind"
    assert acc.besteller_id == fake.bid
    days = await client.get_days(date(2026, 12, 14), date(2026, 12, 20))
    assert len(days) == 5
    d18 = days[date(2026, 12, 18)]
    assert {m.name for m in d18.menus.values()} == {"Frühstück", "Vesper", "variables Menü"}
    assert d18.menus[2].name == "Frühstück" and d18.menus[2].price == 1.1
    assert d18.menus[1].name == "variables Menü"
    assert d18.menus[2].ordered  # ordered in the captured session
    assert not d18.menus[3].ordered
    assert days[date(2026, 12, 14)].menus[1].ordered
    assert d18.menus[1].order_deadline.isoformat() == "2026-12-18T07:30:00+01:00"
    assert not d18.closed


async def test_closure(env) -> None:
    _, client = env
    days = await client.get_days(date(2026, 12, 23), date(2026, 12, 23))
    assert days[date(2026, 12, 23)].closed
    assert days[date(2026, 12, 23)].closure["info"] == "Kita geschlossen"


async def test_bad_login(env) -> None:
    _, client = env
    client._password = "wrong"  # noqa: SLF001
    with pytest.raises(MmsAuthError):
        await client.login()


async def test_order_payload_matches_web_app(env) -> None:
    fake, client = env
    result = await client.set_orders({date(2026, 12, 18): {3: 1}}, NOW)
    assert result["changed"] == [
        {"date": "2026-12-18", "group": 3, "menu": "Vesper", "quantity": 1, "previous": 0}
    ]
    commit = next(c for c in fake.calls if c["command"] == "bestellungen/commit")
    sent = json.loads(commit["parameter"]["bestellaenderungen"])
    web = FIXTURES["commit_order"]["request"]["bestellaenderungen"]
    # same structure as the web app's request
    assert set(sent) == set(web)
    sk = sent["kunden"][fake.bid]
    wk = web["kunden"][fake.bid]
    assert set(sk) == set(wk)
    sm = sk["tage"]["2026-12-18"]["bestellMenues"]
    wm = wk["tage"]["2026-12-18"]["bestellMenues"]
    assert set(sm) == set(wm)
    assert all(set(sm[k]) == set(wm[k]) for k in sm)
    assert {k: (v["mengeAlt"], v["mengeNeu"]) for k, v in sm.items()} == {
        "12": (0, 0),
        "19": (1, 1),
        "20": (0, 1),
    }
    assert commit["parameter"]["bestellerId"] == fake.bid
    assert commit["parameter"]["mandantId"] == MANDANT
    # validate is called before commit with the same payload
    cmds = [c["command"] for c in fake.calls]
    assert cmds.index("bestellungen/validate") < cmds.index("bestellungen/commit")
    days = await client.get_days(date(2026, 12, 18), date(2026, 12, 18))
    assert days[date(2026, 12, 18)].menus[3].ordered


async def test_cancel_keeps_other_menus(env) -> None:
    fake, client = env
    # 2027-01-07: all three ordered; cancel only Vesper (group 3)
    await client.set_orders({date(2027, 1, 7): {3: 0}}, NOW)
    commit = next(c for c in fake.calls if c["command"] == "bestellungen/commit")
    sent = json.loads(commit["parameter"]["bestellaenderungen"])
    menus = sent["kunden"][fake.bid]["tage"]["2027-01-07"]["bestellMenues"]
    assert {k: (v["mengeAlt"], v["mengeNeu"]) for k, v in menus.items()} == {
        "11": (1, 1),
        "19": (1, 1),
        "20": (1, 0),
    }
    days = await client.get_days(date(2027, 1, 7), date(2027, 1, 7))
    assert [m.name for m in days[date(2027, 1, 7)].ordered_menus] == ["variables Menü", "Frühstück"]


async def test_deadline(env) -> None:
    fake, client = env
    with pytest.raises(MmsDeadlineError):
        await client.set_orders({date(2026, 12, 14): {1: 0}}, NOW)
    assert not any(c["command"] == "bestellungen/commit" for c in fake.calls)


async def test_no_change(env) -> None:
    fake, client = env
    result = await client.set_orders({date(2026, 12, 14): {1: 1}}, NOW)
    assert result["changed"] == []
    assert not any(c["command"] == "bestellungen/validate" for c in fake.calls)


async def test_rejected_commit(env) -> None:
    fake, client = env
    fake.reject_next_commit = True
    with pytest.raises(MmsApiError):
        await client.set_orders({date(2026, 12, 18): {3: 1}}, NOW)


async def test_token_relogin(env) -> None:
    fake, client = env
    await client.login()
    client._token = "expired"  # noqa: SLF001
    days = await client.get_days(date(2026, 12, 18), date(2026, 12, 18))
    assert days
    assert sum(1 for c in fake.calls if c["command"] == "kunde/LoginAPI_1_5_1") == 2
