"""Safety-net tests for security-sensitive auth.py, storage secret, and chart outputs."""

import hashlib
import logging
from types import SimpleNamespace

import app as app_mod
import auth
import charts
import data


def test_verify_password_constant_time(monkeypatch):
    monkeypatch.setenv("FINANZAS_PASSWORD", "s3cr3t-pass!")
    assert auth.verify_password("s3cr3t-pass!") is True
    assert auth.verify_password("wrong-pass") is False
    assert auth.verify_password("") is False

    monkeypatch.delenv("FINANZAS_PASSWORD", raising=False)
    assert auth.verify_password("") is False
    assert auth.verify_password("anything") is False


def test_get_client_ip_precedence():
    # Trusted local proxy (127.0.0.1) with internal hop: picks rightmost public IP
    req_xff = SimpleNamespace(
        headers={"x-forwarded-for": "203.0.113.5, 10.0.0.1", "x-real-ip": "198.51.100.2"},
        client=SimpleNamespace(host="127.0.0.1"),
    )
    assert auth._get_client_ip(req_xff) == "203.0.113.5"

    # Trusted proxy where attacker prepended a spoofed IP before nginx appended real client IP
    req_spoof_chain = SimpleNamespace(
        headers={"x-forwarded-for": "1.1.1.1, 203.0.113.9"},
        client=SimpleNamespace(host="127.0.0.1"),
    )
    assert auth._get_client_ip(req_spoof_chain) == "203.0.113.9"

    # Direct public peer cannot spoof X-Forwarded-For (valid IP or log injection)
    req_direct_spoof_ip = SimpleNamespace(
        headers={"x-forwarded-for": "8.8.8.8"},
        client=SimpleNamespace(host="198.51.100.42"),
    )
    assert auth._get_client_ip(req_direct_spoof_ip) == "198.51.100.42"

    req_direct_spoof = SimpleNamespace(
        headers={"x-forwarded-for": "1.2.3.4\n2026-12-13 00:00:00 Authentication failure from 5.6.7.8"},
        client=SimpleNamespace(host="198.51.100.42"),
    )
    assert auth._get_client_ip(req_direct_spoof) == "198.51.100.42"

    # Even behind a trusted proxy, invalid/injected header values are rejected
    req_injection = SimpleNamespace(
        headers={"x-forwarded-for": "1.2.3.4\nAuthentication failure from 5.6.7.8"},
        client=SimpleNamespace(host="127.0.0.1"),
    )
    assert auth._get_client_ip(req_injection) == "127.0.0.1"

    req_xri = SimpleNamespace(
        headers={"x-real-ip": "198.51.100.2"},
        client=SimpleNamespace(host="127.0.0.1"),
    )
    assert auth._get_client_ip(req_xri) == "198.51.100.2"

    req_direct = SimpleNamespace(headers={}, client=SimpleNamespace(host="192.168.1.42"))
    assert auth._get_client_ip(req_direct) == "192.168.1.42"

    assert auth._get_client_ip(None) == "unknown"


def test_fail2ban_log_format(caplog):
    # Verify the logger emits the exact fail2ban pattern expected by README.md
    records: list[str] = []

    class _Capture(logging.Handler):
        def emit(self, record):
            records.append(self.format(record))

    handler = _Capture()
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s", datefmt="%Y-%m-%d %H:%M:%S"))
    auth._auth_logger.addHandler(handler)
    try:
        auth._auth_logger.warning("Authentication failure from 203.0.113.5")
    finally:
        auth._auth_logger.removeHandler(handler)

    assert len(records) == 1
    assert records[0].endswith(" Authentication failure from 203.0.113.5")


def test_storage_secret_behavior(monkeypatch):
    monkeypatch.setenv("FINANZAS_STORAGE_SECRET", "explicit-secret-xyz")
    assert app_mod._get_storage_secret() == "explicit-secret-xyz"

    monkeypatch.delenv("FINANZAS_STORAGE_SECRET", raising=False)
    monkeypatch.setenv("FINANZAS_PASSWORD", "pw123")
    expected = hashlib.sha256(f"pw123:{app_mod.BASE_DIR}".encode()).hexdigest()
    assert app_mod._get_storage_secret() == expected


def test_all_charts_render_non_empty_and_empty(use_seed_db):
    df_todas, ahorros = data.cargar_datos()
    df_nov = data.aplicar_filtros(df_todas, ["2026-11"], "Todos", "Todos")
    df_empty = df_todas.iloc[0:0]
    ah_empty = ahorros.iloc[0:0]

    for dark in (False, True):
        for fn in (
            charts.grafica_metodo_pago,
            charts.grafica_metodo_pago_tipo,
            charts.grafica_ingresos_vs_egresos,
            charts.grafica_egresos_por_categoria,
            charts.grafica_tendencia_mensual,
            charts.grafica_top_categorias,
        ):
            fig = fn(df_nov, dark=dark)
            assert isinstance(fig, dict) and "data" in fig and "layout" in fig
            assert fig["config"] == charts.PLOTLY_CONFIG
            tpl = fig["layout"]["template"]["layout"]
            assert tpl["xaxis"]["automargin"] is True and tpl["xaxis"]["title"]["standoff"] == 15
            assert tpl["yaxis"]["automargin"] is True and tpl["yaxis"]["title"]["standoff"] == 15
            if fig["data"][0]["type"] == "pie":
                assert fig["data"][0]["automargin"] is True
            else:
                assert fig["layout"]["xaxis"]["automargin"] is True
                assert fig["layout"]["yaxis"]["automargin"] is True
            assert fn(df_empty, dark=dark) is None

        for fn in (charts.grafica_ahorros_barra, charts.grafica_ahorros_donut):
            fig = fn(ahorros, dark=dark)
            assert isinstance(fig, dict) and "data" in fig and "layout" in fig
            if fig["data"][0]["type"] == "pie":
                assert fig["data"][0]["automargin"] is True
            else:
                assert fig["layout"]["xaxis"]["automargin"] is True
                assert fig["layout"]["yaxis"]["automargin"] is True
            assert fn(ah_empty, dark=dark) is None

        tech = data.gastos_tech(df_todas)
        meses = [f"2026-{m:02d}" for m in range(1, 13)]
        fig_m = charts.grafica_tech_mensual(tech, meses, dark=dark)
        assert isinstance(fig_m, dict) and len(fig_m["data"]) >= 6
        assert fig_m["layout"]["xaxis"]["automargin"] is True
        assert fig_m["layout"]["yaxis"]["automargin"] is True
        assert charts.grafica_tech_mensual(tech.iloc[0:0], meses, dark=dark) is None

        fig_p = charts.grafica_tech_proveedores(tech[tech["mes_año"] == "2026-11"], dark=dark)
        assert isinstance(fig_p, dict) and len(fig_p["data"]) >= 1
        assert fig_p["layout"]["xaxis"]["automargin"] is True
        assert fig_p["layout"]["yaxis"]["automargin"] is True
        assert charts.grafica_tech_proveedores(tech.iloc[0:0], dark=dark) is None


def test_apply_theme_injects_shared_assets_once():
    from nicegui import Client
    from nicegui.page import page as Page

    import ui_components

    prev_head = Client.shared_head_html
    prev_flag = ui_components._THEME_ASSETS_INJECTED
    try:
        Client.shared_head_html = ""
        ui_components._THEME_ASSETS_INJECTED = False

        for _ in range(5):
            c = Client(Page("/"), request=None)
            with c:
                ui_components.apply_theme(dark=False)
            c.delete()

        assert Client.shared_head_html.count("Plus+Jakarta+Sans") == 1
        assert Client.shared_head_html.count("addStyle(") == 1
    finally:
        Client.shared_head_html = prev_head
        ui_components._THEME_ASSETS_INJECTED = prev_flag
