import unittest

from gateway.app import parse_client_params, rdp_settings
from gateway.config import DEFAULT_KEYBOARD_LAYOUT, Config, ConfigError

BASE_ENV = {"WEB_PASSWORD": "web-secret", "RDP_PASSWORD": "rdp-secret"}


def config(**overrides):
    env = dict(BASE_ENV)
    env.update(overrides)
    return Config.from_env(env)


class ConfigTests(unittest.TestCase):
    def test_defaults(self):
        cfg = config()
        self.assertEqual(cfg.listen_port, 8080)
        self.assertEqual(cfg.keyboard_layout, DEFAULT_KEYBOARD_LAYOUT)
        self.assertEqual(cfg.color_depth, 16)
        self.assertTrue(cfg.audio_input)
        self.assertFalse(cfg.tls_enabled)
        self.assertEqual(cfg.session_seconds, 24 * 3600)
        self.assertEqual(cfg.allowed_origins, frozenset())

    def test_passwords_are_required(self):
        for missing in ("WEB_PASSWORD", "RDP_PASSWORD"):
            env = dict(BASE_ENV)
            env[missing] = ""
            with self.subTest(missing=missing), self.assertRaises(ConfigError):
                Config.from_env(env)

    def test_unknown_keyboard_layout_falls_back(self):
        with self.assertLogs("gateway", "WARNING"):
            cfg = config(WEB_KEYBOARD_LAYOUT="xx-yy-qwerty")
        self.assertEqual(cfg.keyboard_layout, DEFAULT_KEYBOARD_LAYOUT)
        self.assertEqual(config(WEB_KEYBOARD_LAYOUT=" EN-US-QWERTY ").keyboard_layout, "en-us-qwerty")

    def test_tls_needs_certificate_and_key(self):
        with self.assertRaises(ConfigError):
            config(WEB_TLS_CERT="/tls/cert.pem")
        cfg = config(WEB_TLS_CERT="/tls/cert.pem", WEB_TLS_KEY="/tls/key.pem")
        self.assertTrue(cfg.tls_enabled)

    def test_invalid_values(self):
        for name, value in (
            ("RDP_MAX_BPP", "12"),
            ("RDP_MAX_BPP", "abc"),
            ("WEB_PORT", "0"),
            ("WEB_PORT", "70000"),
            ("WEB_AUDIO_INPUT", "maybe"),
            ("WEB_SESSION_HOURS", "0"),
        ):
            with self.subTest(name=name, value=value), self.assertRaises(ConfigError):
                config(**{name: value})

    def test_values(self):
        cfg = config(
            WEB_AUDIO_INPUT="off",
            RDP_MAX_BPP="24",
            WEB_SESSION_HOURS="1.5",
            WEB_ALLOWED_ORIGINS="https://Discord.Example.com/, http://10.0.0.5:8080",
        )
        self.assertFalse(cfg.audio_input)
        self.assertEqual(cfg.color_depth, 24)
        self.assertEqual(cfg.session_seconds, 5400)
        self.assertEqual(cfg.allowed_origins, {"https://discord.example.com", "http://10.0.0.5:8080"})


class ClientParamsTests(unittest.TestCase):
    def test_defaults(self):
        params = parse_client_params({})
        self.assertEqual((params.width, params.height, params.dpi), (1280, 720, 96))
        self.assertEqual(params.image, ("image/png",))
        self.assertEqual(params.audio, ())
        self.assertIsNone(params.timezone)

    def test_clamps_and_rounds(self):
        params = parse_client_params({"width": "1001", "height": "99999", "dpi": "10"})
        self.assertEqual((params.width, params.height, params.dpi), (1000, 8192, 48))
        params = parse_client_params({"width": "12.7", "height": "1"})
        self.assertEqual((params.width, params.height), (320, 240))

    def test_rejects_non_numbers(self):
        with self.assertRaises(ValueError):
            parse_client_params({"width": "wide"})

    def test_timezone_is_validated(self):
        self.assertEqual(parse_client_params({"timezone": "Europe/Berlin"}).timezone, "Europe/Berlin")
        for value in ("../../etc", "Europe/Berlin;rm", "x" * 80, ""):
            with self.subTest(value=value):
                self.assertIsNone(parse_client_params({"timezone": value}).timezone)

    def test_mimetypes_are_filtered(self):
        from multidict import MultiDict

        query = MultiDict(
            [("image", "image/webp"), ("image", "image/x-evil"), ("audio", "audio/L16"), ("audio", "audio/ogg")]
        )
        params = parse_client_params(query)
        self.assertEqual(params.image, ("image/webp",))
        self.assertEqual(params.audio, ("audio/L16",))


class RdpSettingsTests(unittest.TestCase):
    def test_settings(self):
        cfg = config(RDP_MAX_BPP="15", WEB_AUDIO_INPUT="false")
        settings = rdp_settings(cfg, parse_client_params({"width": "1600", "height": "900"}))
        self.assertEqual(settings["hostname"], "127.0.0.1")
        self.assertEqual(settings["username"], "discord")
        self.assertEqual(settings["password"], "rdp-secret")
        self.assertEqual(settings["color-depth"], "16")
        self.assertEqual(settings["width"], "1600")
        self.assertEqual(settings["resize-method"], "display-update")
        self.assertEqual(settings["enable-audio-input"], "false")
        self.assertEqual(settings["server-layout"], DEFAULT_KEYBOARD_LAYOUT)


if __name__ == "__main__":
    unittest.main()
