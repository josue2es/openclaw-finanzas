import hmac
import ipaddress
import logging
import os

from fastapi import Request
from nicegui import app, ui

from config import BRAND_GOLD, BRAND_TEAL

_auth_logger = logging.getLogger("finanzas.auth")
_auth_logger.setLevel(logging.WARNING)
_auth_logger.propagate = False

if not _auth_logger.handlers:
    _formatter = logging.Formatter("%(asctime)s %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    try:
        _handler: logging.Handler = logging.FileHandler("/var/log/finanzas-auth.log")
    except OSError:
        # Can't write to /var/log (e.g. non-root deploy) — fall back to stderr
        # instead of crashing the whole app at import time.
        _handler = logging.StreamHandler()
    _handler.setFormatter(_formatter)
    _auth_logger.addHandler(_handler)


_TRUSTED_PROXY_NETS = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
)


def _is_trusted_proxy(host: str) -> bool:
    try:
        addr = ipaddress.ip_address(host)
        return any(addr in net for net in _TRUSTED_PROXY_NETS)
    except ValueError:
        return False


def _parse_ip(raw: str) -> str | None:
    try:
        return str(ipaddress.ip_address(raw.strip()))
    except ValueError:
        return None


def _get_client_ip(request: Request | None = None) -> str:
    """Extract the real client IP from request headers for fail2ban logging.

    Proxy headers (X-Forwarded-For, X-Real-Ip) are only trusted when the direct
    ASGI peer is loopback or private (e.g. local nginx) so direct clients cannot
    spoof IPs or inject forged lines into /var/log/finanzas-auth.log.
    """
    try:
        if request is not None:
            peer = request.client.host if (request.client and request.client.host) else ""
            if peer and _is_trusted_proxy(peer):
                headers = request.headers
                forwarded = headers.get("x-forwarded-for") or headers.get("x-real-ip")
                if forwarded:
                    parts = [p.strip() for p in forwarded.split(",") if p.strip()]
                    for entry in reversed(parts):
                        ip = _parse_ip(entry)
                        if ip is not None and not _is_trusted_proxy(ip):
                            return ip
                    for entry in parts:
                        ip = _parse_ip(entry)
                        if ip is not None:
                            return ip
            if peer:
                return _parse_ip(peer) or "unknown"
    except Exception:
        pass
    return "unknown"


def get_configured_password() -> str:
    """Read the dashboard password from FINANZAS_PASSWORD (.env or environment)."""
    return os.environ.get("FINANZAS_PASSWORD", "")


def verify_password(candidate: str) -> bool:
    """Constant-time password check using hmac.compare_digest."""
    expected = get_configured_password()
    if not expected:
        return False
    return hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8"))


def is_authenticated() -> bool:
    return bool(app.storage.user.get("authenticated", False))


def logout():
    app.storage.user["authenticated"] = False
    ui.navigate.to("/login")


def render_login_page(request: Request | None = None):
    """Render a Lunch Money-inspired centered login page."""
    client_ip = _get_client_ip(request)
    configured = bool(get_configured_password())

    with ui.column().classes("w-full min-h-screen items-center justify-center px-4 py-10"):
        with ui.card().classes("lm-card w-full max-w-md p-8 gap-0"):
            # Brand header
            with ui.column().classes("w-full items-center text-center mb-6 gap-2"):
                with ui.element("div").classes(
                    "w-14 h-14 rounded-2xl flex items-center justify-center shadow-sm mb-1"
                ).style(f"background: linear-gradient(135deg, {BRAND_GOLD}, #F59E0B);"):
                    ui.icon("account_balance_wallet", size="28px").style("color: #1F2933;")
                ui.label("Finanzas").classes("text-2xl font-extrabold tracking-tight")
                ui.label("Panel de control personal").classes("text-sm").style("color: var(--lm-muted);")

            if not configured:
                with ui.row().classes(
                    "w-full items-start gap-2 p-3 rounded-xl mb-5 text-xs"
                ).style("background: var(--lm-expense-soft); color: var(--lm-expense);"):
                    ui.icon("warning_amber", size="18px").classes("mt-0.5 shrink-0")
                    ui.label(
                        "FINANZAS_PASSWORD no está configurada. "
                        "Define la variable de entorno o crea un archivo .env para iniciar sesión."
                    )

            error_label = ui.label("").classes("text-xs font-medium mb-2 hidden").style(
                "color: var(--lm-expense);"
            )

            pwd_input = (
                ui.input(
                    label="Contraseña",
                    placeholder="Ingresa tu contraseña",
                    password=True,
                    password_toggle_button=True,
                )
                .props("outlined autofocus")
                .classes("w-full mb-4")
            )

            def attempt_login():
                if not configured:
                    ui.notify("Configura FINANZAS_PASSWORD antes de continuar.", type="negative")
                    return
                if verify_password(pwd_input.value or ""):
                    app.storage.user["authenticated"] = True
                    ui.navigate.to("/")
                else:
                    _auth_logger.warning(f"Authentication failure from {client_ip}")
                    error_label.text = "Contraseña incorrecta. Intenta de nuevo."
                    error_label.classes(remove="hidden")
                    pwd_input.value = ""
                    ui.notify("Contraseña incorrecta.", type="negative", position="top")

            pwd_input.on("keydown.enter", lambda _: attempt_login())

            ui.button("Entrar", icon="arrow_forward", on_click=attempt_login).props(
                "unelevated no-caps"
            ).classes("w-full py-2.5 text-sm font-semibold rounded-xl").style(
                f"background-color: {BRAND_TEAL}; color: white;"
            )

            with ui.row().classes("w-full items-center justify-center gap-1.5 mt-6"):
                ui.icon("lock", size="14px").style("color: var(--lm-muted);")
                ui.label("Acceso protegido · OpenClaw Finanzas").classes("text-xs").style(
                    "color: var(--lm-muted);"
                )
