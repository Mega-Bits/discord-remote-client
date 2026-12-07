"""Gateway configuration, read from environment variables set by entrypoint.sh."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import FrozenSet, Mapping, Optional

log = logging.getLogger("gateway")

# Keyboard layouts known to guacd 1.6 (src/protocols/rdp/keymaps).
KEYBOARD_LAYOUTS = frozenset(
    {
        "cs-cz-qwertz",
        "da-dk-qwerty",
        "de-ch-qwertz",
        "de-de-qwertz",
        "en-gb-qwerty",
        "en-us-qwerty",
        "es-es-qwerty",
        "es-latam-qwerty",
        "failsafe",
        "fr-be-azerty",
        "fr-ca-qwerty",
        "fr-ch-qwertz",
        "fr-fr-azerty",
        "hu-hu-qwertz",
        "it-it-qwerty",
        "ja-jp-qwerty",
        "no-no-qwerty",
        "pl-pl-qwerty",
        "pt-br-qwerty",
        "pt-pt-qwerty",
        "ro-ro-qwerty",
        "sv-se-qwerty",
        "tr-tr-qwerty",
    }
)

DEFAULT_KEYBOARD_LAYOUT = "de-de-qwertz"
DEFAULT_STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


class ConfigError(ValueError):
    pass


def _bool(value: Optional[str], default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"invalid boolean value {value!r}")


def _int(value: Optional[str], default: int, name: str, low: int, high: int) -> int:
    if value is None or value.strip() == "":
        return default
    try:
        number = int(value)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number, got {value!r}") from exc
    if not low <= number <= high:
        raise ConfigError(f"{name} must be between {low} and {high}, got {number}")
    return number


def _float(value: Optional[str], default: float, name: str, low: float, high: float) -> float:
    if value is None or value.strip() == "":
        return default
    try:
        number = float(value)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number, got {value!r}") from exc
    if not low <= number <= high:
        raise ConfigError(f"{name} must be between {low} and {high}, got {number}")
    return number


@dataclass(frozen=True)
class Config:
    web_password: str
    rdp_password: str
    rdp_username: str = "discord"
    rdp_host: str = "127.0.0.1"
    rdp_port: int = 3389
    color_depth: int = 16
    guacd_host: str = "127.0.0.1"
    guacd_port: int = 4822
    listen_host: str = "0.0.0.0"
    listen_port: int = 8080
    tls_cert: Optional[str] = None
    tls_key: Optional[str] = None
    keyboard_layout: str = DEFAULT_KEYBOARD_LAYOUT
    audio_input: bool = True
    session_hours: float = 24.0
    allowed_origins: FrozenSet[str] = field(default_factory=frozenset)
    static_dir: Path = DEFAULT_STATIC_DIR
    log_level: str = "INFO"

    @property
    def session_seconds(self) -> int:
        return int(self.session_hours * 3600)

    @property
    def tls_enabled(self) -> bool:
        return bool(self.tls_cert and self.tls_key)

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "Config":
        web_password = env.get("WEB_PASSWORD", "")
        rdp_password = env.get("RDP_PASSWORD", "")
        if not web_password:
            raise ConfigError("WEB_PASSWORD must not be empty")
        if not rdp_password:
            raise ConfigError("RDP_PASSWORD must not be empty")

        layout = env.get("WEB_KEYBOARD_LAYOUT", "").strip().lower() or DEFAULT_KEYBOARD_LAYOUT
        if layout not in KEYBOARD_LAYOUTS:
            log.warning(
                "Unknown WEB_KEYBOARD_LAYOUT %r, using %s. Known layouts: %s",
                layout,
                DEFAULT_KEYBOARD_LAYOUT,
                ", ".join(sorted(KEYBOARD_LAYOUTS)),
            )
            layout = DEFAULT_KEYBOARD_LAYOUT

        color_depth = _int(env.get("RDP_MAX_BPP"), 16, "RDP_MAX_BPP", 8, 32)
        if color_depth not in {8, 15, 16, 24, 32}:
            raise ConfigError("RDP_MAX_BPP must be one of 8, 15, 16, 24, 32")

        origins = frozenset(
            origin.strip().rstrip("/").lower()
            for origin in env.get("WEB_ALLOWED_ORIGINS", "").split(",")
            if origin.strip()
        )

        tls_cert = env.get("WEB_TLS_CERT") or None
        tls_key = env.get("WEB_TLS_KEY") or None
        if bool(tls_cert) != bool(tls_key):
            raise ConfigError("WEB_TLS_CERT and WEB_TLS_KEY must be set together")

        static_dir = Path(env.get("WEB_STATIC_DIR") or DEFAULT_STATIC_DIR)

        return cls(
            web_password=web_password,
            rdp_password=rdp_password,
            rdp_username=env.get("RDP_USERNAME", "discord") or "discord",
            rdp_host=env.get("RDP_HOST", "127.0.0.1") or "127.0.0.1",
            rdp_port=_int(env.get("RDP_PORT"), 3389, "RDP_PORT", 1, 65535),
            color_depth=color_depth,
            guacd_host=env.get("GUACD_HOST", "127.0.0.1") or "127.0.0.1",
            guacd_port=_int(env.get("GUACD_PORT"), 4822, "GUACD_PORT", 1, 65535),
            listen_host=env.get("WEB_LISTEN_HOST", "0.0.0.0") or "0.0.0.0",
            listen_port=_int(env.get("WEB_PORT"), 8080, "WEB_PORT", 1, 65535),
            tls_cert=tls_cert,
            tls_key=tls_key,
            keyboard_layout=layout,
            audio_input=_bool(env.get("WEB_AUDIO_INPUT"), True),
            session_hours=_float(env.get("WEB_SESSION_HOURS"), 24.0, "WEB_SESSION_HOURS", 0.1, 24 * 365),
            allowed_origins=origins,
            static_dir=static_dir,
            log_level=(env.get("WEB_LOG_LEVEL", "info") or "info").upper(),
        )
