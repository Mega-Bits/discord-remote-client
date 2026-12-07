# syntax=docker/dockerfile:1
#
# Discord Remote Client - Vesktop (Discord + Vencord) in a container.
#
# Two image variants are built from this file:
#
#   rdp  Remote Desktop clients (Remote Desktop Manager, mstsc, Windows App, Remmina, FreeRDP)
#        docker build --target rdp -t discord-remote-client:rdp .
#
#   web  Any modern browser (Apache Guacamole gateway on top of the rdp variant)
#        docker build --target web -t discord-remote-client:web .
#
# `docker build .` without --target produces the rdp variant.

ARG BASE_IMAGE=debian:bookworm-slim

# ---------------------------------------------------------------------------
# PulseAudio modules for xrdp (speaker + microphone redirection)
# ---------------------------------------------------------------------------
FROM ${BASE_IMAGE} AS pulseaudio-xrdp

ARG PULSEAUDIO_XRDP_REF=c27d5395a15b75dd2cd199b6938d4994e6f173fb
ARG DEBIAN_FRONTEND=noninteractive

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# The modules have to be compiled against the configured source tree of the
# exact PulseAudio version that ships with the distribution.
# hadolint ignore=DL3003
RUN set -eux; \
    sed -i 's/^Types: deb$/Types: deb deb-src/' /etc/apt/sources.list.d/debian.sources; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
        autoconf automake build-essential ca-certificates dpkg-dev git \
        libpulse-dev libtool meson ninja-build pkg-config; \
    apt-get build-dep -y pulseaudio; \
    mkdir -p /build; \
    cd /build; \
    apt-get source pulseaudio; \
    PULSE_DIR="$(find /build -mindepth 1 -maxdepth 1 -type d -name 'pulseaudio-*' | head -n 1)"; \
    test -n "$PULSE_DIR"; \
    (cd "$PULSE_DIR" && meson setup build -Ddoxygen=false -Dman=false -Dtests=false); \
    git init -q /build/pulseaudio-module-xrdp; \
    cd /build/pulseaudio-module-xrdp; \
    git fetch -q --depth 1 https://github.com/neutrinolabs/pulseaudio-module-xrdp.git "$PULSEAUDIO_XRDP_REF"; \
    git checkout -q FETCH_HEAD; \
    ./bootstrap; \
    ./configure --prefix=/usr --sysconfdir=/etc \
        PULSE_DIR="$PULSE_DIR" PULSE_CONFIG_DIR="$PULSE_DIR/build"; \
    make -j"$(nproc)"; \
    make install-strip DESTDIR=/out; \
    rm -rf /out/etc/xdg/autostart; \
    find /out -name '*.la' -delete

# ---------------------------------------------------------------------------
# Apache Guacamole proxy daemon (guacd), RDP protocol only - web variant
# ---------------------------------------------------------------------------
FROM ${BASE_IMAGE} AS guacd

ARG GUACAMOLE_VERSION=1.6.0
ARG GUACAMOLE_SERVER_SHA256=8bc45675da96d7b6f39728160181e3d4ff3c08f460f6d26de5805b642bf13f2b
ARG GUACAMOLE_COMMON_JS_SHA256=718cde229cfa601c52ddc201afe3f3ed951b8b756957387776d0c460786f0448
ARG DEBIAN_FRONTEND=noninteractive

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# hadolint ignore=DL3003
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
        build-essential ca-certificates curl freerdp2-dev libcairo2-dev \
        libjpeg62-turbo-dev libpng-dev libssl-dev libtool-bin libwebp-dev \
        unzip uuid-dev; \
    mkdir -p /build; \
    cd /build; \
    for mirror in https://dlcdn.apache.org https://archive.apache.org/dist; do \
        curl -fsSL --retry 3 -o server.tar.gz \
            "$mirror/guacamole/${GUACAMOLE_VERSION}/source/guacamole-server-${GUACAMOLE_VERSION}.tar.gz" && break; \
    done; \
    echo "${GUACAMOLE_SERVER_SHA256}  server.tar.gz" | sha256sum -c -; \
    tar -xzf server.tar.gz; \
    cd "guacamole-server-${GUACAMOLE_VERSION}"; \
    ./configure \
        --prefix=/usr/local \
        --disable-static \
        --disable-guacenc \
        --disable-guaclog \
        --disable-kubernetes \
        --with-rdp \
        --with-ssl \
        --with-webp \
        --without-pango \
        --without-pulse \
        --without-ssh \
        --without-telnet \
        --without-terminal \
        --without-vnc \
        --without-vorbis \
        --without-websockets \
        --without-libavcodec \
        --without-libavformat \
        --without-libavutil \
        --without-libswscale; \
    make -j"$(nproc)"; \
    make install-strip DESTDIR=/out; \
    find /out -name '*.la' -delete; \
    rm -rf /out/usr/local/include /out/usr/local/share; \
    cd /build; \
    curl -fsSL --retry 3 -o common-js.zip \
        "https://repo1.maven.org/maven2/org/apache/guacamole/guacamole-common-js/${GUACAMOLE_VERSION}/guacamole-common-js-${GUACAMOLE_VERSION}.zip"; \
    echo "${GUACAMOLE_COMMON_JS_SHA256}  common-js.zip" | sha256sum -c -; \
    unzip -q common-js.zip; \
    install -D -m 0644 guacamole-common-js/all.min.js \
        /out/opt/discord-remote-client/web/static/vendor/guacamole-common-js/all.min.js

# ---------------------------------------------------------------------------
# Vesktop package, verified by checksum (bind-mounted, never stored in a layer)
# ---------------------------------------------------------------------------
FROM ${BASE_IMAGE} AS vesktop

ARG VESKTOP_VERSION=1.6.7
ARG VESKTOP_SHA256=0204a3fcf8861d11debf72a9be70423d2dca6d4698766b6fda7cfe39beea6a61
ARG DEBIAN_FRONTEND=noninteractive

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends ca-certificates curl; \
    curl -fsSL --retry 3 -o /vesktop.deb \
        "https://github.com/Vencord/Vesktop/releases/download/v${VESKTOP_VERSION}/vesktop_${VESKTOP_VERSION}_amd64.deb"; \
    echo "${VESKTOP_SHA256}  /vesktop.deb" | sha256sum -c -

# ---------------------------------------------------------------------------
# Runtime: rdp variant
# ---------------------------------------------------------------------------
FROM ${BASE_IMAGE} AS rdp

ARG VESKTOP_VERSION=1.6.7
ARG EXTRA_PACKAGES=""
ARG DEBIAN_FRONTEND=noninteractive
# A new value invalidates the cached package layers below (and the web variant
# on top of them). CI passes the ISO week, so the weekly rebuild picks up the
# latest Debian security updates.
ARG CACHE_EPOCH=0

LABEL org.opencontainers.image.title="Discord Remote Client" \
      org.opencontainers.image.description="Vesktop (Discord + Vencord) in a container - remote access with any RDP client" \
      org.opencontainers.image.source="https://github.com/mega-bits/discord-remote-client" \
      org.opencontainers.image.base.name="docker.io/library/debian:bookworm-slim" \
      io.github.mega-bits.discord-remote-client.variant="rdp" \
      io.github.mega-bits.discord-remote-client.vesktop="${VESKTOP_VERSION}"

ENV REMOTE_CLIENT_VARIANT=rdp \
    LANG=C.UTF-8

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

RUN --mount=type=bind,from=vesktop,source=/vesktop.deb,target=/tmp/vesktop.deb \
    set -eux; \
    apt-get update; \
    # shellcheck disable=SC2086
    apt-get install -y --no-install-recommends \
        ca-certificates \
        dbus \
        fonts-liberation \
        fonts-noto-color-emoji \
        jq \
        libasound2 \
        libsecret-1-0 \
        openbox \
        openssl \
        procps \
        pulseaudio \
        pulseaudio-utils \
        tini \
        tzdata \
        wmctrl \
        xauth \
        xorgxrdp \
        xrdp \
        /tmp/vesktop.deb \
        ${EXTRA_PACKAGES}; \
    rm -rf /var/lib/apt/lists/* /var/cache/apt/*; \
    # Vesktop's in-app updater cannot replace a package inside a container and
    # would open its updater window on every start. Without this marker file
    # electron-updater falls back to its AppImage backend, which stays inactive.
    # Updates ship with new image builds instead.
    rm -f /opt/Vesktop/resources/package-type; \
    VESKTOP_BIN="$(readlink -f "$(command -v vesktop)")"; \
    if ldd "$VESKTOP_BIN" | grep 'not found'; then \
        echo "Vesktop has unresolved shared-library dependencies." >&2; \
        exit 1; \
    fi; \
    useradd --create-home --uid 1000 --shell /bin/bash discord

COPY --from=pulseaudio-xrdp /out/ /

COPY --chmod=0755 rootfs/usr/local/bin/ /usr/local/bin/
COPY --chmod=0755 rootfs/usr/local/libexec/discord-remote-client/ /usr/local/libexec/discord-remote-client/
COPY --chmod=0755 rootfs/etc/xrdp/startwm.sh /etc/xrdp/startwm.sh
COPY rootfs/usr/local/lib/discord-remote-client/ /usr/local/lib/discord-remote-client/
COPY rootfs/etc/discord-remote-client/ /etc/discord-remote-client/

# Static xrdp tuning for CPU-only servers; runtime values are applied by the entrypoint.
RUN set -eux; \
    sed -ri \
        -e 's/^security_layer=.*/security_layer=tls/' \
        -e 's/^allow_multimon=.*/allow_multimon=false/' \
        -e 's/^bitmap_cache=.*/bitmap_cache=true/' \
        -e 's/^bitmap_compression=.*/bitmap_compression=true/' \
        -e 's/^bulk_compression=.*/bulk_compression=true/' \
        -e 's/^use_fastpath=.*/use_fastpath=both/' \
        -e 's/^#?ls_title=.*/ls_title=Discord Remote Client/' \
        -e 's|^LogFile=.*|LogFile=/dev/null|' \
        -e 's/^EnableSyslog=.*/EnableSyslog=false/' \
        -e 's/^#?EnableConsole=.*/EnableConsole=true/' \
        -e 's/^#?ConsoleLevel=.*/ConsoleLevel=INFO/' \
        /etc/xrdp/xrdp.ini; \
    # Offer only the Xorg session in the xrdp login dialog.
    awk '/^\[/ { keep = ($0 !~ /^\[(Xvnc|neutrinordp-any)\]$/) } keep' \
        /etc/xrdp/xrdp.ini > /etc/xrdp/xrdp.ini.new; \
    mv /etc/xrdp/xrdp.ini.new /etc/xrdp/xrdp.ini; \
    sed -ri \
        -e 's/^EnableUserWindowManager=.*/EnableUserWindowManager=false/' \
        -e 's/^AllowRootLogin=.*/AllowRootLogin=false/' \
        -e 's/^MaxSessions=.*/MaxSessions=1/' \
        -e 's/^KillDisconnected=.*/KillDisconnected=false/' \
        -e 's/^Policy=.*/Policy=Default/' \
        -e 's|^LogFile=.*|LogFile=/dev/null|' \
        -e 's/^EnableSyslog=.*/EnableSyslog=false/' \
        -e 's/^#?EnableConsole=.*/EnableConsole=true/' \
        -e 's/^#?ConsoleLevel=.*/ConsoleLevel=INFO/' \
        -e 's/^#?EnableFuseMount=.*/EnableFuseMount=false/' \
        -e 's|^param=/usr/lib/xorg/Xorg$|param=/usr/local/libexec/discord-remote-client/Xorg|' \
        /etc/xrdp/sesman.ini; \
    grep -q '^security_layer=tls$' /etc/xrdp/xrdp.ini; \
    grep -q '^MaxSessions=1$' /etc/xrdp/sesman.ini; \
    grep -q '^EnableFuseMount=false$' /etc/xrdp/sesman.ini; \
    grep -q '^param=/usr/local/libexec/discord-remote-client/Xorg$' /etc/xrdp/sesman.ini; \
    if grep -q '^\[Xvnc\]' /etc/xrdp/xrdp.ini; then exit 1; fi; \
    test -x /usr/libexec/pulseaudio-module-xrdp/load_pa_modules.sh; \
    test -n "$(find /usr/lib -name 'module-xrdp-sink.so')"; \
    test -n "$(find /usr/lib -name 'module-xrdp-source.so')"; \
    mkdir -p /run/discord-remote-client

EXPOSE 3389

HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --start-interval=2s --retries=3 \
    CMD ["/usr/local/bin/healthcheck"]

ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/entrypoint.sh"]

# ---------------------------------------------------------------------------
# Runtime: web variant (browser access through Apache Guacamole)
# ---------------------------------------------------------------------------
FROM rdp AS web

ARG GUACAMOLE_VERSION=1.6.0
ARG DEBIAN_FRONTEND=noninteractive

LABEL org.opencontainers.image.description="Vesktop (Discord + Vencord) in a container - remote access from any browser" \
      io.github.mega-bits.discord-remote-client.variant="web" \
      io.github.mega-bits.discord-remote-client.guacamole="${GUACAMOLE_VERSION}"

ENV REMOTE_CLIENT_VARIANT=web

RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
        libcairo2 \
        libfreerdp-client2-2 \
        libfreerdp2-2 \
        libjpeg62-turbo \
        libpng16-16 \
        libssl3 \
        libuuid1 \
        libwebp7 \
        libwinpr2-2 \
        python3 \
        python3-aiohttp; \
    rm -rf /var/lib/apt/lists/* /var/cache/apt/*; \
    useradd --system --home-dir /var/lib/guacamole --create-home --shell /usr/sbin/nologin guacamole

COPY --from=guacd /out/ /
COPY web/gateway/ /opt/discord-remote-client/web/gateway/
COPY web/static/ /opt/discord-remote-client/web/static/

RUN set -eux; \
    ldconfig; \
    for lib in /usr/local/sbin/guacd /usr/local/lib/libguac*.so* \
               /usr/lib/*/freerdp2/libgua*.so; do \
        if ldd "$lib" | grep 'not found'; then \
            echo "Unresolved shared-library dependencies in $lib" >&2; \
            exit 1; \
        fi; \
    done; \
    /usr/local/sbin/guacd -v; \
    python3 -c 'import aiohttp; print("aiohttp", aiohttp.__version__)'; \
    python3 -m compileall -q /opt/discord-remote-client/web/gateway; \
    test -s /opt/discord-remote-client/web/static/vendor/guacamole-common-js/all.min.js

EXPOSE 8080

# ---------------------------------------------------------------------------
# Default target: rdp
# ---------------------------------------------------------------------------
FROM rdp
