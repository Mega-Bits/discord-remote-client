"""Tests for the HTTP API and the WebSocket tunnel, against a fake guacd."""

import asyncio
import logging
import unittest
from pathlib import Path
from typing import List, Optional

from aiohttp import WSMsgType
from aiohttp.test_utils import AioHTTPTestCase

from gateway.app import SESSION_COOKIE, LoginThrottle, SessionStore, create_app
from gateway.config import Config
from gateway.protocol import InstructionStream, encode, parse

# The gateway logs every rejected login and tunnel; keep the test output readable.
logging.getLogger("gateway").setLevel(logging.CRITICAL)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
ARGS = [
    "VERSION_1_5_0", "hostname", "port", "username", "password", "width", "height",
    "dpi", "security", "ignore-cert", "color-depth", "resize-method", "server-layout",
]


class FakeGuacd:
    """Speaks just enough of the guacd side of the Guacamole protocol."""

    def __init__(self, error: Optional[tuple] = None) -> None:
        self.error = error
        self.handshake: List[list] = []
        self.received: List[list] = []
        self.connected = asyncio.Event()
        self.server: Optional[asyncio.base_events.Server] = None
        self.port = 0

    async def start(self) -> None:
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        if self.server:
            self.server.close()
            await self.server.wait_closed()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        stream = InstructionStream()
        pending: list = []

        async def read():
            while not pending:
                data = await reader.read(65536)
                if not data:
                    raise ConnectionError
                pending.extend(parse(stream.feed(data.decode())))
            return pending.pop(0)

        try:
            select = await read()
            self.handshake.append([select.opcode, *select.args])
            if self.error:
                writer.write(encode("error", *self.error).encode())
                await writer.drain()
                return
            writer.write(encode("args", *ARGS).encode())
            await writer.drain()
            while True:
                instruction = await read()
                self.handshake.append([instruction.opcode, *instruction.args])
                if instruction.opcode == "connect":
                    break
            writer.write((encode("ready", "$connection-1") + encode("size", 0, 1280, 720) + encode("sync", 1)).encode())
            await writer.drain()
            self.connected.set()
            while True:
                instruction = await read()
                self.received.append([instruction.opcode, *instruction.args])
                if instruction.opcode == "disconnect":
                    return
        except ConnectionError:
            pass
        finally:
            writer.close()


def make_config(guacd_port: int, **overrides) -> Config:
    values = dict(
        web_password="web-secret",
        rdp_password="rdp-secret",
        guacd_port=guacd_port,
        static_dir=STATIC_DIR,
        allowed_origins=frozenset({"https://discord.example.com"}),
    )
    values.update(overrides)
    return Config(**values)


class GatewayTestCase(AioHTTPTestCase):
    guacd_error: Optional[tuple] = None

    async def asyncSetUp(self) -> None:
        self.guacd = FakeGuacd(self.guacd_error)
        await self.guacd.start()
        await super().asyncSetUp()

    async def asyncTearDown(self) -> None:
        await super().asyncTearDown()
        await self.guacd.stop()

    async def get_application(self):
        return create_app(make_config(self.guacd.port), login_delay=0)

    async def login(self, password: str = "web-secret"):
        return await self.client.post("/api/login", json={"password": password})


class HttpTests(GatewayTestCase):
    async def test_index_has_security_headers(self):
        response = await self.client.get("/")
        self.assertEqual(response.status, 200)
        self.assertIn("text/html", response.headers["Content-Type"])
        csp = response.headers["Content-Security-Policy"]
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("script-src 'self'", csp)
        self.assertIn("wss://discord.example.com", csp)
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        self.assertEqual(response.headers["Server"], "discord-remote-client")

        etag = response.headers["ETag"]
        cached = await self.client.get("/", headers={"If-None-Match": etag})
        self.assertEqual(cached.status, 304)

    async def test_static_files(self):
        response = await self.client.get("/app.js")
        self.assertEqual(response.status, 200)
        self.assertIn("javascript", response.headers["Content-Type"])
        for path in ("/missing.js", "/../gateway/app.py", "/%2e%2e/gateway/app.py"):
            with self.subTest(path=path):
                self.assertEqual((await self.client.get(path)).status, 404)

    async def test_healthz(self):
        response = await self.client.get("/healthz")
        self.assertEqual(response.status, 200)
        self.assertEqual(await response.text(), "ok\n")

    async def test_login_flow(self):
        info = await (await self.client.get("/api/session")).json()
        self.assertFalse(info["authenticated"])
        self.assertTrue(info["audioInput"])

        response = await self.login("wrong")
        self.assertEqual(response.status, 401)
        self.assertEqual((await response.json())["error"], "invalid_password")

        response = await self.login()
        self.assertEqual(response.status, 200)
        cookie = response.cookies[SESSION_COOKIE]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Strict")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertTrue((await (await self.client.get("/api/session")).json())["authenticated"])

        response = await self.client.post("/api/logout", json={})
        self.assertEqual(response.status, 200)
        self.assertFalse((await (await self.client.get("/api/session")).json())["authenticated"])

    async def test_login_requires_json(self):
        response = await self.client.post("/api/login", data={"password": "web-secret"})
        self.assertEqual(response.status, 415)
        response = await self.client.post("/api/login", data="{", headers={"Content-Type": "application/json"})
        self.assertEqual(response.status, 400)
        response = await self.client.post("/api/login", json=["web-secret"])
        self.assertEqual(response.status, 400)

    async def test_repeated_failures_are_throttled(self):
        for _ in range(7):
            self.assertEqual((await self.login("wrong")).status, 401)
        response = await self.login("wrong")
        self.assertEqual(response.status, 429)
        self.assertGreater(int(response.headers["Retry-After"]), 0)
        # Blocked clients cannot log in even with the right password.
        self.assertEqual((await self.login()).status, 429)


class TunnelTests(GatewayTestCase):
    async def test_requires_login(self):
        response = await self.client.get("/tunnel")
        self.assertEqual(response.status, 401)

    async def test_rejects_foreign_origin(self):
        await self.login()
        for origin in ("https://evil.example", "null"):
            with self.subTest(origin=origin):
                response = await self.client.get("/tunnel", headers={"Origin": origin})
                self.assertEqual(response.status, 403)

    async def test_rejects_invalid_parameters(self):
        await self.login()
        response = await self.client.get("/tunnel?width=wide")
        self.assertEqual(response.status, 400)

    async def test_relays_between_browser_and_guacd(self):
        await self.login()
        ws = await self.client.ws_connect(
            "/tunnel?width=1601&height=900&dpi=120&image=image/png&audio=audio/L16&timezone=Europe/Berlin",
            protocols=("guacamole",),
            headers={"Origin": "https://discord.example.com"},
        )
        self.assertEqual(ws.protocol, "guacamole")

        uuid = await ws.receive_str()
        self.assertEqual(uuid, encode("", "$connection-1"))
        frames = parse(await ws.receive_str())
        self.assertEqual([i.opcode for i in frames], ["size", "sync"])

        handshake = {entry[0]: entry[1:] for entry in self.guacd.handshake}
        self.assertEqual(handshake["select"], ["rdp"])
        self.assertEqual(handshake["size"], ["1600", "900", "120"])
        self.assertEqual(handshake["audio"], ["audio/L16"])
        self.assertEqual(handshake["timezone"], ["Europe/Berlin"])
        connect = dict(zip(ARGS[1:], handshake["connect"][1:]))
        self.assertEqual(handshake["connect"][0], "VERSION_1_5_0")
        self.assertEqual(connect["username"], "discord")
        self.assertEqual(connect["password"], "rdp-secret")
        self.assertEqual(connect["width"], "1600")
        self.assertEqual(connect["ignore-cert"], "true")

        # Pings are answered by the gateway and never reach guacd.
        await ws.send_str(encode("", "ping", 1234))
        self.assertEqual(await ws.receive_str(), encode("", "ping", 1234))

        await ws.send_str(encode("sync", 1) + encode("mouse", 10, 20, 1))
        await ws.send_str(encode("disconnect"))
        message = await ws.receive()
        self.assertIn(message.type, (WSMsgType.CLOSE, WSMsgType.CLOSED))
        await ws.close()
        self.assertEqual(
            self.guacd.received,
            [["sync", "1"], ["mouse", "10", "20", "1"], ["disconnect"]],
        )

    async def test_malformed_browser_data_closes_tunnel(self):
        await self.login()
        ws = await self.client.ws_connect("/tunnel", protocols=("guacamole",))
        await ws.receive_str()
        await ws.receive_str()
        await ws.send_str("this is not guacamole")
        message = await ws.receive()
        self.assertIn(message.type, (WSMsgType.CLOSE, WSMsgType.CLOSED))
        await ws.close()


class GuacdErrorTests(GatewayTestCase):
    guacd_error = ("Upstream not found", 519)

    async def test_guacd_error_becomes_close_reason(self):
        await self.login()
        ws = await self.client.ws_connect("/tunnel", protocols=("guacamole",))
        message = await ws.receive()
        self.assertEqual(message.type, WSMsgType.CLOSE)
        self.assertEqual(message.data, 1011)
        self.assertEqual(message.extra, "519")
        await ws.close()


class GuacdUnreachableTests(GatewayTestCase):
    async def get_application(self):
        await self.guacd.stop()  # nothing listens on the port any more
        return create_app(make_config(self.guacd.port), login_delay=0)

    async def test_unreachable_guacd(self):
        await self.login()
        ws = await self.client.ws_connect("/tunnel", protocols=("guacamole",))
        message = await ws.receive()
        self.assertEqual(message.type, WSMsgType.CLOSE)
        self.assertEqual(message.extra, str(0x0207))
        await ws.close()


class SessionStoreTests(unittest.TestCase):
    def test_expiry_and_revocation(self):
        now = [1000.0]
        store = SessionStore(60, clock=lambda: now[0])
        token = store.create()
        self.assertTrue(store.is_valid(token))
        self.assertFalse(store.is_valid("forged"))
        self.assertFalse(store.is_valid(None))
        now[0] += 61
        self.assertFalse(store.is_valid(token))
        token = store.create()
        store.revoke(token)
        self.assertFalse(store.is_valid(token))


class LoginThrottleTests(unittest.TestCase):
    def test_block_and_release(self):
        now = [0.0]
        throttle = LoginThrottle(max_failures=3, window=60, block=30, clock=lambda: now[0])
        self.assertFalse(throttle.failure("a"))
        self.assertFalse(throttle.failure("a"))
        self.assertTrue(throttle.failure("a"))
        self.assertEqual(throttle.retry_after("a"), 30)
        self.assertEqual(throttle.retry_after("b"), 0)
        now[0] += 31
        self.assertEqual(throttle.retry_after("a"), 0)

    def test_old_failures_expire(self):
        now = [0.0]
        throttle = LoginThrottle(max_failures=2, window=10, block=30, clock=lambda: now[0])
        throttle.failure("a")
        now[0] += 11
        self.assertFalse(throttle.failure("a"))
        throttle.success("a")
        self.assertFalse(throttle.failure("a"))


if __name__ == "__main__":
    unittest.main()
