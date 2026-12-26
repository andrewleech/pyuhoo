"""Tests which use a local stand-in for the uHoo servers, so need no account."""

import asyncio

import pytest
from aiohttp import ClientSession, web

import pyuhoo.api
from pyuhoo import Client
from pyuhoo.errors import RequestError

SENSORS = ["co", "co2", "dust", "humidity", "no2", "ozone", "pressure", "temp", "voc"]


def latest(user_settings: dict, temp_scale_max: int) -> dict:
    data: dict = {name: {"value": i} for i, name in enumerate(SENSORS)}
    return {
        "devices": [
            {
                "calibration": None,
                "createdAt": "2020-01-01T00:00:00.000Z",
                "home": None,
                "latitude": None,
                "longitude": None,
                "macAddress": "000000000000",
                "name": "Test",
                "serialNumber": "abc",
                "server": 1,
                "ssid": "test",
                "status": 1,
                "threshold": {"temp": {"aMax": temp_scale_max}},
                "data": {**data, "serialNumber": "abc", "timestamp": 1600000000},
            }
        ],
        "userSettings": user_settings,
        "systemTime": 1600000001,
    }


def run_client(monkeypatch, response: dict, known_user: bool = True) -> Client:
    """Log in and fetch the latest data from a local server."""

    async def handler(request: web.Request) -> web.Response:
        if request.path in ("/user", "/verifyemail", "/login"):
            # like the app, send an empty bearer token before login
            assert request.headers["Authorization"].strip() == "Bearer"
        if request.path == "/user":
            return web.json_response({"uId": "u"})
        if request.path == "/verifyemail":
            if not known_user:
                return web.json_response(
                    {"message": "Invalid credentials."}, status=404
                )
            form = await request.post()
            return web.json_response({"code": "c", "id": form["clientId"]})
        if request.path == "/login":
            return web.json_response(
                {"deviceId": "d", "token": "t", "refreshToken": "bearer"}
            )
        assert request.path == "/v2/allconsumerdata"
        assert request.headers["Authorization"] == "Bearer bearer"
        return web.json_response(response)

    async def run() -> Client:
        app = web.Application()
        app.router.add_route("*", "/{path:.*}", handler)
        runner = web.AppRunner(app)
        await runner.setup()
        try:
            await web.TCPSite(runner, "127.0.0.1", 0).start()
            url = "http://127.0.0.1:{}".format(runner.addresses[0][1])
            monkeypatch.setattr(pyuhoo.api, "AUTH_URL_SCAFFOLD", url)
            monkeypatch.setattr(pyuhoo.api, "API_V2_URL_SCAFFOLD", url + "/v2")
            async with ClientSession() as websession:
                client = Client("user@example.com", "password", websession)
                await client.login()
                await client.get_latest_data()
                return client
        finally:
            await runner.cleanup()

    return asyncio.run(run())


@pytest.mark.parametrize(
    "user_settings,temp_scale_max,expected",
    [({}, 40, "c"), ({}, 104, "f"), ({"temp": "f"}, 40, "f")],
)
def test_latest_data(monkeypatch, user_settings, temp_scale_max, expected):
    client = run_client(monkeypatch, latest(user_settings, temp_scale_max))

    device = client.get_device("abc")
    assert device is not None
    assert [getattr(device, name) for name in SENSORS] == list(range(len(SENSORS)))
    assert device.timestamp == 1600000000
    assert client.user_settings_temp == expected


def test_error_includes_server_message(monkeypatch):
    with pytest.raises(RequestError, match="Invalid credentials"):
        run_client(monkeypatch, {}, known_user=False)
