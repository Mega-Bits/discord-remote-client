"""aiohttp application: web client, login API and the Guacamole WebSocket tunnel.

Browser  <-- WebSocket (Guacamole protocol) -->  gateway  <-- TCP -->  guacd  <-- RDP -->  xrdp
"""

from __future__ import annotations

import asyncio
import codecs
import hashlib
import logging
import math
import re
import secrets
import socket
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable, Dict, Iterable, List, Mapping, MutableMapping, Optional, Set, Tuple
from urllib.parse import urlsplit

from aiohttp import WSMsgType, web

from . import __version__
from .config import Config
from .protocol import INTERNAL_OPCODE, Instruction, InstructionStream, ProtocolError, encode, join, parse

log = logging.getLogger("gateway")

SESSION_COOKIE = "drc_session"
IMAGE_MIMETYPES = ("image/png", "image/jpeg", "image/webp")
AUDIO_MIMETYPES = ("audio/L8", "audio/L16")
TIMEZONE_RE = re.compile(r"^[A-Za-z0-9_+\-]+(/[A-Za-z0-9_+\-]+)*$")
HOST_RE = re.compile(r"^[A-Za-z0-9.\-:\[\]]+$")

# Guacamole status codes (see Guacamole.Status.Code), sent as WebSocket close reason.
STATUS_SERVER_ERROR = 0x0200
STATUS_UPSTREAM_TIMEOUT = 0x0202
STATUS_UPSTREAM_ERROR = 0x0203
STATUS_UPSTREAM_NOT_FOUND = 0x0207
STATUS_UPSTREAM_UNAVAILABLE = 0x0208

CONTENT_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".ico": "image/x-icon",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".txt": "text/plain; charset=utf-8",
    ".webmanifest": "application/manifest+json",
    ".woff2": "font/woff2",
}

PERMISSIONS_POLICY = (
    "microphone=(self), clipboard-read=(self), clipboard-write=(self), fullscreen=(self), "
    "camera=(), geolocation=(), payment=(), usb=()"
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StaticFile:
    body: bytes
    content_type: str
    etag: str


def load_static_files(directory: Path) -> Dict[str, StaticFile]:
    """Load the (small) web client into memory; only these files are ever served."""
    if not directory.is_dir():
        raise FileNotFoundError(f"static directory {directory} does not exist")
    files: Dict[str, StaticFile] = {}
    for path in sorted(directory.rglob("*")):
        if not path.is_file() or any(part.startswith(".") for part in path.relative_to(directory).parts):
            continue
        body = path.read_bytes()
        files[path.relative_to(directory).as_posix()] = StaticFile(
            body=body,
            content_type=CONTENT_TYPES.get(path.suffix.lower(), "application/octet-stream"),
            etag='"%s"' % hashlib.sha256(body).hexdigest()[:32],
        )
    if "index.html" not in files:
        raise FileNotFoundError(f"{directory}/index.html is missing")
    return files


def client_ip(request: web.Request) -> str:
    return request.remote or "unknown"


def is_https(request: web.Request) -> bool:
    forwarded = request.headers.get("X-Forwarded-Proto", "").split(",")[0].strip().lower()
    return request.secure or forwarded == "https"


def _strip_default_port(authority: str, scheme: str) -> str:
    default = ":443" if scheme == "https" else ":80"
    return authority[: -len(default)] if authority.endswith(default) else authority


def content_security_policy(request: web.Request, extra_hosts: Iterable[str] = ()) -> str:
    """CSP for the web client.

    Older browsers do not match ws:/wss: URLs against 'self', so the WebSocket
    endpoint is listed explicitly for every name the page may be served under.
    """
    candidates = [
        request.host or "",
        request.headers.get("X-Forwarded-Host", "").split(",")[0].strip(),
        *extra_hosts,
    ]
    connect = ["'self'"]
    for host in candidates:
        if host and HOST_RE.match(host):
            for source in (f"ws://{host}", f"wss://{host}"):
                if source not in connect:
                    connect.append(source)
    return (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; media-src 'self' blob:; font-src 'self'; "
        f"connect-src {' '.join(connect)}; manifest-src 'self'; object-src 'none'; "
        "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    )


Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]


def security_headers(extra_hosts: Iterable[str] = ()) -> Callable[[web.Request, Handler], Awaitable[web.StreamResponse]]:
    hosts = tuple(extra_hosts)

    @web.middleware
    async def middleware(request: web.Request, handler: Handler) -> web.StreamResponse:
        def apply(headers: "MutableMapping[str, str]") -> None:
            headers.setdefault("X-Content-Type-Options", "nosniff")
            headers.setdefault("Referrer-Policy", "no-referrer")
            headers.setdefault("X-Frame-Options", "DENY")
            headers.setdefault("Permissions-Policy", PERMISSIONS_POLICY)
            headers.setdefault("Content-Security-Policy", content_security_policy(request, hosts))
            headers["Server"] = "discord-remote-client"

        try:
            response = await handler(request)
        except web.HTTPException as exc:
            apply(exc.headers)
            raise
        if not response.prepared:
            apply(response.headers)
        return response

    return middleware


def json_response(status: int, payload: dict, headers: Optional[Dict[str, str]] = None) -> web.Response:
    merged = {"Cache-Control": "no-store"}
    merged.update(headers or {})
    return web.json_response(payload, status=status, headers=merged)


# ---------------------------------------------------------------------------
# Sessions and login throttling
# ---------------------------------------------------------------------------


class SessionStore:
    """In-memory login sessions (a container restart logs everybody out)."""

    def __init__(self, ttl_seconds: int, clock: Callable[[], float] = time.monotonic) -> None:
        self._ttl = ttl_seconds
        self._clock = clock
        self._sessions: Dict[str, float] = {}

    def create(self) -> str:
        self._prune()
        token = secrets.token_urlsafe(32)
        self._sessions[token] = self._clock() + self._ttl
        return token

    def is_valid(self, token: Optional[str]) -> bool:
        if not token:
            return False
        expires = self._sessions.get(token)
        if expires is None:
            return False
        if expires <= self._clock():
            del self._sessions[token]
            return False
        return True

    def revoke(self, token: Optional[str]) -> None:
        if token:
            self._sessions.pop(token, None)

    def _prune(self) -> None:
        now = self._clock()
        for token in [t for t, expires in self._sessions.items() if expires <= now]:
            del self._sessions[token]


class LoginThrottle:
    """Blocks a client address for a while after repeated failed logins."""

    def __init__(
        self,
        max_failures: int = 8,
        window: float = 15 * 60,
        block: float = 5 * 60,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_failures = max_failures
        self.window = window
        self.block = block
        self._clock = clock
        self._failures: Dict[str, List[float]] = {}
        self._blocked: Dict[str, float] = {}

    def retry_after(self, key: str) -> int:
        until = self._blocked.get(key)
        if until is None:
            return 0
        remaining = until - self._clock()
        if remaining <= 0:
            del self._blocked[key]
            return 0
        return math.ceil(remaining)

    def failure(self, key: str) -> bool:
        """Record a failed attempt; returns True if the client is now blocked."""
        now = self._clock()
        if len(self._failures) > 10000:
            self._failures = {k: v for k, v in self._failures.items() if v and v[-1] > now - self.window}
        attempts = [t for t in self._failures.get(key, []) if t > now - self.window]
        attempts.append(now)
        if len(attempts) >= self.max_failures:
            self._failures.pop(key, None)
            self._blocked[key] = now + self.block
            return True
        self._failures[key] = attempts
        return False

    def success(self, key: str) -> None:
        self._failures.pop(key, None)


# ---------------------------------------------------------------------------
# guacd connection
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ClientParams:
    width: int
    height: int
    dpi: int
    timezone: Optional[str]
    image: Tuple[str, ...]
    audio: Tuple[str, ...]


def parse_client_params(query: "Mapping[str, str]") -> ClientParams:
    def number(name: str, default: int, low: int, high: int) -> int:
        raw = query.get(name)
        if raw is None or raw == "":
            return default
        try:
            value = int(float(raw))
        except ValueError as exc:
            raise ValueError(f"invalid {name}") from exc
        return max(low, min(high, value))

    getall = getattr(query, "getall", None)

    def values(name: str) -> List[str]:
        if getall is not None:
            return list(getall(name, []))
        value = query.get(name)
        return [value] if value else []

    width = number("width", 1280, 320, 8192)
    width -= width % 2  # RDP display updates require an even width
    height = number("height", 720, 240, 8192)
    dpi = number("dpi", 96, 48, 480)
    timezone = query.get("timezone")
    if not timezone or len(timezone) > 64 or not TIMEZONE_RE.match(timezone):
        timezone = None
    requested_images = values("image")
    requested_audio = values("audio")
    image = tuple(m for m in IMAGE_MIMETYPES if m in requested_images) or ("image/png",)
    audio = tuple(m for m in AUDIO_MIMETYPES if m in requested_audio)
    return ClientParams(width, height, dpi, timezone, image, audio)


def rdp_settings(cfg: Config, params: ClientParams) -> Dict[str, str]:
    """guacd RDP connection parameters (https://guacamole.apache.org/doc/gug/configuring-guacamole.html)."""
    color_depth = {8: 8, 15: 16, 16: 16, 24: 24, 32: 32}.get(cfg.color_depth, 16)
    return {
        "hostname": cfg.rdp_host,
        "port": str(cfg.rdp_port),
        "username": cfg.rdp_username,
        "password": cfg.rdp_password,
        "security": "any",
        "ignore-cert": "true",
        "width": str(params.width),
        "height": str(params.height),
        "dpi": str(params.dpi),
        "color-depth": str(color_depth),
        "resize-method": "display-update",
        "server-layout": cfg.keyboard_layout,
        "client-name": "discord-remote-web",
        "enable-audio-input": "true" if cfg.audio_input else "false",
        "enable-font-smoothing": "true",
        "disable-gfx": "true",
    }


class HandshakeError(Exception):
    def __init__(self, message: str, status: int = STATUS_UPSTREAM_ERROR) -> None:
        super().__init__(message)
        self.status = status


def _error_from_instruction(instruction: Instruction) -> HandshakeError:
    message = instruction.args[0] if instruction.args else "unknown error"
    try:
        status = int(instruction.args[1])
    except (IndexError, ValueError):
        status = STATUS_UPSTREAM_ERROR
    return HandshakeError(message, status)


class GuacdConnection:
    """Buffered Guacamole protocol connection to guacd."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._reader = reader
        self._writer = writer
        self._decoder = codecs.getincrementaldecoder("utf-8")()
        self._stream = InstructionStream()
        self._ready = ""

    @classmethod
    async def open(cls, host: str, port: int, timeout: float = 5.0) -> "GuacdConnection":
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
        sock = writer.get_extra_info("socket")
        if sock is not None:
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
        return cls(reader, writer)

    async def _receive(self) -> bool:
        data = await self._reader.read(65536)
        if not data:
            return False
        self._ready += self._stream.feed(self._decoder.decode(data))
        return True

    async def read_instruction(self, timeout: float) -> Instruction:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while not self._ready:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise asyncio.TimeoutError()
            if not await asyncio.wait_for(self._receive(), remaining):
                raise ConnectionError("guacd closed the connection")
        instructions = parse(self._ready)
        self._ready = join(instructions[1:])
        return instructions[0]

    async def read_text(self) -> str:
        """Next batch of complete instructions, or "" when guacd closed the connection."""
        while not self._ready:
            if not await self._receive():
                return ""
        text, self._ready = self._ready, ""
        return text

    async def send(self, data: str) -> None:
        self._writer.write(data.encode("utf-8"))
        await self._writer.drain()

    async def close(self) -> None:
        self._writer.close()
        try:
            await self._writer.wait_closed()
        except (OSError, ConnectionError):
            pass


async def handshake(guacd: GuacdConnection, settings: Dict[str, str], params: ClientParams) -> str:
    """Run the Guacamole handshake for an RDP connection; returns the connection id."""
    await guacd.send(encode("select", "rdp"))
    instruction = await guacd.read_instruction(timeout=10)
    if instruction.opcode == "error":
        raise _error_from_instruction(instruction)
    if instruction.opcode != "args":
        raise HandshakeError(f"unexpected {instruction.opcode!r} instruction from guacd")

    args = instruction.args
    version = args[0] if args and args[0].startswith("VERSION_") else None
    names = args[1:] if version else args
    values = [settings.get(name, "") for name in names]
    if version:
        values.insert(0, version)

    messages = [
        encode("size", params.width, params.height, params.dpi),
        encode("audio", *params.audio),
        encode("video"),
        encode("image", *params.image),
    ]
    if version and params.timezone:
        messages.append(encode("timezone", params.timezone))
    messages.append(encode("connect", *values))
    await guacd.send("".join(messages))

    instruction = await guacd.read_instruction(timeout=30)
    if instruction.opcode == "error":
        raise _error_from_instruction(instruction)
    if instruction.opcode != "ready":
        raise HandshakeError(f"unexpected {instruction.opcode!r} instruction from guacd")
    return instruction.args[0] if instruction.args else ""


# ---------------------------------------------------------------------------
# Application
# ---------------------------------------------------------------------------


class Gateway:
    def __init__(self, cfg: Config, login_delay: float = 1.0) -> None:
        self.cfg = cfg
        self.login_delay = login_delay  # slows down password guessing
        self.sessions = SessionStore(cfg.session_seconds)
        self.throttle = LoginThrottle()
        self.static_files = load_static_files(cfg.static_dir)
        self.websockets: Set[web.WebSocketResponse] = set()

    # -- authentication -----------------------------------------------------

    def authenticated(self, request: web.Request) -> bool:
        return self.sessions.is_valid(request.cookies.get(SESSION_COOKIE))

    def origin_allowed(self, request: web.Request) -> bool:
        origin = request.headers.get("Origin")
        if not origin:
            return True  # not a browser; the session cookie is still required
        origin = origin.strip().rstrip("/").lower()
        if origin in self.cfg.allowed_origins:
            return True
        try:
            parts = urlsplit(origin)
        except ValueError:
            return False
        if parts.scheme not in ("http", "https") or not parts.netloc:
            return False
        expected = _strip_default_port(parts.netloc, parts.scheme)
        candidates = (request.host, request.headers.get("X-Forwarded-Host", "").split(",")[0].strip())
        return any(
            candidate and _strip_default_port(candidate.lower(), parts.scheme) == expected
            for candidate in candidates
        )

    async def login(self, request: web.Request) -> web.Response:
        ip = client_ip(request)
        retry = self.throttle.retry_after(ip)
        if retry:
            return json_response(429, {"error": "too_many_attempts", "retryAfter": retry}, {"Retry-After": str(retry)})
        if request.content_type != "application/json":
            return json_response(415, {"error": "unsupported_media_type"})
        try:
            payload = await request.json()
        except (ValueError, UnicodeDecodeError):
            return json_response(400, {"error": "bad_request"})
        password = payload.get("password") if isinstance(payload, dict) else None
        if not isinstance(password, str) or len(password) > 1024:
            return json_response(400, {"error": "bad_request"})

        if not secrets.compare_digest(password.encode("utf-8"), self.cfg.web_password.encode("utf-8")):
            blocked = self.throttle.failure(ip)
            log.warning("Failed login from %s", ip)
            await asyncio.sleep(self.login_delay)
            if blocked:
                retry = self.throttle.retry_after(ip)
                log.warning("Blocking logins from %s for %ss", ip, retry)
                return json_response(429, {"error": "too_many_attempts", "retryAfter": retry}, {"Retry-After": str(retry)})
            return json_response(401, {"error": "invalid_password"})

        self.throttle.success(ip)
        token = self.sessions.create()
        log.info("Login from %s", ip)
        response = json_response(200, {"authenticated": True})
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=self.cfg.session_seconds,
            path="/",
            httponly=True,
            samesite="Strict",
            secure=is_https(request),
        )
        return response

    async def logout(self, request: web.Request) -> web.Response:
        if request.content_type != "application/json":
            return json_response(415, {"error": "unsupported_media_type"})
        self.sessions.revoke(request.cookies.get(SESSION_COOKIE))
        response = json_response(200, {"authenticated": False})
        response.del_cookie(SESSION_COOKIE, path="/")
        return response

    async def session_info(self, request: web.Request) -> web.Response:
        return json_response(
            200,
            {
                "authenticated": self.authenticated(request),
                "audioInput": self.cfg.audio_input,
                "keyboardLayout": self.cfg.keyboard_layout,
                "version": __version__,
            },
        )

    async def healthz(self, request: web.Request) -> web.Response:
        return web.Response(text="ok\n", headers={"Cache-Control": "no-store"})

    # -- static files -------------------------------------------------------

    def _serve(self, request: web.Request, name: str) -> web.Response:
        file = self.static_files.get(name)
        if file is None:
            raise web.HTTPNotFound()
        headers = {"ETag": file.etag, "Cache-Control": "no-cache"}
        if request.headers.get("If-None-Match") == file.etag:
            return web.Response(status=304, headers=headers)
        headers["Content-Type"] = file.content_type
        return web.Response(body=file.body, headers=headers)

    async def index(self, request: web.Request) -> web.Response:
        return self._serve(request, "index.html")

    async def static(self, request: web.Request) -> web.Response:
        return self._serve(request, request.match_info["path"])

    # -- tunnel ---------------------------------------------------------------

    async def tunnel(self, request: web.Request) -> web.StreamResponse:
        if not self.authenticated(request):
            raise web.HTTPUnauthorized(text="login required")
        if not self.origin_allowed(request):
            log.warning("Rejected tunnel from %s: origin %r not allowed", client_ip(request), request.headers.get("Origin"))
            raise web.HTTPForbidden(text="origin not allowed")
        try:
            params = parse_client_params(request.query)
        except ValueError as exc:
            raise web.HTTPBadRequest(text=str(exc)) from exc

        ws = web.WebSocketResponse(protocols=("guacamole",), max_msg_size=4 * 1024 * 1024)
        await ws.prepare(request)
        self.websockets.add(ws)
        ip = client_ip(request)
        started = time.monotonic()
        guacd: Optional[GuacdConnection] = None
        try:
            try:
                guacd = await GuacdConnection.open(self.cfg.guacd_host, self.cfg.guacd_port)
                connection_id = await handshake(guacd, rdp_settings(self.cfg, params), params)
            except HandshakeError as exc:
                log.error("guacd refused the connection: %s (status 0x%04X)", exc, exc.status)
                await ws.close(code=1011, message=str(exc.status).encode())
                return ws
            except asyncio.TimeoutError:
                log.error("Timed out while connecting to the desktop session")
                await ws.close(code=1011, message=str(STATUS_UPSTREAM_TIMEOUT).encode())
                return ws
            except (OSError, ConnectionError, ProtocolError) as exc:
                log.error("Cannot reach guacd: %s", exc)
                await ws.close(code=1011, message=str(STATUS_UPSTREAM_NOT_FOUND).encode())
                return ws

            log.info("Tunnel %s opened for %s (%dx%d)", connection_id, ip, params.width, params.height)
            await self._relay(ws, guacd, connection_id)
        finally:
            self.websockets.discard(ws)
            if guacd is not None:
                await guacd.close()
            if not ws.closed:
                await ws.close()
            log.info("Tunnel closed for %s after %ds", ip, time.monotonic() - started)
        return ws

    async def _relay(self, ws: web.WebSocketResponse, guacd: GuacdConnection, connection_id: str) -> None:
        send_lock = asyncio.Lock()

        async def send(text: str) -> None:
            async with send_lock:
                await ws.send_str(text)

        # The first instruction tells the client its tunnel UUID and opens the tunnel.
        await send(encode(INTERNAL_OPCODE, connection_id))

        async def guacd_to_browser() -> None:
            while True:
                text = await guacd.read_text()
                if not text:
                    return
                await send(text)

        async def browser_to_guacd() -> None:
            async for message in ws:
                if message.type == WSMsgType.TEXT:
                    forward = []
                    for instruction in parse(message.data):
                        if instruction.opcode == INTERNAL_OPCODE:
                            # Answer keep-alive pings; never forward tunnel-internal messages.
                            if instruction.args[:1] == ["ping"]:
                                await send(instruction.raw)
                            continue
                        forward.append(instruction.raw)
                    if forward:
                        await guacd.send("".join(forward))
                elif message.type == WSMsgType.ERROR:
                    return

        tasks = [asyncio.ensure_future(guacd_to_browser()), asyncio.ensure_future(browser_to_guacd())]
        try:
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                exc = task.exception()
                if exc is not None and not isinstance(exc, (ConnectionError, asyncio.CancelledError)):
                    log.warning("Tunnel error: %s", exc)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def close_all(self, _app: web.Application) -> None:
        for ws in list(self.websockets):
            await ws.close(code=1001, message=str(STATUS_UPSTREAM_UNAVAILABLE).encode())


def create_app(cfg: Config, *, login_delay: float = 1.0) -> web.Application:
    gateway = Gateway(cfg, login_delay)
    origin_hosts = [urlsplit(origin).netloc for origin in sorted(cfg.allowed_origins)]
    app = web.Application(middlewares=[security_headers(origin_hosts)], client_max_size=64 * 1024)
    app.router.add_get("/healthz", gateway.healthz)
    app.router.add_get("/api/session", gateway.session_info)
    app.router.add_post("/api/login", gateway.login)
    app.router.add_post("/api/logout", gateway.logout)
    app.router.add_get("/tunnel", gateway.tunnel)
    app.router.add_get("/", gateway.index)
    app.router.add_get("/{path:.+}", gateway.static)
    app.on_shutdown.append(gateway.close_all)
    return app
