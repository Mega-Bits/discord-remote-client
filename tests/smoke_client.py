#!/usr/bin/env python3
"""Headless Guacamole client for the container smoke test.

Opens a real desktop session and waits until the remote side has sent its
first frames. Two modes:

  web    Log in to the browser gateway and use its WebSocket tunnel (needs aiohttp).
         smoke_client.py web --url http://127.0.0.1:8080 --password SECRET

  guacd  Talk to a guacd daemon directly and let it connect to an RDP server.
         smoke_client.py guacd --guacd 127.0.0.1:4822 --rdp-host target --rdp-password SECRET

Prints one JSON line with the result and exits non-zero on failure. Only the
standard library is needed for the guacd mode, so the script can be piped
into any container that has python3 (``python3 - guacd ... < smoke_client.py``).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from typing import Awaitable, Callable, List, Optional, Tuple
from urllib.parse import urlsplit, urlunsplit

Instruction = List[str]


def encode(*elements: object) -> str:
    values = [str(element) for element in elements]
    return ",".join(f"{len(value)}.{value}" for value in values) + ";"


class Parser:
    """Incremental parser for the Guacamole protocol."""

    def __init__(self) -> None:
        self._buffer = ""

    def feed(self, data: str) -> List[Instruction]:
        self._buffer += data
        instructions: List[Instruction] = []
        while True:
            instruction, consumed = self._parse_one(self._buffer)
            if instruction is None:
                return instructions
            instructions.append(instruction)
            self._buffer = self._buffer[consumed:]

    @staticmethod
    def _parse_one(data: str) -> Tuple[Optional[Instruction], int]:
        elements: Instruction = []
        pos = 0
        while True:
            dot = data.find(".", pos)
            if dot == -1:
                return None, 0
            length = int(data[pos:dot])
            start = dot + 1
            end = start + length
            if end >= len(data):
                return None, 0
            elements.append(data[start:end])
            terminator = data[end]
            pos = end + 1
            if terminator == ";":
                return elements, pos
            if terminator != ",":
                raise ValueError(f"invalid element terminator {terminator!r}")


class SessionError(Exception):
    pass


class Session:
    """Tracks what the remote desktop has sent so far."""

    def __init__(self, frames: int, min_image_bytes: int) -> None:
        self.frames = frames
        self.min_image_bytes = min_image_bytes
        self.syncs = 0
        self.image_bytes = 0
        self.size: Optional[Tuple[int, int]] = None
        self.started = time.monotonic()
        self.connected_after: Optional[float] = None

    @property
    def done(self) -> bool:
        return self.syncs >= self.frames and self.image_bytes >= self.min_image_bytes

    async def handle(self, instruction: Instruction, send: Callable[[str], Awaitable[None]]) -> None:
        opcode, args = instruction[0], instruction[1:]
        if opcode == "sync":
            if self.connected_after is None:
                self.connected_after = time.monotonic() - self.started
            self.syncs += 1
            await send(encode("sync", args[0]))  # acknowledge, as a real client does
        elif opcode == "blob" and len(args) >= 2:
            self.image_bytes += len(args[1]) * 3 // 4
        elif opcode == "size" and args[:1] == ["0"] and len(args) >= 3:
            self.size = (int(args[1]), int(args[2]))
        elif opcode == "nop":
            await send(encode("nop"))
        elif opcode == "error":
            message = args[0] if args else "unknown error"
            status = args[1] if len(args) > 1 else "?"
            raise SessionError(f"guacd error {status}: {message}")
        elif opcode == "disconnect":
            raise SessionError("guacd closed the session")

    def summary(self, ok: bool, error: str = "") -> dict:
        result = {
            "ok": ok,
            "syncs": self.syncs,
            "imageBytes": self.image_bytes,
            "size": list(self.size) if self.size else None,
            "firstFrameSeconds": round(self.connected_after, 2) if self.connected_after is not None else None,
            "seconds": round(time.monotonic() - self.started, 2),
        }
        if error:
            result["error"] = error
        return result


# ---------------------------------------------------------------------------
# guacd mode
# ---------------------------------------------------------------------------


async def run_guacd(args: argparse.Namespace, session: Session) -> None:
    host, _, port = args.guacd.rpartition(":")
    reader, writer = await asyncio.open_connection(host or "127.0.0.1", int(port or 4822))
    parser = Parser()
    pending: List[Instruction] = []

    async def send(text: str) -> None:
        writer.write(text.encode("utf-8"))
        await writer.drain()

    async def read() -> Instruction:
        while not pending:
            data = await reader.read(65536)
            if not data:
                raise SessionError("guacd closed the connection")
            pending.extend(parser.feed(data.decode("utf-8", errors="replace")))
        return pending.pop(0)

    await send(encode("select", "rdp"))
    instruction = await read()
    if instruction[0] != "args":
        raise SessionError(f"expected args from guacd, got {instruction[0]!r}")

    settings = {
        "hostname": args.rdp_host,
        "port": str(args.rdp_port),
        "username": args.rdp_username,
        "password": args.rdp_password,
        "security": "any",
        "ignore-cert": "true",
        "width": str(args.width),
        "height": str(args.height),
        "dpi": "96",
        "color-depth": "16",
        "resize-method": "display-update",
        "disable-gfx": "true",
    }
    values = [name if name.startswith("VERSION_") else settings.get(name, "") for name in instruction[1:]]
    await send(
        encode("size", args.width, args.height, 96)
        + encode("audio", "audio/L16")
        + encode("video")
        + encode("image", "image/png", "image/jpeg")
        + encode("connect", *values)
    )

    try:
        while not session.done:
            await session.handle(await read(), send)
    finally:
        try:
            await send(encode("disconnect"))
        except (OSError, ConnectionError):
            pass
        writer.close()


# ---------------------------------------------------------------------------
# web mode
# ---------------------------------------------------------------------------


async def run_web(args: argparse.Namespace, session: Session) -> None:
    import aiohttp  # only needed in this mode

    base = args.url.rstrip("/")
    parts = urlsplit(base)
    ws_base = urlunsplit(("wss" if parts.scheme == "https" else "ws", parts.netloc, parts.path, "", ""))
    origin = f"{parts.scheme}://{parts.netloc}"

    # unsafe=True: accept cookies from IP-address hosts.
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as http:
        async with http.get(f"{base}/healthz") as response:
            if response.status != 200:
                raise SessionError(f"/healthz returned HTTP {response.status}")

        async with http.post(f"{base}/api/login", json={"password": args.password}) as response:
            if response.status != 200:
                raise SessionError(f"login failed with HTTP {response.status}")

        params = [
            ("width", str(args.width)),
            ("height", str(args.height)),
            ("dpi", "96"),
            ("image", "image/png"),
            ("image", "image/jpeg"),
            ("audio", "audio/L16"),
        ]
        async with http.ws_connect(
            f"{ws_base}/tunnel",
            params=params,
            protocols=("guacamole",),
            headers={"Origin": origin},
            max_msg_size=16 * 1024 * 1024,
        ) as ws:
            parser = Parser()
            first = True

            async def send(text: str) -> None:
                await ws.send_str(text)

            while True:
                message = await ws.receive()
                if message.type != aiohttp.WSMsgType.TEXT:
                    # Guacamole puts its status code into the close reason.
                    raise SessionError(f"tunnel closed (code {ws.close_code}, reason {message.extra!r})")
                for instruction in parser.feed(message.data):
                    if first:
                        # The tunnel announces its UUID with an internal instruction.
                        if instruction[0] != "":
                            raise SessionError(f"expected the tunnel UUID first, got {instruction[0]!r}")
                        first = False
                        continue
                    if instruction[0] == "":
                        continue
                    await session.handle(instruction, send)
                    if session.done:
                        await send(encode("disconnect"))
                        return


# ---------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--frames", type=int, default=5, help="sync instructions to wait for")
    parser.add_argument("--min-image-bytes", type=int, default=1, help="decoded image data to wait for")
    parser.add_argument("--timeout", type=float, default=90.0)
    modes = parser.add_subparsers(dest="mode", required=True)

    web = modes.add_parser("web", help="connect through the browser gateway")
    web.add_argument("--url", default="http://127.0.0.1:8080")
    web.add_argument("--password", required=True)

    guacd = modes.add_parser("guacd", help="connect through guacd directly")
    guacd.add_argument("--guacd", default="127.0.0.1:4822")
    guacd.add_argument("--rdp-host", required=True)
    guacd.add_argument("--rdp-port", type=int, default=3389)
    guacd.add_argument("--rdp-username", default="discord")
    guacd.add_argument("--rdp-password", required=True)

    args = parser.parse_args()
    session = Session(args.frames, args.min_image_bytes)
    runner = run_web if args.mode == "web" else run_guacd
    try:
        asyncio.run(asyncio.wait_for(runner(args, session), args.timeout))
    except asyncio.TimeoutError:
        print(json.dumps(session.summary(False, f"timed out after {args.timeout:.0f}s")))
        return 1
    except (SessionError, OSError, ValueError) as exc:
        print(json.dumps(session.summary(False, str(exc))))
        return 1
    except Exception as exc:  # aiohttp errors and the like
        print(json.dumps(session.summary(False, f"{type(exc).__name__}: {exc}")))
        return 1
    print(json.dumps(session.summary(True)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
