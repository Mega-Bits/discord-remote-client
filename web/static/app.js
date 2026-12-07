/*
 * Discord Remote Client - browser client.
 *
 * Talks to the gateway's JSON API for login and opens a Guacamole WebSocket
 * tunnel (relative URL "tunnel") that ends at guacd, which drives the local
 * RDP session running Vesktop.
 */
(function () {
    'use strict';

    // -----------------------------------------------------------------------
    // Translations
    // -----------------------------------------------------------------------

    const STRINGS = {
        en: {
            title: 'Discord Remote Client',
            loginSubtitle: 'Sign in to open your Vesktop desktop.',
            password: 'Password',
            showPassword: 'Show password',
            hidePassword: 'Hide password',
            signIn: 'Sign in',
            insecureHint: 'Use HTTPS to enable the microphone and clipboard sync.',
            footer: 'Vesktop in a container',
            errorInvalidPassword: 'Wrong password.',
            errorTooMany: 'Too many failed attempts. Try again in {seconds} s.',
            errorUnreachable: 'The server is not reachable.',
            errorGeneric: 'Sign-in failed (HTTP {status}).',
            errorLibrary: 'The Guacamole client library could not be loaded.',
            toolbar: 'Session toolbar',
            showToolbar: 'Show toolbar',
            statusConnecting: 'Connecting…',
            statusConnected: 'Connected',
            statusUnstable: 'Unstable connection',
            statusDisconnected: 'Disconnected',
            micMute: 'Mute microphone',
            micUnmute: 'Unmute microphone',
            micMuted: 'Microphone muted',
            micOn: 'Microphone on',
            micNeedsHttps: 'The microphone needs HTTPS',
            micUnsupported: 'This browser cannot record audio',
            clipboard: 'Clipboard',
            clipboardPlaceholder: 'Clipboard of the remote session',
            clipboardHint: 'Text copied in the remote session appears here. Text you enter here is sent to the remote clipboard.',
            clipboardSend: 'Send to remote',
            clipboardCopy: 'Copy to this device',
            clipboardSent: 'Sent to the remote clipboard',
            clipboardCopied: 'Copied to this device',
            clipboardCopyFailed: 'Copying failed - select the text and copy it manually',
            keyboard: 'On-screen keyboard',
            fullscreen: 'Full screen',
            exitFullscreen: 'Exit full screen',
            reconnect: 'Reconnect',
            reconnectNow: 'Reconnect now',
            takeOver: 'Take over',
            signOut: 'Sign out',
            close: 'Close',
            overlayConnecting: 'Connecting to your desktop…',
            overlayReconnectingTitle: 'Connection lost',
            overlayReconnecting: 'Reconnecting in {seconds} s (attempt {attempt} of {max})…',
            overlayDisconnectedTitle: 'Disconnected',
            overlayConflictTitle: 'Opened somewhere else',
            overlayConflict: 'The desktop is now in use in another window or on another device.',
            disconnectedClean: 'The connection was closed.',
            errClosed: 'The remote session was closed.',
            errTimeout: 'The remote session timed out.',
            errUpstream: 'The desktop session is not reachable.',
            errServer: 'The gateway reported an internal error.',
            errUnauthorized: 'Your login has expired. Please sign in again.',
            errRdpAuth: 'The desktop session rejected the internal login.',
            errGeneric: 'The connection was closed (code {code}).',
        },
        de: {
            loginSubtitle: 'Melde dich an, um deinen Vesktop-Desktop zu öffnen.',
            password: 'Passwort',
            showPassword: 'Passwort anzeigen',
            hidePassword: 'Passwort verbergen',
            signIn: 'Anmelden',
            insecureHint: 'Mit HTTPS funktionieren Mikrofon und Zwischenablage-Abgleich.',
            footer: 'Vesktop im Container',
            errorInvalidPassword: 'Falsches Passwort.',
            errorTooMany: 'Zu viele Fehlversuche. Versuche es in {seconds} s erneut.',
            errorUnreachable: 'Der Server ist nicht erreichbar.',
            errorGeneric: 'Anmeldung fehlgeschlagen (HTTP {status}).',
            errorLibrary: 'Die Guacamole-Bibliothek konnte nicht geladen werden.',
            toolbar: 'Sitzungsleiste',
            showToolbar: 'Leiste anzeigen',
            statusConnecting: 'Verbinde…',
            statusConnected: 'Verbunden',
            statusUnstable: 'Instabile Verbindung',
            statusDisconnected: 'Getrennt',
            micMute: 'Mikrofon stummschalten',
            micUnmute: 'Mikrofon einschalten',
            micMuted: 'Mikrofon stumm',
            micOn: 'Mikrofon an',
            micNeedsHttps: 'Das Mikrofon braucht HTTPS',
            micUnsupported: 'Dieser Browser kann kein Audio aufnehmen',
            clipboard: 'Zwischenablage',
            clipboardPlaceholder: 'Zwischenablage der Remote-Sitzung',
            clipboardHint: 'In der Remote-Sitzung kopierter Text erscheint hier. Was du hier eingibst, landet in der Remote-Zwischenablage.',
            clipboardSend: 'An Remote senden',
            clipboardCopy: 'Auf dieses Gerät kopieren',
            clipboardSent: 'An die Remote-Zwischenablage gesendet',
            clipboardCopied: 'Auf dieses Gerät kopiert',
            clipboardCopyFailed: 'Kopieren fehlgeschlagen - markiere den Text und kopiere ihn manuell',
            keyboard: 'Bildschirmtastatur',
            fullscreen: 'Vollbild',
            exitFullscreen: 'Vollbild beenden',
            reconnect: 'Neu verbinden',
            reconnectNow: 'Jetzt verbinden',
            takeOver: 'Übernehmen',
            signOut: 'Abmelden',
            close: 'Schließen',
            overlayConnecting: 'Verbinde mit deinem Desktop…',
            overlayReconnectingTitle: 'Verbindung unterbrochen',
            overlayReconnecting: 'Neuer Versuch in {seconds} s (Versuch {attempt} von {max})…',
            overlayDisconnectedTitle: 'Getrennt',
            overlayConflictTitle: 'Woanders geöffnet',
            overlayConflict: 'Der Desktop wird jetzt in einem anderen Fenster oder auf einem anderen Gerät verwendet.',
            disconnectedClean: 'Die Verbindung wurde beendet.',
            errClosed: 'Die Remote-Sitzung wurde beendet.',
            errTimeout: 'Die Remote-Sitzung ist abgelaufen.',
            errUpstream: 'Die Desktop-Sitzung ist nicht erreichbar.',
            errServer: 'Das Gateway meldet einen internen Fehler.',
            errUnauthorized: 'Deine Anmeldung ist abgelaufen. Bitte melde dich erneut an.',
            errRdpAuth: 'Die Desktop-Sitzung hat die interne Anmeldung abgelehnt.',
            errGeneric: 'Die Verbindung wurde getrennt (Code {code}).',
        },
    };

    const LANG = (navigator.languages && navigator.languages.length ? navigator.languages : [navigator.language || 'en'])
        .map((tag) => String(tag).slice(0, 2).toLowerCase())
        .find((code) => Object.prototype.hasOwnProperty.call(STRINGS, code)) || 'en';

    function t(key, vars) {
        const template = STRINGS[LANG][key] || STRINGS.en[key] || key;
        return template.replace(/\{(\w+)\}/g, (match, name) =>
            vars && Object.prototype.hasOwnProperty.call(vars, name) ? String(vars[name]) : match);
    }

    function setLabel(element, text) {
        element.setAttribute('aria-label', text);
        element.title = text;
    }

    function translatePage() {
        document.documentElement.lang = LANG;
        document.querySelectorAll('[data-i18n]').forEach((element) => {
            element.textContent = t(element.dataset.i18n);
        });
        document.querySelectorAll('[data-i18n-label]').forEach((element) => {
            setLabel(element, t(element.dataset.i18nLabel));
        });
        document.querySelectorAll('[data-i18n-placeholder]').forEach((element) => {
            element.placeholder = t(element.dataset.i18nPlaceholder);
        });
    }

    if (typeof window.Guacamole === 'undefined') {
        const message = document.createElement('p');
        message.className = 'noscript';
        message.textContent = t('errorLibrary');
        document.body.replaceChildren(message);
        return;
    }

    // -----------------------------------------------------------------------
    // Elements and small helpers
    // -----------------------------------------------------------------------

    const $ = (id) => document.getElementById(id);
    const ui = {
        login: $('login'),
        loginForm: $('login-form'),
        password: $('password'),
        reveal: $('reveal'),
        loginError: $('login-error'),
        loginSubmit: $('login-submit'),
        insecureHint: $('insecure-hint'),
        version: $('version'),
        session: $('session'),
        display: $('display'),
        toolbar: $('toolbar'),
        toolbarHandle: $('toolbar-handle'),
        status: $('status'),
        statusText: $('status-text'),
        mic: $('btn-mic'),
        clipboardButton: $('btn-clipboard'),
        keyboardButton: $('btn-keyboard'),
        fullscreenButton: $('btn-fullscreen'),
        reconnectButton: $('btn-reconnect'),
        logoutButton: $('btn-logout'),
        clipboardPanel: $('clipboard-panel'),
        clipboardText: $('clipboard-text'),
        clipboardClose: $('clipboard-close'),
        clipboardCopy: $('clipboard-copy'),
        clipboardSend: $('clipboard-send'),
        overlay: $('overlay'),
        overlaySpinner: $('overlay-spinner'),
        overlayTitle: $('overlay-title'),
        overlayText: $('overlay-text'),
        overlayActions: $('overlay-actions'),
        overlayReconnect: $('overlay-reconnect'),
        overlayLogout: $('overlay-logout'),
        toast: $('toast'),
    };

    const COARSE_POINTER = window.matchMedia('(hover: none) and (pointer: coarse)').matches;

    function storageGet(key) {
        try {
            return window.localStorage.getItem(key);
        } catch (error) {
            return null;
        }
    }

    function storageSet(key, value) {
        try {
            window.localStorage.setItem(key, value);
        } catch (error) {
            /* private mode */
        }
    }

    function setIcon(button, id) {
        button.querySelector('use').setAttribute('href', id);
    }

    let toastTimer = null;

    function toast(message) {
        ui.toast.textContent = message;
        ui.toast.hidden = false;
        window.clearTimeout(toastTimer);
        toastTimer = window.setTimeout(() => {
            ui.toast.hidden = true;
        }, 2600);
    }

    async function api(path, body) {
        const options = { credentials: 'same-origin', cache: 'no-store', headers: {} };
        if (body !== undefined) {
            options.method = 'POST';
            options.headers['Content-Type'] = 'application/json';
            options.body = JSON.stringify(body);
        }
        const response = await fetch(path, options);
        let data = {};
        try {
            data = await response.json();
        } catch (error) {
            /* not JSON */
        }
        return { status: response.status, data };
    }

    // -----------------------------------------------------------------------
    // Login
    // -----------------------------------------------------------------------

    let serverInfo = { authenticated: false, audioInput: true, keyboardLayout: '', version: '' };

    function showLogin(message) {
        ui.session.hidden = true;
        ui.login.hidden = false;
        ui.insecureHint.hidden = window.isSecureContext;
        document.title = t('title');
        setLoginError(message);
        window.setTimeout(() => ui.password.focus(), 0);
    }

    function setLoginError(message) {
        ui.loginError.textContent = message || '';
        ui.loginError.hidden = !message;
    }

    function shake(element) {
        element.classList.remove('shake');
        void element.offsetWidth; // restart the animation
        element.classList.add('shake');
    }

    async function submitLogin(event) {
        event.preventDefault();
        unlockAudio();
        const password = ui.password.value;
        if (!password) {
            shake(ui.loginForm);
            ui.password.focus();
            return;
        }
        ui.loginSubmit.disabled = true;
        ui.loginSubmit.classList.add('busy');
        setLoginError('');
        try {
            const { status, data } = await api('api/login', { password });
            if (status === 200) {
                ui.password.value = '';
                startSession();
                return;
            }
            if (status === 401) {
                setLoginError(t('errorInvalidPassword'));
            } else if (status === 429) {
                setLoginError(t('errorTooMany', { seconds: data.retryAfter || 60 }));
            } else {
                setLoginError(t('errorGeneric', { status }));
            }
            shake(ui.loginForm);
            ui.password.select();
        } catch (error) {
            setLoginError(t('errorUnreachable'));
        } finally {
            ui.loginSubmit.disabled = false;
            ui.loginSubmit.classList.remove('busy');
        }
    }

    function toggleReveal() {
        const show = ui.password.type === 'password';
        ui.password.type = show ? 'text' : 'password';
        ui.reveal.setAttribute('aria-pressed', String(show));
        setIcon(ui.reveal, show ? '#i-eye-off' : '#i-eye');
        setLabel(ui.reveal, t(show ? 'hidePassword' : 'showPassword'));
        ui.password.focus();
    }

    // -----------------------------------------------------------------------
    // Connection
    // -----------------------------------------------------------------------

    const Code = Guacamole.Status.Code;
    const MAX_RETRIES = 5;
    const MIC_MIMETYPE = 'audio/L16;rate=44100,channels=2';
    // Errors that usually go away on their own (network, restarting services).
    const RETRYABLE = new Set([
        Code.SERVER_ERROR,
        Code.SERVER_BUSY,
        Code.UPSTREAM_TIMEOUT,
        Code.UPSTREAM_ERROR,
        Code.UPSTREAM_NOT_FOUND,
        Code.UPSTREAM_UNAVAILABLE,
    ]);

    let client = null;
    let clientState = Guacamole.Client.State.IDLE;
    let generation = 0;
    let connected = false;
    let failed = false;
    let retries = 0;
    let retryTimer = null;
    let countdownTimer = null;
    let localCursor = false;
    let lastSize = { width: 0, height: 0 };
    let resizeTimer = null;
    let imageTypes = ['image/png', 'image/jpeg'];
    let sessionReady = false;

    function startSession() {
        ui.login.hidden = true;
        ui.session.hidden = false;
        if (!sessionReady) {
            sessionReady = true;
            setupInput();
            setupSessionUi();
        }
        retries = 0;
        connect();
    }

    function clearTimers() {
        window.clearTimeout(retryTimer);
        window.clearInterval(countdownTimer);
        retryTimer = null;
        countdownTimer = null;
    }

    function disposeClient() {
        const old = client;
        client = null;
        connected = false;
        generation += 1; // events of the old client are ignored from now on
        if (old) {
            try {
                old.disconnect();
            } catch (error) {
                /* already closed */
            }
        }
        releaseMicrophone();
    }

    function displaySize() {
        const rect = ui.display.getBoundingClientRect();
        let width = Math.max(320, Math.floor(rect.width));
        width -= width % 2; // RDP display updates need an even width
        const height = Math.max(240, Math.floor(rect.height));
        return { width, height };
    }

    function timezone() {
        try {
            return Intl.DateTimeFormat().resolvedOptions().timeZone || '';
        } catch (error) {
            return '';
        }
    }

    function connect() {
        clearTimers();
        disposeClient();
        const id = ++generation;
        failed = false;
        clientState = Guacamole.Client.State.IDLE;
        setStatus('connecting');
        showOverlay({ title: t('overlayConnecting'), spinner: true });

        const tunnel = new Guacamole.WebSocketTunnel('tunnel');
        const guac = new Guacamole.Client(tunnel);
        client = guac;

        const display = guac.getDisplay();
        const element = display.getElement();
        ui.display.replaceChildren(element);
        localCursor = false;
        display.showCursor(false); // shown again on the first mouse movement

        const mouse = new Guacamole.Mouse(element);
        mouse.onEach(['mousedown', 'mousemove', 'mouseup'], (event) => {
            if (event.type === 'mousedown') {
                focusInput();
            }
            display.showCursor(!localCursor);
            guac.sendMouseState(event.state, true);
        });
        mouse.on('mouseout', () => display.showCursor(false));

        const touch = new Guacamole.Mouse.Touchscreen(element);
        touch.onEach(['mousedown', 'mousemove', 'mouseup'], (event) => {
            display.showCursor(false);
            guac.sendMouseState(event.state, true);
        });

        display.oncursor = (canvas, x, y) => {
            localCursor = mouse.setCursor(canvas, x, y);
        };
        display.onresize = rescale;

        guac.onstatechange = (state) => {
            if (id !== generation) {
                return;
            }
            clientState = state;
            if (state === Guacamole.Client.State.CONNECTED) {
                onConnected(guac);
            } else if (state === Guacamole.Client.State.DISCONNECTED) {
                onDisconnected();
            }
        };
        guac.onerror = (status) => {
            if (id === generation) {
                fail(status);
            }
        };
        guac.onclipboard = receiveClipboard;

        tunnel.onerror = (status) => {
            if (id === generation) {
                fail(status);
            }
        };
        tunnel.onstatechange = (state) => {
            if (id !== generation) {
                return;
            }
            if (state === Guacamole.Tunnel.State.UNSTABLE && connected) {
                setStatus('unstable');
            } else if (state === Guacamole.Tunnel.State.OPEN && connected) {
                setStatus('connected');
            } else if (state === Guacamole.Tunnel.State.CLOSED
                && clientState !== Guacamole.Client.State.DISCONNECTING
                && clientState !== Guacamole.Client.State.DISCONNECTED) {
                // Closed without an error instruction, e.g. guacd went away.
                fail(new Guacamole.Status(Code.UPSTREAM_ERROR, 'Tunnel closed'));
            }
        };

        const size = displaySize();
        lastSize = size;
        const params = new URLSearchParams();
        params.set('width', String(size.width));
        params.set('height', String(size.height));
        params.set('dpi', '96');
        const zone = timezone();
        if (zone) {
            params.set('timezone', zone);
        }
        imageTypes.forEach((type) => params.append('image', type));
        Guacamole.AudioPlayer.getSupportedTypes().forEach((type) => params.append('audio', type));

        try {
            guac.connect(params.toString());
        } catch (status) {
            fail(status);
        }
    }

    function onConnected(guac) {
        connected = true;
        retries = 0;
        hideOverlay();
        setStatus('connected');
        rescale();
        sendSizeIfChanged();
        focusInput();
        showToolbar(2500);
        requestAudioInput(guac);
        syncLocalClipboard();
    }

    function onDisconnected() {
        if (failed) {
            return;
        }
        // guacd ended the connection without an error.
        failed = true;
        disposeClient();
        setStatus('disconnected');
        showOverlay({ title: t('overlayDisconnectedTitle'), text: t('disconnectedClean'), actions: true });
    }

    function fail(status) {
        if (failed) {
            return;
        }
        failed = true;
        disposeClient();
        setStatus('disconnected');
        const code = status && typeof status.code === 'number' && !Number.isNaN(status.code)
            ? status.code
            : Code.SERVER_ERROR;
        handleFailure(code);
    }

    async function handleFailure(code) {
        if (code === Code.CLIENT_UNAUTHORIZED || code === Code.CLIENT_FORBIDDEN) {
            // Either the web login expired (shows the login form) or the RDP
            // server rejected the gateway's internal credentials.
            if (await ensureAuthenticated()) {
                showOverlay({ title: t('overlayDisconnectedTitle'), text: t('errRdpAuth'), actions: true });
            }
            return;
        }
        if (code === Code.SESSION_CONFLICT) {
            showOverlay({
                title: t('overlayConflictTitle'),
                text: t('overlayConflict'),
                actions: true,
                reconnectLabel: t('takeOver'),
            });
            return;
        }
        if (RETRYABLE.has(code) && retries < MAX_RETRIES) {
            scheduleRetry();
            return;
        }
        showOverlay({ title: t('overlayDisconnectedTitle'), text: describe(code), actions: true });
    }

    function scheduleRetry() {
        retries += 1;
        let remaining = Math.min(2 ** (retries - 1), 16);
        const render = () => showOverlay({
            title: t('overlayReconnectingTitle'),
            text: t('overlayReconnecting', { seconds: remaining, attempt: retries, max: MAX_RETRIES }),
            spinner: true,
            actions: true,
            reconnectLabel: t('reconnectNow'),
        });
        render();
        countdownTimer = window.setInterval(() => {
            remaining = Math.max(remaining - 1, 1);
            render();
        }, 1000);
        retryTimer = window.setTimeout(async () => {
            clearTimers();
            if (await ensureAuthenticated()) {
                connect();
            }
        }, remaining * 1000);
    }

    /** Returns false (and shows the login form) if the login has expired. */
    async function ensureAuthenticated() {
        try {
            const { status, data } = await api('api/session');
            if (status === 200) {
                serverInfo = data;
                if (!data.authenticated) {
                    clearTimers();
                    disposeClient();
                    showLogin(t('errUnauthorized'));
                    return false;
                }
            }
        } catch (error) {
            /* gateway unreachable: the next attempt reports it */
        }
        return true;
    }

    function describe(code) {
        switch (code) {
            case Code.SESSION_CLOSED:
                return t('errClosed');
            case Code.SESSION_TIMEOUT:
                return t('errTimeout');
            case Code.SERVER_BUSY:
            case Code.UPSTREAM_TIMEOUT:
            case Code.UPSTREAM_ERROR:
            case Code.UPSTREAM_NOT_FOUND:
            case Code.UPSTREAM_UNAVAILABLE:
                return t('errUpstream');
            case Code.SERVER_ERROR:
                return t('errServer');
            default:
                return t('errGeneric', { code: '0x' + code.toString(16).toUpperCase().padStart(4, '0') });
        }
    }

    function reconnect() {
        retries = 0;
        connect();
    }

    async function logout() {
        clearTimers();
        disposeClient();
        try {
            await api('api/logout', {});
        } catch (error) {
            /* the reload shows the login form either way */
        }
        window.location.reload();
    }

    // -----------------------------------------------------------------------
    // Display scaling and resizing
    // -----------------------------------------------------------------------

    function rescale() {
        if (!client) {
            return;
        }
        const display = client.getDisplay();
        const width = display.getWidth();
        const height = display.getHeight();
        if (!width || !height) {
            return;
        }
        const rect = ui.display.getBoundingClientRect();
        const fit = Math.min(rect.width / width, rect.height / height);
        if (!Number.isFinite(fit) || fit <= 0) {
            return;
        }
        // Keep 1:1 pixels when the remote size matches the window (sharp text).
        display.scale(fit >= 1 && fit < 1.03 ? 1 : fit);
    }

    function sendSizeIfChanged() {
        if (!client || !connected) {
            return;
        }
        const size = displaySize();
        if (size.width === lastSize.width && size.height === lastSize.height) {
            return;
        }
        lastSize = size;
        client.sendSize(size.width, size.height);
    }

    function onContainerResize() {
        rescale();
        window.clearTimeout(resizeTimer);
        resizeTimer = window.setTimeout(sendSizeIfChanged, 300);
    }

    // -----------------------------------------------------------------------
    // Keyboard
    // -----------------------------------------------------------------------

    let keyboard = null;
    let sink = null;
    const pressed = new Set();
    const CTRL = [0xFFE3, 0xFFE4];
    const ALT = [0xFFE9, 0xFFEA];
    const SHIFT = [0xFFE1, 0xFFE2];

    function anyPressed(keys) {
        return keys.some((key) => pressed.has(key));
    }

    function setupInput() {
        // Key events reach the remote only while this hidden field has focus,
        // so the clipboard panel and other inputs keep working normally.
        sink = new Guacamole.InputSink();
        const field = sink.getElement();
        field.setAttribute('autocapitalize', 'off');
        field.setAttribute('autocomplete', 'off');
        field.setAttribute('autocorrect', 'off');
        field.setAttribute('spellcheck', 'false');
        field.setAttribute('aria-label', t('keyboard'));
        document.body.appendChild(field);

        keyboard = new Guacamole.Keyboard(field);
        keyboard.onkeydown = (keysym) => {
            pressed.add(keysym);
            if (client && connected) {
                client.sendKeyEvent(1, keysym);
            }
            // Ctrl+Alt+Shift toggles the toolbar (same shortcut as Guacamole's menu).
            if (anyPressed(CTRL) && anyPressed(ALT) && anyPressed(SHIFT)) {
                window.setTimeout(() => {
                    keyboard.reset();
                    toggleToolbarPinned();
                }, 0);
            }
        };
        keyboard.onkeyup = (keysym) => {
            pressed.delete(keysym);
            if (client && connected) {
                client.sendKeyEvent(0, keysym);
            }
        };

        // Release all keys when the window loses focus (no stuck modifiers).
        window.addEventListener('blur', () => keyboard.reset());
    }

    function focusInput() {
        // On touch devices focusing the field would open the on-screen keyboard.
        if (sink && !COARSE_POINTER) {
            sink.focus();
        }
    }

    // -----------------------------------------------------------------------
    // Toolbar
    // -----------------------------------------------------------------------

    let toolbarTimer = null;
    let toolbarPinned = false;

    function showToolbar(hideAfter) {
        ui.session.classList.add('toolbar-visible');
        window.clearTimeout(toolbarTimer);
        if (hideAfter) {
            toolbarTimer = window.setTimeout(maybeHideToolbar, hideAfter);
        }
    }

    function maybeHideToolbar() {
        if (toolbarPinned || !ui.clipboardPanel.hidden || ui.toolbar.matches(':hover')) {
            toolbarTimer = window.setTimeout(maybeHideToolbar, 1500);
            return;
        }
        ui.session.classList.remove('toolbar-visible');
    }

    function toggleToolbarPinned() {
        toolbarPinned = !toolbarPinned;
        if (toolbarPinned) {
            showToolbar();
        } else {
            maybeHideToolbar();
        }
    }

    function setStatus(state) {
        const keys = {
            connecting: 'statusConnecting',
            connected: 'statusConnected',
            unstable: 'statusUnstable',
            disconnected: 'statusDisconnected',
        };
        ui.status.dataset.state = state;
        ui.statusText.textContent = t(keys[state]);
        document.title = state === 'connected' ? t('title') : `${t(keys[state])} · ${t('title')}`;
    }

    // -----------------------------------------------------------------------
    // Overlay
    // -----------------------------------------------------------------------

    function showOverlay({ title, text = '', spinner = false, actions = false, reconnectLabel = '' }) {
        const actionsWereHidden = ui.overlay.hidden || ui.overlayActions.hidden;
        ui.overlayTitle.textContent = title;
        ui.overlayText.textContent = text;
        ui.overlayText.hidden = !text;
        ui.overlaySpinner.hidden = !spinner;
        ui.overlayActions.hidden = !actions;
        ui.overlayReconnect.textContent = reconnectLabel || t('reconnect');
        ui.overlay.hidden = false;
        if (actions && actionsWereHidden) {
            ui.overlayReconnect.focus();
        }
    }

    function hideOverlay() {
        ui.overlay.hidden = true;
    }

    // -----------------------------------------------------------------------
    // Clipboard
    // -----------------------------------------------------------------------

    let remoteClipboard = '';
    let localClipboard = null;
    let clipboardSendTimer = null;

    function receiveClipboard(stream, mimetype) {
        if (!/^text\//i.test(mimetype)) {
            stream.sendAck('Unsupported', Code.UNSUPPORTED);
            return;
        }
        const reader = new Guacamole.StringReader(stream);
        let text = '';
        reader.ontext = (chunk) => {
            text += chunk;
        };
        reader.onend = () => {
            remoteClipboard = text;
            if (document.activeElement !== ui.clipboardText) {
                ui.clipboardText.value = text;
            }
            writeLocalClipboard(text, false);
        };
    }

    function sendClipboard(text) {
        if (!client || !connected) {
            return false;
        }
        const writer = new Guacamole.StringWriter(client.createClipboardStream('text/plain'));
        writer.sendText(text);
        writer.sendEnd();
        remoteClipboard = text;
        return true;
    }

    async function writeLocalClipboard(text, explicit) {
        if (!window.isSecureContext || !navigator.clipboard || !navigator.clipboard.writeText) {
            return false;
        }
        if (!explicit && !document.hasFocus()) {
            return false;
        }
        try {
            await navigator.clipboard.writeText(text);
            localClipboard = text;
            return true;
        } catch (error) {
            return false;
        }
    }

    async function clipboardReadable() {
        if (!window.isSecureContext || !navigator.clipboard || !navigator.clipboard.readText) {
            return false;
        }
        // Only browsers with a clipboard-read permission (Chromium) can read the
        // clipboard without a paste prompt every time.
        if (!navigator.permissions || !navigator.permissions.query) {
            return false;
        }
        try {
            const permission = await navigator.permissions.query({ name: 'clipboard-read' });
            return permission.state !== 'denied';
        } catch (error) {
            return false;
        }
    }

    /** Copies new text from the local clipboard to the remote session. */
    async function syncLocalClipboard() {
        if (!client || !connected || !document.hasFocus() || !(await clipboardReadable())) {
            return;
        }
        try {
            const text = await navigator.clipboard.readText();
            if (text && text !== localClipboard) {
                localClipboard = text;
                if (text !== remoteClipboard && sendClipboard(text)) {
                    ui.clipboardText.value = text;
                }
            }
        } catch (error) {
            /* permission denied or document not focused */
        }
    }

    function toggleClipboardPanel(open) {
        const show = typeof open === 'boolean' ? open : ui.clipboardPanel.hidden;
        ui.clipboardPanel.hidden = !show;
        ui.clipboardButton.setAttribute('aria-expanded', String(show));
        if (show) {
            showToolbar();
            ui.clipboardText.value = remoteClipboard || ui.clipboardText.value;
            ui.clipboardText.focus();
        } else {
            window.clearTimeout(clipboardSendTimer);
            showToolbar(1500);
            focusInput();
        }
    }

    function sendClipboardFromPanel(explicit) {
        window.clearTimeout(clipboardSendTimer);
        const text = ui.clipboardText.value;
        if (text === remoteClipboard) {
            if (explicit) {
                toast(t('clipboardSent'));
            }
            return;
        }
        if (sendClipboard(text) && explicit) {
            toast(t('clipboardSent'));
        }
    }

    async function copyPanelToLocal() {
        const text = ui.clipboardText.value;
        if (await writeLocalClipboard(text, true)) {
            toast(t('clipboardCopied'));
            return;
        }
        // Fallback for plain HTTP, where the async clipboard API is missing.
        ui.clipboardText.focus();
        ui.clipboardText.select();
        let copied = false;
        try {
            copied = document.execCommand('copy');
        } catch (error) {
            copied = false;
        }
        toast(t(copied ? 'clipboardCopied' : 'clipboardCopyFailed'));
    }

    // -----------------------------------------------------------------------
    // Audio
    // -----------------------------------------------------------------------

    const micStreams = new Set();
    // Audio streams offered to the current connection, see releaseMicrophone().
    const micOffers = new Set();
    let micMuted = storageGet('drc.micMuted') === '1';
    let micSupported = false;

    function unlockAudio() {
        const context = Guacamole.AudioContextFactory.getAudioContext();
        if (context && context.state === 'suspended') {
            context.resume().catch(() => {});
        }
    }

    function setupMicrophone() {
        const devices = navigator.mediaDevices;
        ui.mic.hidden = !serverInfo.audioInput;
        micSupported = Boolean(
            serverInfo.audioInput && window.isSecureContext && devices && devices.getUserMedia
            && Guacamole.AudioRecorder.isSupportedType(MIC_MIMETYPE),
        );
        if (!micSupported) {
            ui.mic.disabled = true;
            setLabel(ui.mic, t(window.isSecureContext ? 'micUnsupported' : 'micNeedsHttps'));
            setIcon(ui.mic, '#i-mic-off');
            return;
        }
        // Guacamole's recorder asks for the microphone itself; keep a handle on
        // the stream so that muting can silence its tracks.
        const getUserMedia = devices.getUserMedia.bind(devices);
        devices.getUserMedia = (constraints) => {
            const requestedBy = generation;
            return getUserMedia(constraints).then((stream) => {
                if (constraints && constraints.audio) {
                    if (requestedBy !== generation) {
                        // Granted (e.g. at the permission prompt) only after the
                        // connection that asked for it was closed.
                        stream.getTracks().forEach((track) => track.stop());
                        throw new DOMException('The connection was closed', 'AbortError');
                    }
                    micStreams.add(stream);
                    applyMicState();
                }
                return stream;
            });
        };
        updateMicButton();
        window.setInterval(updateMicButton, 2000);
    }

    function applyMicState() {
        micStreams.forEach((stream) => {
            const tracks = stream.getAudioTracks();
            if (tracks.every((track) => track.readyState === 'ended')) {
                micStreams.delete(stream);
                return;
            }
            tracks.forEach((track) => {
                track.enabled = !micMuted;
            });
        });
        updateMicButton();
    }

    function updateMicButton() {
        if (!micSupported) {
            return;
        }
        const live = Array.from(micStreams).some((stream) =>
            stream.getAudioTracks().some((track) => track.readyState === 'live'));
        ui.mic.classList.toggle('muted', micMuted);
        ui.mic.classList.toggle('live', live);
        ui.mic.setAttribute('aria-pressed', String(micMuted));
        setIcon(ui.mic, micMuted ? '#i-mic-off' : '#i-mic');
        setLabel(ui.mic, t(micMuted ? 'micUnmute' : 'micMute'));
    }

    function toggleMic() {
        micMuted = !micMuted;
        storageSet('drc.micMuted', micMuted ? '1' : '0');
        applyMicState();
        toast(t(micMuted ? 'micMuted' : 'micOn'));
    }

    /** Offers the microphone to the remote session; guacd acknowledges the stream once an app records. */
    function requestAudioInput(guac) {
        if (!micSupported) {
            return;
        }
        const stream = guac.createAudioStream(MIC_MIMETYPE);
        const recorder = Guacamole.AudioRecorder.getInstance(stream, MIC_MIMETYPE);
        if (!recorder) {
            stream.sendEnd();
            return;
        }
        micOffers.add(stream);
        recorder.onerror = () => micOffers.delete(stream);
        recorder.onclose = () => {
            micOffers.delete(stream);
            if (client === guac && connected) {
                requestAudioInput(guac);
            }
        };
    }

    /**
     * Shuts down the recorders of a closed connection and stops its microphone
     * tracks. Guacamole's recorder only releases the microphone when guacd
     * closes its stream, which cannot happen once the tunnel is gone, so this
     * delivers that acknowledgement itself.
     */
    function releaseMicrophone() {
        const closed = new Guacamole.Status(Guacamole.Status.Code.RESOURCE_CLOSED, 'Connection closed');
        const offers = Array.from(micOffers);
        micOffers.clear();
        offers.forEach((stream) => {
            if (stream.onack) {
                stream.onack(closed);
            }
        });
        micStreams.forEach((stream) => stream.getTracks().forEach((track) => track.stop()));
        micStreams.clear();
        updateMicButton();
    }

    // -----------------------------------------------------------------------
    // Full screen
    // -----------------------------------------------------------------------

    async function toggleFullscreen() {
        try {
            if (document.fullscreenElement) {
                await document.exitFullscreen();
            } else {
                await document.documentElement.requestFullscreen({ navigationUI: 'hide' });
                // Keyboard Lock passes Esc, Alt+Tab etc. to the remote desktop
                // (hold Esc to leave full screen).
                if (navigator.keyboard && navigator.keyboard.lock) {
                    await navigator.keyboard.lock().catch(() => {});
                }
            }
        } catch (error) {
            /* denied */
        }
        focusInput();
    }

    function updateFullscreenButton() {
        const active = Boolean(document.fullscreenElement);
        if (!active && navigator.keyboard && navigator.keyboard.unlock) {
            navigator.keyboard.unlock();
        }
        setIcon(ui.fullscreenButton, active ? '#i-shrink' : '#i-expand');
        setLabel(ui.fullscreenButton, t(active ? 'exitFullscreen' : 'fullscreen'));
    }

    // -----------------------------------------------------------------------
    // Wiring
    // -----------------------------------------------------------------------

    function setupSessionUi() {
        new ResizeObserver(onContainerResize).observe(ui.display);

        // Reveal the toolbar when the pointer touches the top edge of the window.
        window.addEventListener('pointermove', (event) => {
            if (!ui.session.hidden && event.clientY <= 4) {
                showToolbar(2000);
            }
        }, { capture: true, passive: true });
        ui.toolbar.addEventListener('pointerleave', () => showToolbar(1200));
        ui.toolbarHandle.addEventListener('click', () => showToolbar(4000));

        setupMicrophone();
        ui.mic.addEventListener('click', () => {
            toggleMic();
            focusInput();
        });

        ui.clipboardButton.addEventListener('click', () => toggleClipboardPanel());
        ui.clipboardClose.addEventListener('click', () => toggleClipboardPanel(false));
        ui.clipboardSend.addEventListener('click', () => sendClipboardFromPanel(true));
        ui.clipboardCopy.addEventListener('click', copyPanelToLocal);
        ui.clipboardText.addEventListener('input', () => {
            window.clearTimeout(clipboardSendTimer);
            clipboardSendTimer = window.setTimeout(() => sendClipboardFromPanel(false), 500);
        });
        ui.clipboardPanel.addEventListener('keydown', (event) => {
            if (event.key === 'Escape') {
                event.preventDefault();
                toggleClipboardPanel(false);
            }
        });
        window.addEventListener('focus', syncLocalClipboard);
        document.addEventListener('visibilitychange', () => {
            if (document.visibilityState === 'visible') {
                syncLocalClipboard();
            }
        });

        ui.keyboardButton.addEventListener('click', () => {
            // Must focus synchronously inside the tap, or iOS keeps the keyboard closed.
            sink.getElement().focus();
        });

        if (document.fullscreenEnabled) {
            ui.fullscreenButton.addEventListener('click', toggleFullscreen);
            document.addEventListener('fullscreenchange', updateFullscreenButton);
        } else {
            ui.fullscreenButton.hidden = true;
        }

        ui.reconnectButton.addEventListener('click', reconnect);
        ui.logoutButton.addEventListener('click', logout);
        ui.overlayReconnect.addEventListener('click', reconnect);
        ui.overlayLogout.addEventListener('click', logout);

        window.addEventListener('pagehide', () => {
            clearTimers();
            disposeClient();
        });
    }

    function detectImageTypes() {
        // PNG and JPEG are always supported; test WebP with a 1x1 lossless image.
        return new Promise((resolve) => {
            const image = new Image();
            const done = (supported) => {
                if (supported) {
                    imageTypes = ['image/webp', 'image/png', 'image/jpeg'];
                }
                resolve();
            };
            const timer = window.setTimeout(() => done(false), 1000);
            image.onload = () => {
                window.clearTimeout(timer);
                done(image.width === 1 && image.height === 1);
            };
            image.onerror = () => {
                window.clearTimeout(timer);
                done(false);
            };
            image.src = 'data:image/webp;base64,UklGRhoAAABXRUJQVlA4TA0AAAAvAAAAEAcQERGIiP4HAA==';
        });
    }

    async function init() {
        translatePage();
        ui.loginForm.addEventListener('submit', submitLogin);
        ui.reveal.addEventListener('click', toggleReveal);
        ['pointerdown', 'keydown', 'touchend'].forEach((type) =>
            window.addEventListener(type, unlockAudio, { capture: true, passive: true }));

        await detectImageTypes();

        let result = null;
        try {
            result = await api('api/session');
        } catch (error) {
            result = null;
        }
        if (!result || result.status !== 200) {
            showLogin(t('errorUnreachable'));
            return;
        }
        serverInfo = result.data;
        ui.version.textContent = serverInfo.version ? `v${serverInfo.version}` : '';
        if (serverInfo.authenticated) {
            startSession();
        } else {
            showLogin();
        }
    }

    init();
}());
