import calendar
from datetime import date
from typing import Callable

import pandas as pd
from nicegui import ui

from config import BRAND_TEAL
from data import cargar_cuotas, db_mtime
from ui_components import (
    category_badge_style,
    esc,
    format_currency,
    open_transaction_dialog,
)

_MESES_ES = [
    "", "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
    "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre",
]
_DIAS_ES = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]


def render_calendario(
    df_todas: pd.DataFrame,
    default_ym: str | None,
    on_data_changed: Callable[[], None],
    dark: bool = False,
):
    """Render a Lunch Money-inspired monthly cash-flow & recurring bills calendar."""
    hoy = date.today()
    if default_ym and len(default_ym) == 7 and "-" in default_ym:
        y_init, m_init = int(default_ym[:4]), int(default_ym[5:7])
    else:
        y_init, m_init = hoy.year, hoy.month

    cal_state = {
        "year": y_init,
        "month": m_init,
        "selected_day": hoy.isoformat() if (y_init == hoy.year and m_init == hoy.month) else f"{y_init:04d}-{m_init:02d}-01",
    }

    cuotas_all = cargar_cuotas(db_mtime())
    tx_dialog = ui.dialog()

    @ui.refreshable
    def render_body():
        y, m = cal_state["year"], cal_state["month"]
        ym = f"{y:04d}-{m:02d}"

        # Filter transactions for this month
        month_tx = (
            df_todas[df_todas["mes_año"] == ym].copy()
            if not df_todas.empty
            else pd.DataFrame()
        )
        if not month_tx.empty:
            month_tx["dia_str"] = month_tx["fecha"].dt.strftime("%Y-%m-%d")

        # Filter pending cuotas scheduled in this month
        month_cuotas = (
            cuotas_all[cuotas_all["fecha_programada"].astype(str).str.slice(0, 7) == ym].copy()
            if not cuotas_all.empty
            else pd.DataFrame()
        )
        if not month_cuotas.empty:
            month_cuotas["dia_str"] = month_cuotas["fecha_programada"].astype(str).str.slice(0, 10)

        # Group by day
        tx_by_day: dict[str, list[dict]] = {}
        inc_by_day: dict[str, float] = {}
        exp_by_day: dict[str, float] = {}
        if not month_tx.empty:
            for r in month_tx.to_dict("records"):
                dstr = str(r["dia_str"])
                tx_by_day.setdefault(dstr, []).append(r)
                val = float(r["monto"])
                if val >= 0:
                    inc_by_day[dstr] = inc_by_day.get(dstr, 0.0) + val
                else:
                    exp_by_day[dstr] = exp_by_day.get(dstr, 0.0) + abs(val)

        cuotas_by_day: dict[str, list[dict]] = {}
        if not month_cuotas.empty:
            for r in month_cuotas.to_dict("records"):
                cuotas_by_day.setdefault(str(r["dia_str"]), []).append(r)

        month_inc = sum(inc_by_day.values())
        month_exp = sum(exp_by_day.values())
        month_bills = len(month_cuotas)

        def shift_month(delta: int):
            nm = cal_state["month"] + delta
            ny = cal_state["year"] + (nm - 1) // 12
            nm = ((nm - 1) % 12) + 1
            cal_state["year"] = ny
            cal_state["month"] = nm
            cal_state["selected_day"] = (
                hoy.isoformat() if (ny == hoy.year and nm == hoy.month) else f"{ny:04d}-{nm:02d}-01"
            )
            render_body.refresh()

        def jump_today():
            cal_state["year"] = hoy.year
            cal_state["month"] = hoy.month
            cal_state["selected_day"] = hoy.isoformat()
            render_body.refresh()

        # ── Month Navigation & Summary Bar ───────────────────────────────────
        with ui.element("div").classes(
            "lm-card w-full px-5 py-3.5 mb-4 flex flex-wrap items-center justify-between gap-4"
        ):
            with ui.row().classes("items-center gap-2"):
                ui.button(icon="chevron_left", on_click=lambda: shift_month(-1)).props(
                    'flat round dense aria-label="Mes calendario anterior"'
                )
                ui.label(f"{_MESES_ES[m]} {y}").classes("text-base font-extrabold min-w-[155px] text-center")
                ui.button(icon="chevron_right", on_click=lambda: shift_month(1)).props(
                    'flat round dense aria-label="Mes calendario siguiente"'
                )
                ui.button("Hoy", on_click=jump_today).props("outline dense no-caps color=primary").classes(
                    "rounded-lg px-3 text-xs font-semibold ml-1"
                )

            with ui.row().classes("items-center gap-4 flex-wrap"):
                with ui.row().classes("items-center gap-1.5"):
                    ui.label("Ingresos:").classes("text-xs").style("color: var(--lm-muted);")
                    ui.label(format_currency(month_inc, signed=True) if month_inc else "$0.00").classes(
                        "lm-mono text-sm font-bold"
                    ).style("color: var(--lm-income);")
                with ui.row().classes("items-center gap-1.5"):
                    ui.label("Gastos:").classes("text-xs").style("color: var(--lm-muted);")
                    ui.label(f"-{format_currency(month_exp)}" if month_exp else "$0.00").classes(
                        "lm-mono text-sm font-bold"
                    ).style("color: var(--lm-expense);")
                ui.html(
                    f'<span class="lm-pill lm-pill-gold lm-mono">{month_bills} pago(s) programado(s)</span>',
                    sanitize=False,
                )

        # ── Calendar Grid Card ───────────────────────────────────────────────
        weeks = calendar.Calendar(firstweekday=0).monthdayscalendar(y, m)
        hoy_str = hoy.isoformat()
        day_cells: dict[str, ui.element] = {}
        _SELECTED_STYLE = "background: var(--lm-teal-soft); border: 2px solid var(--lm-teal);"
        _DEFAULT_STYLE = "background: var(--lm-surface-subtle); border: 1px solid var(--lm-border);"

        def select_day(ds: str):
            prev = cal_state["selected_day"]
            if prev == ds:
                return
            cal_state["selected_day"] = ds
            if prev in day_cells:
                day_cells[prev].style(_DEFAULT_STYLE)
            if ds in day_cells:
                day_cells[ds].style(_SELECTED_STYLE)
            render_day_detail.refresh()

        with ui.element("div").classes("lm-card w-full p-4 overflow-x-auto"):
            with ui.element("div").classes("min-w-[640px] w-full"):
                # Weekday headers
                with ui.element("div").classes("grid grid-cols-7 gap-2 mb-2"):
                    for dname in _DIAS_ES:
                        ui.label(dname).classes(
                            "text-center text-[11px] font-bold uppercase tracking-wider py-1"
                        ).style("color: var(--lm-muted);")

                # Day cells
                for week in weeks:
                    with ui.element("div").classes("grid grid-cols-7 gap-2 mb-2"):
                        for day_num in week:
                            if day_num == 0:
                                ui.element("div").classes("h-24 rounded-xl opacity-30").style(
                                    "background: var(--lm-surface-subtle);"
                                )
                                continue

                            dstr = f"{y:04d}-{m:02d}-{day_num:02d}"
                            is_today = dstr == hoy_str
                            is_selected = dstr == cal_state["selected_day"]
                            inc = inc_by_day.get(dstr, 0.0)
                            exp = exp_by_day.get(dstr, 0.0)
                            bills = cuotas_by_day.get(dstr, [])

                            cell = (
                                ui.element("div")
                                .classes(
                                    "h-24 rounded-xl p-2 flex flex-col justify-between cursor-pointer transition-all"
                                )
                                .style(_SELECTED_STYLE if is_selected else _DEFAULT_STYLE)
                                .on("click", lambda ds=dstr: select_day(ds))
                            )
                            day_cells[dstr] = cell
                            with cell:
                                with ui.row().classes("w-full items-center justify-between no-wrap"):
                                    day_badge = (
                                        "w-6 h-6 rounded-full flex items-center justify-center text-xs font-bold"
                                        if is_today
                                        else "text-xs font-bold"
                                    )
                                    day_style = (
                                        f"background: {BRAND_TEAL}; color: white;"
                                        if is_today
                                        else "color: var(--lm-text);"
                                    )
                                    with ui.element("div").classes(day_badge).style(day_style):
                                        ui.label(str(day_num))

                                    if bills:
                                        ui.html(
                                            f'<span class="lm-pill lm-pill-gold lm-mono" '
                                            f'style="padding:0 6px;font-size:10px;">{len(bills)} bill</span>',
                                            sanitize=False,
                                        )

                                with ui.column().classes("w-full gap-0.5 items-end"):
                                    if inc > 0:
                                        ui.label(f"+${inc:,.0f}").classes(
                                            "lm-mono text-[11px] font-bold leading-tight"
                                        ).style("color: var(--lm-income);")
                                    if exp > 0:
                                        ui.label(f"-${exp:,.0f}").classes(
                                            "lm-mono text-[11px] font-bold leading-tight"
                                        ).style("color: var(--lm-expense);")

        # ── Selected Day Detail Panel (refreshes independently of the grid) ──
        @ui.refreshable
        def render_day_detail():
            sel_day = cal_state["selected_day"]
            day_txs = tx_by_day.get(sel_day, [])
            day_bills = cuotas_by_day.get(sel_day, [])

            with ui.element("div").classes("lm-card w-full mt-5 overflow-hidden"):
                with ui.row().classes("w-full items-center justify-between px-5 py-3.5 flex-wrap gap-2").style(
                    "border-bottom: 1px solid var(--lm-border);"
                ):
                    with ui.row().classes("items-center gap-2"):
                        ui.icon("today", size="19px").style("color: var(--lm-teal);")
                        ui.label(f"Detalle del {sel_day}").classes("text-sm font-bold lm-mono")
                        ui.html(
                            f'<span class="lm-pill lm-pill-teal">{len(day_txs)} mov.</span>',
                            sanitize=False,
                        )
                        if day_bills:
                            ui.html(
                                f'<span class="lm-pill lm-pill-gold">{len(day_bills)} programado(s)</span>',
                                sanitize=False,
                            )
                    ui.button(
                        "Agregar en este día",
                        icon="add",
                        on_click=lambda ds=sel_day: open_transaction_dialog(
                            tx_dialog, on_data_changed, None, default_date=ds
                        ),
                    ).props("outline dense no-caps color=primary").classes(
                        "rounded-lg px-3 text-xs font-semibold"
                    )

                if not day_txs and not day_bills:
                    with ui.row().classes("w-full items-center justify-center py-8"):
                        ui.label("Sin movimientos ni pagos programados en esta fecha.").classes("text-xs").style(
                            "color: var(--lm-muted);"
                        )
                else:
                    with ui.column().classes("w-full gap-0"):
                        for bill in day_bills:
                            with ui.row().classes(
                                "w-full items-center justify-between px-5 py-3 gap-3 flex-wrap"
                            ).style("border-bottom: 1px solid var(--lm-border); background: var(--lm-gold-soft);"):
                                with ui.row().classes("items-center gap-2.5"):
                                    ui.icon("event_repeat", size="18px").style("color: #B47800;")
                                    ui.label(str(bill["plan_nombre"])).classes("text-sm font-bold")
                                    ui.html(
                                        '<span class="lm-pill lm-pill-gold">Pago programado</span>',
                                        sanitize=False,
                                    )
                                ui.label(format_currency(float(bill["monto_cuota"]))).classes(
                                    "lm-mono text-sm font-bold"
                                )

                        for idx_t, tx in enumerate(day_txs):
                            mval = float(tx["monto"])
                            cname = str(tx["categoria"]) if pd.notna(tx.get("categoria")) and tx.get("categoria") else "Sin categoría"
                            b_style = (
                                "border-bottom: 1px solid var(--lm-border);" if idx_t < len(day_txs) - 1 else ""
                            )
                            with ui.row().classes(
                                "w-full items-center justify-between px-5 py-3 gap-3 flex-wrap"
                            ).style(b_style):
                                with ui.row().classes("items-center gap-2.5"):
                                    ui.label(str(tx.get("descripcion") or "—")).classes("text-sm font-medium")
                                    ui.html(
                                        f'<span class="lm-pill" style="{category_badge_style(cname, dark=dark)}">'
                                        f"{esc(cname)}</span>",
                                        sanitize=False,
                                    )
                                    ui.label(str(tx.get("metodo_pago") or "—")).classes("text-xs").style(
                                        "color: var(--lm-muted);"
                                    )
                                ui.label(format_currency(mval, signed=True)).classes("lm-mono text-sm font-bold").style(
                                    "color: var(--lm-income);" if mval >= 0 else "color: var(--lm-expense);"
                                )

        render_day_detail()

    render_body()
