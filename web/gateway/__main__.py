"""Entry point of the browser gateway: ``python3 -m gateway``.

Configuration comes from environment variables (see config.py); entrypoint.sh
starts this process as the unprivileged ``guacamole`` user.
"""

from __future__ import annotations

import logging
import os
import ssl
import sys

from aiohttp import web

from . import __version__
from .app import create_app
from .config import Config, ConfigError

log = logging.getLogger("gateway")


class _Formatter(logging.Formatter):
    """Matches the log format of the container's shell scripts."""

    def format(self, record: logging.LogRecord) -> str:
        message = super().format(record)
        if record.levelno >= logging.WARNING:
            return message.replace("] ", f"] {record.levelname}: ", 1)
        return message


def _setup_logging(level_name: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(_Formatter("%(asctime)s [gateway] %(message)s", "%Y-%m-%d %H:%M:%S"))
    logging.basicConfig(level=getattr(logging, level_name, logging.INFO), handlers=[handler])
    # aiohttp logs every rejected request and client disconnect at INFO/WARNING.
    for name in ("aiohttp.access", "aiohttp.server", "aiohttp.web", "aiohttp.websocket"):
        logging.getLogger(name).setLevel(logging.ERROR)


def _ssl_context(cfg: Config) -> ssl.SSLContext:
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cfg.tls_cert, cfg.tls_key)  # type: ignore[arg-type]
    return context


def main() -> int:
    _setup_logging((os.environ.get("WEB_LOG_LEVEL") or "info").upper())
    try:
        cfg = Config.from_env()
    except ConfigError as exc:
        log.error("Invalid configuration: %s", exc)
        return 2

    try:
        ssl_context = _ssl_context(cfg) if cfg.tls_enabled else None
        app = create_app(cfg)
    except (OSError, ssl.SSLError) as exc:
        log.error("Cannot start the web client: %s", exc)
        return 1

    scheme = "https" if ssl_context else "http"
    log.info(
        "Web client %s listening on %s://%s:%d (keyboard layout %s)",
        __version__,
        scheme,
        cfg.listen_host,
        cfg.listen_port,
        cfg.keyboard_layout,
    )
    web.run_app(
        app,
        host=cfg.listen_host,
        port=cfg.listen_port,
        ssl_context=ssl_context,
        access_log=None,
        print=None,
        shutdown_timeout=5,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
