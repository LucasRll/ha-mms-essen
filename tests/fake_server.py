"""A fake RCS-MMS proxy that replays data captured from the real web app."""

from __future__ import annotations

import copy
import json
from pathlib import Path

from aiohttp import web

FIXTURES = json.loads((Path(__file__).parent / "fixtures" / "har_replay.json").read_text())
PASSWORD = "secret"


class FakeMms:
    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.token_n = 0
        plan = FIXTURES["speiseplan_range"]["response"]["content"]
        orders = FIXTURES["bestellungen_range"]["response"]["content"]
        self.bid = next(iter(plan["kunden"]))
        self.plan = plan
        self.orders = copy.deepcopy(orders)
        self.reject_next_commit = False
        self.break_plan = False  # simulate an API change
        self.http_error = False  # simulate an outage

    def _token(self) -> str:
        self.token_n += 1
        return f"TOKEN{self.token_n}"

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_post("/login", self.login)
        app.router.add_post("/public", self.public)
        app.router.add_post("/call", self.call)
        return app

    async def login(self, request: web.Request) -> web.Response:
        body = await request.json()
        self.calls.append(body)
        if body["parameter"].get("passwd") != PASSWORD:
            return web.json_response({"code": 7003, "content": "Login fehlgeschlagen"})
        resp = copy.deepcopy(FIXTURES["login"])
        resp["token"] = self._token()
        return web.json_response(resp)

    async def public(self, request: web.Request) -> web.Response:
        body = await request.json()
        self.calls.append(body)
        return web.json_response(FIXTURES["zeitraum"]["response"])

    def _slice(self, tage: dict, von: str, bis: str) -> dict:
        return {d: v for d, v in tage.items() if von <= d <= bis}

    async def call(self, request: web.Request) -> web.Response:
        body = await request.json()
        self.calls.append(body)
        if self.http_error:
            return web.Response(status=502, text="Bad Gateway")
        if not str(body.get("token", "")).startswith("TOKEN"):
            return web.json_response({"code": 7004, "content": "Token ungültig"})
        p = body["parameter"]
        cmd = body["command"]
        if cmd == "speiseplan/kundeAPI_1_5_1":
            c = copy.deepcopy(self.plan)
            k = c["kunden"][self.bid]
            k["speisePlanTage"] = self._slice(k["speisePlanTage"], p["von"], p["bis"])
            content = c
            if self.break_plan:
                content = {"tage": c["kunden"]}  # renamed structure
        elif cmd == "bestellungen/getAPI_1_5":
            c = copy.deepcopy(self.orders)
            k = c["kunden"][self.bid]
            k["tage"] = self._slice(k["tage"], p["von"], p["bis"])
            k["von"], k["bis"] = p["von"], p["bis"]
            content = c
        elif cmd in ("bestellungen/validate", "bestellungen/commit"):
            change = json.loads(p["bestellaenderungen"])
            if cmd == "bestellungen/commit":
                if self.reject_next_commit:
                    self.reject_next_commit = False
                    for day in change["kunden"][self.bid]["tage"].values():
                        for m in day["bestellMenues"].values():
                            m["error"] = True
                    return web.json_response({"code": 7102, "content": change, "token": self._token()})
                for ds, day in change["kunden"][self.bid]["tage"].items():
                    for mid, m in day["bestellMenues"].items():
                        stored = self.orders["kunden"][self.bid]["tage"][ds]["bestellMenues"][mid]
                        stored["mengeAlt"] = stored["mengeNeu"] = m["mengeNeu"]
            content = change
        else:
            return web.json_response({"code": 7000, "content": "unknown"})
        return web.json_response({"code": 7102, "content": content, "token": self._token()})
