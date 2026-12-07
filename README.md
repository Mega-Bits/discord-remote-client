<div align="center">

<img src="web/static/favicon.svg" alt="" width="88" height="88">

# Discord Remote Client

**Discord in a container. Connect from any Remote Desktop client or straight from your browser.**

[Vesktop](https://github.com/Vencord/Vesktop) (Discord with [Vencord](https://vencord.dev) built in) runs on a headless Linux desktop.
You get the full desktop app with voice, sound and a persistent login, on any device and without installing anything.

[![Test](https://github.com/Mega-Bits/discord-remote-client/actions/workflows/test.yml/badge.svg)](https://github.com/Mega-Bits/discord-remote-client/actions/workflows/test.yml)
[![Docker](https://github.com/Mega-Bits/discord-remote-client/actions/workflows/docker.yml/badge.svg)](https://github.com/Mega-Bits/discord-remote-client/actions/workflows/docker.yml)
[![Release](https://img.shields.io/github/v/release/Mega-Bits/discord-remote-client?include_prereleases&sort=semver&label=release)](https://github.com/Mega-Bits/discord-remote-client/releases)
[![Image](https://img.shields.io/badge/ghcr.io-discord--remote--client-2496ED?logo=docker&logoColor=white)](https://github.com/Mega-Bits/discord-remote-client/pkgs/container/discord-remote-client)
![Platform](https://img.shields.io/badge/platform-linux%2Famd64-informational)

[Quick start](#-quick-start) · [Browser client](#-browser-client) · [RDP clients](#-rdp-clients) · [Configuration](#-configuration) · [Reverse proxy](#-https-and-reverse-proxy) · [CI/CD](#-cicd-with-self-hosted-runners)

<img src="docs/images/browser-login.png" alt="Sign-in page of the browser client" width="720">

</div>

## ✨ Highlights

- **Two variants:** `rdp` for Remote Desktop clients, `web` for any modern browser (desktop, tablet, phone). The `web` variant serves the same desktop over RDP too.
- **Audio in both directions:** Discord sound reaches your speakers and your microphone reaches Discord, through native PulseAudio with the official xrdp modules.
- **Stays logged in:** the Discord session, Vesktop and Vencord settings live in a Docker volume and survive updates. On shutdown, Vesktop gets time to save its data.
- **Resolution follows the window:** the remote desktop is resized to fit the RDP window or browser tab.
- **Clipboard:** text copy & paste in both directions.
- **No GPU needed:** tuned for small CPU-only servers.
- **Hardened by default:**
  - Ports are bound to `127.0.0.1`.
  - The desktop runs as an unprivileged user, and the gateway and guacd run with no capabilities.
  - Every volume gets its own TLS certificate.
  - Browser logins are throttled, and the web client ships with a strict Content Security Policy.
- **Maintained images:** every image is built and tested on self-hosted runners and rebuilt weekly with the latest Debian security updates.

## 🧭 Choose a variant

Both variants are published as `ghcr.io/mega-bits/discord-remote-client`:

|                         | **rdp**: Remote Desktop                                      | **web**: Browser                                                   |
| ----------------------- | ------------------------------------------------------------ | ------------------------------------------------------------------ |
| Image tag               | `latest` (or `rdp`)                                          | `web`                                                              |
| Connect with            | Windows App, `mstsc`, Remmina, FreeRDP, Remote Desktop Manager … | Chrome, Edge, Firefox, Safari: no installation                  |
| Port                    | `3389` (RDP over TLS)                                        | `8080` (HTTP, put HTTPS in front) and optionally `3389`             |
| Sound / microphone      | ✅ / ✅                                                       | ✅ / ✅ (microphone needs HTTPS)                                    |
| Clipboard               | ✅ text                                                       | ✅ text: automatic in Chromium browsers over HTTPS, panel elsewhere |
| Dynamic resolution      | ✅                                                            | ✅                                                                  |
| Best for                | Desktop PCs, lowest latency                                  | Any device, locked-down machines, tablets                          |

Both variants use the same container name and volume layout. You can switch between them and stay logged in to Discord.

## 🚀 Quick start

You need Docker with the Compose plugin on an `amd64` Linux host and about 1 GB of free RAM.

```bash
git clone https://github.com/Mega-Bits/discord-remote-client.git
cd discord-remote-client
cp .env.example .env        # then set RDP_PASSWORD and/or WEB_PASSWORD
```

### Remote Desktop (rdp)

```bash
docker compose up -d
```

Connect your RDP client to **`localhost:3389`** as user **`discord`** with your `RDP_PASSWORD`.

### Browser (web)

```bash
docker compose -f docker-compose.web.yml up -d
```

Open **<http://localhost:8080>** and sign in with your `WEB_PASSWORD`. To use it from other devices, put it behind [HTTPS](#-https-and-reverse-proxy).

<details>
<summary><b>Without Compose</b></summary>

```bash
# rdp
docker run -d --name discord-remote-client --restart unless-stopped \
  --shm-size 512m --stop-timeout 30 \
  -e TZ=Europe/Berlin -e RDP_PASSWORD='choose-a-password' \
  -v discord_config:/home/discord/.config \
  -p 127.0.0.1:3389:3389 \
  ghcr.io/mega-bits/discord-remote-client:latest

# web
docker run -d --name discord-remote-client --restart unless-stopped \
  --shm-size 512m --stop-timeout 30 \
  -e TZ=Europe/Berlin -e WEB_PASSWORD='choose-a-password' \
  -v discord_config:/home/discord/.config \
  -p 127.0.0.1:8080:8080 \
  ghcr.io/mega-bits/discord-remote-client:web
```

</details>

The first start takes a few seconds. Then sign in to Discord in the Vesktop window, either with the QR code in the Discord mobile app or with your email address. You only have to sign in once.

## 🧩 How it works

```mermaid
flowchart LR
    subgraph devices["Your devices"]
        direction TB
        browser(["Browser"])
        rdpclient(["RDP client"])
    end

    subgraph container["Container"]
        direction LR
        gateway["Web gateway<br/>port 8080"]
        guacd["guacd<br/>Guacamole"]
        xrdp["xrdp<br/>port 3389"]
        subgraph session["Desktop session (user discord)"]
            direction TB
            desktop["Xorg, Openbox<br/>PulseAudio"]
            vesktop["Vesktop<br/>+ Vencord"]
            desktop --- vesktop
        end
    end

    browser -- "HTTPS" --> gateway
    gateway -- "Guacamole protocol" --> guacd
    guacd -- "RDP" --> xrdp
    rdpclient -- "RDP over TLS" --> xrdp
    xrdp --> session
```

- **xrdp** with **xorgxrdp** provides the desktop. The xrdp PulseAudio modules carry sound and the microphone. Openbox shows Vesktop maximized and without decorations.
- A supervisor restarts Vesktop automatically if it exits or crashes, with back-off on crash loops.
- **web variant:** the browser talks to a small Python (aiohttp) gateway. The gateway handles the login, serves the [Apache Guacamole](https://guacamole.apache.org) JavaScript client and tunnels its WebSocket to **guacd**, which connects to xrdp locally. No Tomcat, database or extra container is needed.
- Vesktop's in-app updater is disabled. Updates come with new images instead.

## 🌐 Browser client

| What                   | How                                                                                                        |
| ---------------------- | ---------------------------------------------------------------------------------------------------------- |
| Toolbar                | Move the pointer to the top edge of the window. On touch devices, tap the handle at the top.              |
| Pin the toolbar        | <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>Shift</kbd> toggles it, the same shortcut as in Apache Guacamole. |
| Microphone             | The microphone button mutes and unmutes; the browser remembers the choice. Needs HTTPS (or `localhost`).   |
| Clipboard              | Chromium-based browsers over HTTPS sync automatically. Otherwise use the clipboard panel: text you type there is sent to Discord, and text copied in Discord shows up there. |
| Full screen            | In Chromium browsers, full screen also hands shortcuts such as <kbd>Esc</kbd> to Discord. Hold <kbd>Esc</kbd> to leave. |
| On-screen keyboard     | The keyboard button, shown on touch devices.                                                               |
| Connection problems    | The client reconnects by itself. **Reconnect** in the toolbar forces a new connection.                     |
| Several devices        | One connection at a time: opening the desktop elsewhere moves it there. The old window offers **Take over**. |

> [!TIP]
> Set `WEB_KEYBOARD_LAYOUT` to the layout of the keyboard you type on (default `de-de-qwertz`), otherwise some characters come out wrong.
>
> Sound starts after your first click or key press, because browsers block autoplay.

## 💻 RDP clients

| Platform                  | Client                                                         | Enable                                                                     |
| ------------------------- | -------------------------------------------------------------- | -------------------------------------------------------------------------- |
| Windows                   | Remote Desktop Connection (`mstsc`) or Windows App             | *Local Resources → Remote audio*: play on this computer, record from this computer |
| macOS, iOS, iPadOS        | Windows App                                                    | Microphone redirection in the PC's settings                                |
| Android                   | Windows App                                                    | Microphone redirection in the PC's settings                                |
| Linux                     | Remmina                                                        | *Audio output mode: Local*, microphone redirection in the advanced settings |
| Linux                     | FreeRDP (see below)                                            | `/sound /microphone`                                                       |
| Windows, macOS, mobile    | Remote Desktop Manager                                         | Audio playback and audio capture redirection                               |

```bash
xfreerdp /v:localhost /u:discord /sound /microphone /dynamic-resolution /cert:tofu
```

The container uses a self-signed certificate. Your client asks you to trust it on the first connection. Compare the fingerprint with the one in the log:

```bash
docker logs discord-remote-client 2>&1 | grep fingerprint
```

To use your own certificate instead, set `TLS_CERT_FILE` and `TLS_KEY_FILE`.

## 🔧 Configuration

All settings are environment variables. With Compose, put them in `.env` (see [`.env.example`](.env.example)).

### Both variants

| Variable                           | Default                            | Description                                                                                                                                       |
| ---------------------------------- | ---------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| `TZ`                               | `Etc/UTC`                          | Time zone of the desktop session (the Compose files default to `Europe/Berlin`).                                                                  |
| `RDP_PASSWORD`                     | *(none)*                           | Password of the RDP user `discord`. **rdp:** required in Compose; if empty, a one-time password is generated and printed to the log. **web:** optional; without it, direct RDP logins are disabled. |
| `RDP_MAX_BPP`                      | `16`                               | Colour depth: `8`, `15`, `16`, `24` or `32`. Higher values look better but need more bandwidth and CPU.                                              |
| `VESKTOP_RESTART_DELAY`            | `2`                                | Seconds before Vesktop is started again after it exits (closing its window included). Crash loops back off up to 60 s.                           |
| `VESKTOP_EXTRA_FLAGS`              | *(none)*                           | Additional Vesktop/Chromium flags, e.g. `--force-device-scale-factor=1.25`.                                                                       |
| `VESKTOP_MANAGE_SETTINGS`          | `true`                             | Enforces container-friendly Vesktop settings (no tray, no hardware acceleration) and skips the first-launch wizard. `false` leaves them alone.     |
| `VENCORD_USER_DATA_DIR`            | `/home/discord/.config/vesktop`    | Vesktop profile directory.                                                                                                                        |
| `TLS_CERT_FILE`, `TLS_KEY_FILE`    | *(none)*                           | Your own certificate and key (PEM files mounted into the container) for RDP and for `WEB_TLS`. By default a self-signed certificate is generated once per volume. |
| `TLS_COMMON_NAME`                  | `discord-remote-client`            | Host name in the generated certificate.                                                                                                            |
| `XRDP_LOG_LEVEL`                   | `INFO`                             | `ERROR`, `WARNING`, `INFO` or `DEBUG`.                                                                                                            |

### Browser variant

| Variable               | Default            | Description                                                                                                                       |
| ---------------------- | ------------------ | --------------------------------------------------------------------------------------------------------------------------------- |
| `WEB_PASSWORD`         | `RDP_PASSWORD`     | Password of the web login. Required in Compose. If neither password is set, a one-time password is generated and printed to the log. |
| `WEB_PORT`             | `8080`             | Port of the web client.                                                                                                           |
| `WEB_TLS`              | `false`            | Serve HTTPS directly, with the certificate described above. A reverse proxy with a trusted certificate is usually the better choice. |
| `WEB_KEYBOARD_LAYOUT`  | `de-de-qwertz`     | Keyboard layout you type with, e.g. `en-us-qwerty`, `en-gb-qwerty` or `fr-fr-azerty` (full list below).                          |
| `WEB_AUDIO_INPUT`      | `true`             | Allow the microphone.                                                                                                             |
| `WEB_SESSION_HOURS`    | `24`               | How long a browser login stays valid.                                                                                             |
| `WEB_ALLOWED_ORIGINS`  | *(none)*           | Additional allowed page origins (comma-separated, e.g. `https://discord.example.com`), only needed if your proxy does not forward the original `Host` header. |
| `WEB_LOG_LEVEL`        | `info`             | `debug`, `info`, `warning` or `error`.                                                                                            |
| `GUACD_LOG_LEVEL`      | `info`             | `trace`, `debug`, `info`, `warning` or `error`.                                                                                   |

<details>
<summary><b>Supported keyboard layouts</b></summary>

`cs-cz-qwertz` `da-dk-qwerty` `de-ch-qwertz` `de-de-qwertz` `en-gb-qwerty` `en-us-qwerty` `es-es-qwerty` `es-latam-qwerty` `fr-be-azerty` `fr-ca-qwerty` `fr-ch-qwertz` `fr-fr-azerty` `hu-hu-qwertz` `it-it-qwerty` `ja-jp-qwerty` `no-no-qwerty` `pl-pl-qwerty` `pt-br-qwerty` `pt-pt-qwerty` `ro-ro-qwerty` `sv-se-qwerty` `tr-tr-qwerty` `failsafe`

</details>

### Ports and data

| Port       | Purpose                                                          |
| ---------- | ---------------------------------------------------------------- |
| `3389/tcp` | RDP (both variants; on `web` usable when `RDP_PASSWORD` is set). |
| `8080/tcp` | Web client (`web` variant).                                      |

Everything worth keeping is in the volume mounted at `/home/discord/.config`:

```text
vesktop/sessionData/            Discord login and cache
vesktop/settings/settings.json  Vencord and plugin settings
vesktop/settings.json           Vesktop settings
vesktop/themes/                 Vencord themes
discord-remote-client/tls/      generated TLS certificate
```

<details>
<summary><b>Backup and restore</b></summary>

```bash
docker compose stop
docker run --rm --volumes-from discord-remote-client -v "$PWD":/backup debian:bookworm-slim \
  tar -czf /backup/discord-config.tar.gz -C /home/discord .config
docker compose start
```

To restore, run the same command with `tar -xzf /backup/discord-config.tar.gz -C /home/discord` against a stopped container.

</details>

## 🔐 HTTPS and reverse proxy

Browsers only allow the microphone and automatic clipboard sync on HTTPS pages, or on `localhost`. A reverse proxy with a real certificate is the easiest way to get HTTPS. The proxy has to support WebSockets and should pass the original `Host` header.

**Caddy** (automatic Let's Encrypt certificate):

```caddyfile
discord.example.com {
    reverse_proxy 127.0.0.1:8080
}
```

**nginx:**

```nginx
location / {
    proxy_pass http://127.0.0.1:8080;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_read_timeout 1h;
    proxy_buffering off;
}
```

The client only uses relative URLs, so it also works in a sub-path. With nginx, use `location /discord/ { proxy_pass http://127.0.0.1:8080/; … }` and note the trailing slashes.

**Traefik** works with its defaults: route to port `8080` of the container.

## 🔒 Security

- Both Compose files bind the ports to `127.0.0.1`. **Do not expose port 3389 to the internet.** Use a VPN (WireGuard, Tailscale) or an SSH tunnel: `ssh -L 3389:localhost:3389 your-server`.
- Use the web variant only through HTTPS and with a strong `WEB_PASSWORD`.
  - After 8 failed logins within 15 minutes, a client address is blocked for 5 minutes. Behind a reverse proxy, that address is the proxy's.
  - Session cookies are `HttpOnly` and `SameSite=Strict`. The WebSocket only accepts the page's own origin.
- The passwords are removed from the environment at startup. The desktop session, and with it Discord, never sees them.
- Anyone signed in to the web client or the RDP session has full access to your Discord account. Treat the passwords accordingly.

## 🔄 Updating

```bash
docker compose pull
docker compose up -d
```

For the browser variant, add `-f docker-compose.web.yml` to both commands. The volume keeps your Discord login and settings.

| Tag                                   | Variant | Contents                                                     |
| ------------------------------------- | ------- | ------------------------------------------------------------ |
| `latest`, `rdp`                       | rdp     | Current `main`, rebuilt weekly with security updates          |
| `web`                                 | web     | Current `main`, rebuilt weekly with security updates          |
| `1.2.3`, `1.2`, `1`                   | rdp     | Releases (`1` and `1.2` follow the newest matching release)    |
| `1.2.3-web`, `1.2-web`, `1-web`       | web     | Releases                                                     |
| `sha-<commit>`, `sha-<commit>-web`    | both    | A specific commit of `main`                                  |

## 🧰 Troubleshooting

<details>
<summary><b>Where are the logs?</b></summary>

`docker logs discord-remote-client` shows everything: the entrypoint, xrdp, the desktop session (`[session]`), the gateway and guacd. For more detail set `XRDP_LOG_LEVEL=DEBUG`, `WEB_LOG_LEVEL=debug` or `GUACD_LOG_LEVEL=debug`. The full X server log is in the container:

```bash
docker exec discord-remote-client sh -c 'cat /home/discord/.xorgxrdp.*.log'
```

</details>

<details>
<summary><b>No sound or no microphone</b></summary>

- RDP: enable audio playback *and* recording redirection in your client (see [RDP clients](#-rdp-clients)).
- Browser: click into the page once (autoplay policy). The microphone needs HTTPS and `WEB_AUDIO_INPUT=true`, and the browser must be allowed to use it.
- The log shows `Audio ready: xrdp-sink (speaker) and xrdp-source (microphone) are the defaults.` once per session.

</details>

<details>
<summary><b>The browser connection drops right away behind a proxy</b></summary>

The proxy must forward WebSocket upgrades (`Upgrade` and `Connection` headers) and the original `Host` header. If it cannot keep the host name, list your public URL in `WEB_ALLOWED_ORIGINS`. Look for `origin … not allowed` in the log.

</details>

<details>
<summary><b>Wrong characters when typing in the browser</b></summary>

Set `WEB_KEYBOARD_LAYOUT` to the layout of your local keyboard, then reconnect.

</details>

<details>
<summary><b>Vesktop crashes or shows a blank window</b></summary>

Make sure the container has `shm_size: 512m` (Chromium needs shared memory) and at least 1 GB of RAM. Vesktop is restarted automatically; the log shows each exit with its status.

</details>

<details>
<summary><b>Missing Chinese, Japanese or Korean characters</b></summary>

Build the image with extra fonts: `docker build --build-arg EXTRA_PACKAGES="fonts-noto-cjk" --target web .`

</details>

## 🧪 Development

### Building

```bash
docker build --target rdp -t discord-remote-client:rdp .
docker build --target web -t discord-remote-client:web .
```

| Build argument                                                     | Purpose                                                                  |
| ------------------------------------------------------------------ | ------------------------------------------------------------------------ |
| `VESKTOP_VERSION`, `VESKTOP_SHA256`                                | Vesktop release (`.deb`, amd64) and its checksum                          |
| `GUACAMOLE_VERSION`, `GUACAMOLE_SERVER_SHA256`, `GUACAMOLE_COMMON_JS_SHA256` | Apache Guacamole server source and JavaScript client             |
| `PULSEAUDIO_XRDP_REF`                                              | Commit of `pulseaudio-module-xrdp`                                       |
| `EXTRA_PACKAGES`                                                   | Additional Debian packages for the runtime image                         |
| `CACHE_EPOCH`                                                      | A new value refreshes the cached package layers (CI uses the ISO week)   |

All downloads are verified against pinned SHA-256 checksums.

### Tests

Only Docker is needed:

```bash
# ShellCheck, hadolint, actionlint, JavaScript syntax, Compose files
tests/lint.sh

# Unit tests of the browser gateway
tests/unit-test.sh discord-remote-client:web

# End-to-end tests; for rdp, the web image's guacd acts as the RDP client
tests/smoke-test.sh web discord-remote-client:web
tests/smoke-test.sh rdp discord-remote-client:rdp discord-remote-client:web
```

The smoke tests start a container and open a real desktop session over the Guacamole protocol. They then check Vesktop, the audio devices, the window manager, reconnecting, a restart and a clean shutdown.

### Repository layout

```text
Dockerfile                     both variants (multi-stage: pulseaudio-xrdp, guacd, vesktop, rdp, web)
rootfs/                        files copied into the image (entrypoint, session script, configs)
web/gateway/                   browser gateway (Python, aiohttp)
web/static/                    browser client (HTML, CSS, JavaScript)
web/tests/                     gateway unit tests
tests/                         lint, unit and smoke test runners
.github/workflows/             CI/CD for self-hosted runners
```

## 🤖 CI/CD with self-hosted runners

| Workflow                                         | Runs on                                       | Does                                                                                                   |
| ------------------------------------------------ | --------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| [Test](.github/workflows/test.yml)               | pull requests, manual                         | Lint, build both variants, unit and smoke tests. Nothing is pushed.                                    |
| [Docker](.github/workflows/docker.yml)           | push to `main`, every Monday, manual          | The same checks, then pushes `latest`, `rdp`, `web` and `sha-*` to ghcr.io                            |
| [Release](.github/workflows/release.yml)         | tags `v*.*.*`, manual with a version          | The same checks, then pushes the version tags and creates the GitHub release with generated notes      |
| [Build](.github/workflows/build.yml)             | called by the workflows above                 | Builds, tests and (if asked) pushes. The pushed images are exactly the ones that were tested.          |

**Runner requirements:**

- Linux x64 self-hosted runner, version 2.327.1 or newer.
- Docker Engine 23+ (BuildKit) usable by the runner user, plus `bash`, `git` and `tar`. The Compose plugin is optional, for the Compose check.
- About 4 GB RAM and 20 GB disk for images and the build cache.
- Outbound access to Docker Hub, `deb.debian.org`, GitHub, `dlcdn.apache.org`, `repo1.maven.org` and `ghcr.io`.

**Setup:**

- Jobs run on runners with the labels `self-hosted, linux, x64`. Use other labels by setting the repository variable `RUNNER_LABELS` to a JSON array, e.g. `["self-hosted", "docker"]` (*Settings → Secrets and variables → Actions → Variables*).
- Registry login uses the job's own `GITHUB_TOKEN`; no secrets are needed. The credentials go to a temporary per-job Docker config and are removed afterwards.
- Pull requests from forks are skipped: self-hosted runners should never run untrusted code. Test those changes from a branch in this repository.
- Builds use the runner's local Docker build cache. Test containers and images are removed after every job, also when a job is cancelled.
- After the first push, set the package visibility under *Packages → discord-remote-client → Package settings* if the images should be public.

**Releasing:**

```bash
git tag -a v1.0.0 -m "Discord Remote Client 1.0.0"
git push origin v1.0.0
```

Or use *Actions → Release → Run workflow* with a version: the tag is created only after the images have passed the tests. Versions with a suffix (`v1.1.0-rc.1`) become pre-releases and only get their exact tag.

## 🙏 Credits

This project builds on [Vesktop](https://github.com/Vencord/Vesktop) and [Vencord](https://github.com/Vendicated/Vencord), [xrdp](https://github.com/neutrinolabs/xrdp), [xorgxrdp](https://github.com/neutrinolabs/xorgxrdp) and [pulseaudio-module-xrdp](https://github.com/neutrinolabs/pulseaudio-module-xrdp), [Apache Guacamole](https://guacamole.apache.org), [aiohttp](https://github.com/aio-libs/aiohttp), [Openbox](http://openbox.org) and [Debian](https://www.debian.org).

> [!NOTE]
> This project is not affiliated with Discord Inc. Vesktop is a third-party client. Discord's Terms of Service do not allow client modifications such as Vencord, so use it at your own risk.
