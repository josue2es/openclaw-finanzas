"""
Dashboard de Finanzas Personales — NiceGUI entry point.
Run with: uv run python app.py
"""

import hashlib
import os
from datetime import datetime

from fastapi import Request
from nicegui import app, ui

from auth import is_authenticated, logout, render_login_page
from config import (
    APP_HOST,
    APP_PORT,
    BASE_DIR,
    BRAND_GOLD,
    BRAND_TEAL,
    DB_PATH,
    TIPO_OPCIONES,
)
from data import (
    aplicar_filtros,
    cargar_cuotas,
    cargar_datos,
    contar_cuotas_mes_o_vencidas,
    contar_por_revisar,
    db_mtime,
    init_planes_tables,
    limpiar_cache,
    ultima_edicion_codigo,
)
from ui_components import apply_theme, empty_state, esc, open_transaction_dialog
from views import (
    render_ahorros,
    render_calendario,
    render_catalogos,
    render_presupuestos,
    render_recurrentes,
    render_resumen,
    render_tecnologia,
    render_transacciones,
)

NAV_ITEMS = [
    ("resumen", "Resumen", "dashboard", "Panorama mensual y gráficas clave"),
    ("transacciones", "Transacciones", "receipt_long", "Historial, revisión, búsqueda y edición"),
    ("tecnologia", "Tecnología & IA", "memory", "Suscripciones de IA, APIs, hosting, voz y TTS"),
    ("presupuestos", "Presupuestos", "pie_chart", "Topes mensuales por categoría"),
    ("calendario", "Calendario", "calendar_month", "Flujo diario y pagos programados"),
    ("recurrentes", "Recurrentes", "autorenew", "Suscripciones y planes a plazo fijo"),
    ("ahorros", "Ahorros", "savings", "Saldos y distribución de cuentas"),
    ("catalogos", "Catálogos", "category", "Categorías y métodos de pago"),
]
NAV_META = {key: (label, icon, desc) for key, label, icon, desc in NAV_ITEMS}
FILTERED_TABS = {"resumen", "transacciones", "tecnologia", "presupuestos"}


def _get_storage_secret() -> str:
    explicit = os.environ.get("FINANZAS_STORAGE_SECRET", "").strip()
    if explicit:
        return explicit
    seed = f"{os.environ.get('FINANZAS_PASSWORD', 'openclaw-finanzas')}:{BASE_DIR}"
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


@ui.page("/login", title="Iniciar sesión · Finanzas")
def login_page(request: Request):
    dark = bool(app.storage.user.get("dark_mode", False))
    apply_theme(dark=dark)
    if is_authenticated():
        ui.navigate.to("/")
        return
    render_login_page(request)


@ui.page("/", title="Finanzas · Dashboard")
def dashboard_page():
    dark_pref = bool(app.storage.user.get("dark_mode", False))
    dark_controller = apply_theme(dark=dark_pref)

    if not is_authenticated():
        ui.navigate.to("/login")
        return

    if not DB_PATH.exists():
        with ui.column().classes("w-full min-h-screen items-center justify-center p-6"):
            with ui.column().classes("w-full max-w-lg"):
                empty_state(
                    "storage",
                    "Base de datos no encontrada",
                    f"No se encontró el archivo SQLite en: {DB_PATH}. "
                    "Verifica FINANZAS_DB_PATH en tu archivo .env o en config.py.",
                )
        return

    # Ensure tables exist and all idempotent migrations are applied.
    init_planes_tables()

    saved_tab = str(app.storage.user.get("active_tab", "resumen"))
    if saved_tab not in NAV_META:
        saved_tab = "resumen"

    # ── Session UI State ─────────────────────────────────────────────────────
    state = {
        "tab": saved_tab,
        "dark": dark_pref,
        "years": [],
        "periodos": [],
        "quien": "Todos",
        "tipo": "Todos",
        "df_todas": None,
        "ahorros": None,
        "all_periodos": [],
        "all_years": [],
        "quien_opciones": ["Todos"],
        "filtered_cache": (None, None),
        "due_cuotas": 0,
        "por_revisar": 0,
        "last_mtime": 0.0,
        "updating": False,
        # Transacciones' search/filters/pagination live here (not inside the view) so they
        # survive the re-render that follows every data change (recategorize, edit, delete…).
        "tx_filtros": {},
    }

    def reload_data(reset_default_period: bool = False):
        mtime = db_mtime()
        df_todas, ahorros = cargar_datos(mtime)
        cuotas = cargar_cuotas(mtime)
        state["last_mtime"] = mtime
        state["df_todas"] = df_todas
        state["ahorros"] = ahorros
        state["filtered_cache"] = (None, None)
        state["due_cuotas"] = contar_cuotas_mes_o_vencidas(cuotas)
        state["por_revisar"] = contar_por_revisar(df_todas)

        all_periodos = sorted(df_todas["mes_año"].dropna().unique(), reverse=True)
        years = sorted({p[:4] for p in all_periodos}, reverse=True)
        quien_list = sorted(df_todas["quien"].dropna().unique().tolist())
        state["all_periodos"] = all_periodos
        state["all_years"] = years
        state["quien_opciones"] = ["Todos"] + quien_list

        if reset_default_period or (not state["years"] and not state["periodos"] and all_periodos):
            now = datetime.now()
            current_year = now.strftime("%Y")
            current_month = now.strftime("%Y-%m")
            default_years = [current_year] if current_year in years else (years[:1] if years else [])
            periodos_by_year = [p for p in all_periodos if (not default_years or p[:4] in default_years)]
            default_periodos = (
                [current_month]
                if current_month in periodos_by_year
                else (periodos_by_year[:1] if periodos_by_year else [])
            )
            state["years"] = default_years
            state["periodos"] = default_periodos

        # Keep selected Persona valid if data changed
        if state["quien"] not in state["quien_opciones"]:
            state["quien"] = "Todos"

    reload_data(reset_default_period=True)

    def get_filtered_df():
        key = (state["last_mtime"], tuple(state["periodos"]), state["quien"], state["tipo"])
        cached_key, cached_df = state["filtered_cache"]
        if cached_key == key and cached_df is not None:
            return cached_df
        df_filtered = aplicar_filtros(
            state["df_todas"],
            state["periodos"],
            state["quien"],
            state["tipo"],
        )
        state["filtered_cache"] = (key, df_filtered)
        return df_filtered

    quick_tx_dialog = ui.dialog()

    def navigate_to(tab_key: str):
        if tab_key not in NAV_META:
            return
        if state["tab"] != tab_key:
            prev_filtered = state["tab"] in FILTERED_TABS
            next_filtered = tab_key in FILTERED_TABS
            state["tab"] = tab_key
            app.storage.user["active_tab"] = tab_key
            render_nav.refresh()
            render_header_meta.refresh()
            if prev_filtered != next_filtered:
                render_filter_bar.refresh()
            render_content.refresh()
        # Auto-close drawer on narrow/mobile viewports
        ui.run_javascript(
            "if (window.innerWidth < 1024) { "
            "const b = document.querySelector('button[aria-label=\"Abrir menú\"]'); "
            "const d = document.querySelector('.q-drawer--on-top'); "
            "if (b && d) b.click(); }"
        )

    # ── Refreshable Sections ─────────────────────────────────────────────────
    @ui.refreshable
    def render_nav():
        with ui.column().classes("w-full gap-1 px-3"):
            ui.label("MENÚ").classes(
                "text-[10px] font-bold uppercase tracking-widest px-3 mb-1.5"
            ).style("color: var(--lm-muted);")

            for key, label, icon, _ in NAV_ITEMS:
                active = state["tab"] == key
                cls = "lm-nav-item lm-nav-item-active" if active else "lm-nav-item"

                with ui.row().classes(
                    f"{cls} w-full items-center justify-between px-3.5 py-2.5 no-wrap"
                ).on("click", lambda k=key: navigate_to(k)):
                    with ui.row().classes("items-center gap-3 no-wrap"):
                        ui.icon(icon, size="19px")
                        ui.label(label).classes("text-sm")
                    if key == "recurrentes" and state["due_cuotas"] > 0:
                        ui.html(
                            f'<span class="lm-pill lm-pill-gold lm-mono" title="Por vencer este mes">'
                            f'{state["due_cuotas"]}</span>',
                            sanitize=False,
                        )
                    elif key == "transacciones" and state["por_revisar"] > 0:
                        ui.html(
                            f'<span class="lm-pill lm-pill-gold lm-mono" title="Por revisar">'
                            f'{state["por_revisar"]}</span>',
                            sanitize=False,
                        )

    @ui.refreshable
    def render_header_meta():
        label, _, desc = NAV_META[state["tab"]]
        with ui.row().classes("flex-1 items-center justify-between gap-3 flex-wrap"):
            with ui.column().classes("gap-0"):
                ui.label(label).classes("text-lg font-extrabold tracking-tight leading-tight")
                ui.label(desc).classes("text-xs hidden sm:block").style("color: var(--lm-muted);")

            with ui.row().classes("items-center gap-2.5"):
                if state["tab"] in FILTERED_TABS:
                    df_filtered = get_filtered_df()
                    n_periodos = len(state["periodos"])
                    periodos_txt = (
                        state["periodos"][0]
                        if n_periodos == 1
                        else (f"{n_periodos} periodos" if n_periodos > 1 else "Todos")
                    )
                    ui.html(
                        f'<span class="lm-pill lm-pill-teal lm-mono">'
                        f"{len(df_filtered):,} mov. · {esc(periodos_txt)}</span>",
                        sanitize=False,
                    )

                ui.button(
                    "Transacción",
                    icon="add",
                    on_click=lambda: open_transaction_dialog(quick_tx_dialog, handle_data_changed, None),
                ).props('unelevated dense no-caps aria-label="Agregar transacción rápida"').classes(
                    "rounded-xl px-3.5 py-1.5 text-xs font-semibold"
                ).style(f"background-color: {BRAND_TEAL}; color: white;")

    @ui.refreshable
    def render_filter_bar():
        if state["tab"] not in FILTERED_TABS:
            return

        all_periodos = state["all_periodos"]
        years = state["all_years"]
        periodos_filtrados = [p for p in all_periodos if (not state["years"] or p[:4] in state["years"])]
        quien_opciones = state["quien_opciones"]

        valid_selected_periodos = [p for p in state["periodos"] if p in periodos_filtrados]
        if state["periodos"] and not valid_selected_periodos and periodos_filtrados:
            valid_selected_periodos = periodos_filtrados[:1]
            state["periodos"] = valid_selected_periodos

        def step_month(direction: int):
            """Step ◀ (-1 = older) or ▶ (+1 = newer) through all_periodos (sorted newest→oldest)."""
            if not all_periodos:
                return
            current = state["periodos"][0] if state["periodos"] else all_periodos[0]
            if current not in all_periodos:
                target = all_periodos[0]
            else:
                idx = all_periodos.index(current)
                new_idx = idx - direction
                if new_idx < 0 or new_idx >= len(all_periodos):
                    return
                target = all_periodos[new_idx]

            state["years"] = [target[:4]]
            state["periodos"] = [target]
            render_filter_bar.refresh()
            render_header_meta.refresh()
            render_content.refresh()

        can_step_prev = False
        can_step_next = False
        if len(state["periodos"]) == 1 and state["periodos"][0] in all_periodos:
            idx = all_periodos.index(state["periodos"][0])
            can_step_prev = idx < len(all_periodos) - 1
            can_step_next = idx > 0

        with ui.element("div").classes(
            "lm-filter-bar w-full px-4 py-3 mb-5 flex flex-wrap items-center gap-3"
        ):
            with ui.row().classes("items-center gap-1 no-wrap"):
                prev_btn = ui.button(icon="chevron_left", on_click=lambda: step_month(-1)).props(
                    'flat round dense size=sm aria-label="Mes anterior"'
                ).tooltip("Mes anterior")
                prev_btn.set_enabled(can_step_prev)

                next_btn = ui.button(icon="chevron_right", on_click=lambda: step_month(1)).props(
                    'flat round dense size=sm aria-label="Mes siguiente"'
                ).tooltip("Mes siguiente")
                next_btn.set_enabled(can_step_next)

            sel_year = (
                ui.select(years, label="Año", multiple=True, value=list(state["years"]))
                .props("outlined dense use-chips options-dense")
                .classes("min-w-[130px] max-w-[200px]")
            )

            sel_mes = (
                ui.select(
                    periodos_filtrados,
                    label="Mes",
                    multiple=True,
                    value=list(valid_selected_periodos),
                )
                .props("outlined dense use-chips options-dense")
                .classes("min-w-[165px] max-w-[260px]")
            )

            sel_quien = (
                ui.select(quien_opciones, label="Persona", value=state["quien"])
                .props("outlined dense options-dense")
                .classes("min-w-[135px]")
            )

            ui.element("div").classes("flex-1 hidden xl:block")
            toggle_tipo = ui.toggle(
                TIPO_OPCIONES,
                value=state["tipo"],
            ).props("unelevated dense toggle-color=primary").classes("lm-toggle")

            def on_year_change(e):
                if state["updating"]:
                    return
                state["updating"] = True
                try:
                    new_years = list(e.value or [])
                    state["years"] = new_years
                    new_periodos_opts = sorted(
                        [p for p in all_periodos if (not new_years or p[:4] in new_years)],
                        reverse=True,
                    )
                    kept = [p for p in state["periodos"] if p in new_periodos_opts]
                    state["periodos"] = kept if kept else (new_periodos_opts[:1] if new_periodos_opts else [])
                finally:
                    state["updating"] = False
                render_filter_bar.refresh()
                render_header_meta.refresh()
                render_content.refresh()

            def on_mes_change(e):
                if state["updating"]:
                    return
                state["periodos"] = list(e.value or [])
                render_filter_bar.refresh()
                render_header_meta.refresh()
                render_content.refresh()

            def on_quien_change(e):
                if state["updating"]:
                    return
                state["quien"] = e.value or "Todos"
                render_header_meta.refresh()
                render_content.refresh()

            def on_tipo_change(e):
                if state["updating"]:
                    return
                state["tipo"] = e.value or "Todos"
                render_header_meta.refresh()
                render_content.refresh()

            sel_year.on_value_change(on_year_change)
            sel_mes.on_value_change(on_mes_change)
            sel_quien.on_value_change(on_quien_change)
            toggle_tipo.on_value_change(on_tipo_change)

    def handle_data_changed():
        limpiar_cache()
        reload_data(reset_default_period=False)
        render_nav.refresh()
        render_header_meta.refresh()
        render_filter_bar.refresh()
        render_content.refresh()

    @ui.refreshable
    def render_content():
        df_filtered = get_filtered_df()
        tab = state["tab"]
        if tab == "resumen":
            render_resumen(
                df_filtered,
                state["df_todas"],
                state["quien"],
                state["tipo"],
                dark=state["dark"],
                on_navigate=navigate_to,
            )
        elif tab == "transacciones":
            render_transacciones(
                df_filtered,
                on_data_changed=handle_data_changed,
                dark=state["dark"],
                filtros=state["tx_filtros"],
            )
        elif tab == "tecnologia":
            render_tecnologia(
                df_filtered,
                state["df_todas"],
                periodos=state["periodos"],
                quien=state["quien"],
                on_data_changed=handle_data_changed,
                dark=state["dark"],
            )
        elif tab == "presupuestos":
            n_p = len(state["periodos"]) if state["periodos"] else max(
                1, int(df_filtered["mes_año"].dropna().nunique()) if not df_filtered.empty else 1
            )
            render_presupuestos(
                df_filtered,
                n_periodos=n_p,
                on_data_changed=handle_data_changed,
                dark=state["dark"],
            )
        elif tab == "calendario":
            default_ym = state["periodos"][0] if state["periodos"] else None
            render_calendario(
                state["df_todas"],
                default_ym=default_ym,
                on_data_changed=handle_data_changed,
                dark=state["dark"],
            )
        elif tab == "recurrentes":
            render_recurrentes(
                on_data_changed=handle_data_changed,
                dark=state["dark"],
            )
        elif tab == "ahorros":
            render_ahorros(
                state["ahorros"],
                on_data_changed=handle_data_changed,
                dark=state["dark"],
            )
        elif tab == "catalogos":
            render_catalogos(
                on_data_changed=handle_data_changed,
                dark=state["dark"],
            )

    # ── Auto-detect external DB writes (e.g. sync_correos.py / auto-pago cron) ─
    def check_external_db_changes():
        try:
            current_mtime = db_mtime()
        except OSError:
            return
        if current_mtime != state["last_mtime"]:
            reload_data(reset_default_period=False)
            render_nav.refresh()
            render_header_meta.refresh()
            render_filter_bar.refresh()
            render_content.refresh()
            ui.notify("Nuevos datos detectados y actualizados.", type="info", position="top")

    ui.timer(30.0, check_external_db_changes)

    # ── Left Sidebar (Lunch Money layout) ────────────────────────────────────
    with ui.left_drawer(value=True, top_corner=True, bordered=False).props(
        "width=252 breakpoint=1024"
    ).classes("lm-sidebar p-0 flex flex-col justify-between") as drawer:
        with ui.column().classes("w-full gap-0"):
            with ui.row().classes("w-full items-center gap-3 px-5 py-5 mb-2"):
                with ui.element("div").classes(
                    "w-10 h-10 rounded-xl flex items-center justify-center shadow-sm shrink-0"
                ).style(f"background: linear-gradient(135deg, {BRAND_GOLD}, #F59E0B);"):
                    ui.icon("account_balance_wallet", size="22px").style("color: #1F2933;")
                with ui.column().classes("gap-0"):
                    ui.label("Finanzas").classes("text-base font-extrabold tracking-tight leading-tight")
                    ui.label("OpenClaw Personal").classes("text-[11px] font-medium").style(
                        "color: var(--lm-muted);"
                    )

            render_nav()

        with ui.column().classes("w-full px-4 py-4 gap-1.5").style(
            "border-top: 1px solid var(--lm-border);"
        ):
            def do_refresh():
                handle_data_changed()
                ui.notify("Datos actualizados.", type="positive", position="top")

            def toggle_theme():
                state["dark"] = not state["dark"]
                app.storage.user["dark_mode"] = state["dark"]
                dark_controller.value = state["dark"]
                theme_btn.props(f'icon={"light_mode" if state["dark"] else "dark_mode"}')
                theme_btn.text = "Modo claro" if state["dark"] else "Modo oscuro"
                render_content.refresh()

            ui.button("Actualizar datos", icon="refresh", color=None, on_click=do_refresh).props(
                "flat align=left no-caps"
            ).classes("w-full rounded-xl text-xs font-semibold px-3").style(
                "color: var(--lm-text-secondary);"
            )

            theme_btn = ui.button(
                "Modo claro" if state["dark"] else "Modo oscuro",
                icon="light_mode" if state["dark"] else "dark_mode",
                color=None,
                on_click=toggle_theme,
            ).props("flat align=left no-caps").classes(
                "w-full rounded-xl text-xs font-semibold px-3"
            ).style("color: var(--lm-text-secondary);")

            ui.button("Cerrar sesión", icon="logout", color=None, on_click=logout).props(
                "flat align=left no-caps"
            ).classes("w-full rounded-xl text-xs font-semibold px-3").style(
                "color: var(--lm-expense);"
            )

            ultima = ultima_edicion_codigo()
            if ultima:
                ui.label(f"Última edición: {ultima}").classes("text-[11px] px-3 pt-1").style(
                    "color: var(--lm-muted);"
                )

    # ── Top Sticky Header ────────────────────────────────────────────────────
    with ui.header(elevated=False).classes("lm-header px-5 py-3 flex items-center gap-3"):
        ui.button(icon="menu", on_click=drawer.toggle).props(
            'flat round dense aria-label="Abrir menú"'
        ).classes("lg:hidden")
        render_header_meta()

    # ── Main Content Workspace ───────────────────────────────────────────────
    with ui.column().classes("w-full max-w-[1440px] mx-auto px-4 sm:px-6 py-5 gap-0"):
        render_filter_bar()
        render_content()


if __name__ in {"__main__", "__mp_main__"}:
    ui.run(
        host=APP_HOST,
        port=APP_PORT,
        title="Finanzas · Dashboard",
        favicon="💰",
        language="es",
        storage_secret=_get_storage_secret(),
        reload=False,
        show=False,
    )
