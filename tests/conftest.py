"""Shared fixtures."""

from __future__ import annotations

import pytest
from aiohttp.test_utils import TestServer

from .fake_server import FakeMms


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def _allow_local_socket(socket_enabled):
    """The fake MMS proxy runs on 127.0.0.1."""
    yield


@pytest.fixture
async def fake_mms():
    fake = FakeMms()
    server = TestServer(fake.app(), host="127.0.0.1")
    await server.start_server()
    fake.url = str(server.make_url("")).rstrip("/")
    yield fake
    await server.close()
