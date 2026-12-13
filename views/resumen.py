from typing import Callable

import pandas as pd
from nicegui import ui

from charts import (
    grafica_egresos_por_categoria,
    grafica_ingresos_vs_egresos,
    grafica_metodo_pago,
    grafica_metodo_pago_tipo,
    grafica_tendencia_mensual,
    grafica_top_categorias,
)
from config import CLASIFICACION_EGRESO
from data import calcular_kpis, cargar_presupuestos
from ui_components import chart_card, empty_state, esc, format_currency, kpi_card
from views.tecnologia import render_tech_strip


def render_resumen(
    df: pd.DataFrame,
    df_todas: pd.DataFrame,
    quien: str,
    tipo: str,
    dark: bool = False,
    on_navigate: Callable[[str], None] | None = None,
):
    """Render the Lunch Money-inspired Overview (Resumen) tab."""
    if df.empty:
        empty_state(
            "filter_alt_off",
            "No hay transacciones para los filtros seleccionados",
            "Prueba seleccionando otro mes, año, persona o tipo en la barra superior.",
        )
        return

    kpis = calcular_kpis(df, df_todas=df_todas, quien=quien, tipo=tipo)
    delta_label = f"vs. {kpis['periodo_prev']}" if kpis["periodo_prev"] else "vs. mes anterior"

    # ── 4 Primary KPI Cards ──────────────────────────────────────────────────
    with ui.element("div").classes("grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4 w-full"):
        kpi_card(
            title="Ingresos (Efectivo)",
            value=format_currency(kpis["total_ingresos"]),
            icon="south_west",
            accent="income",
            delta=kpis["delta_ingresos"],
            inverse_delta=False,
            delta_label=delta_label,
            subtitle="Entradas en efectivo" if kpis["delta_ingresos"] is None else None,
        )
        kpi_card(
            title="Gastos (Efectivo)",
            value=format_currency(kpis["total_egresos"]),
            icon="north_east",
            accent="expense",
            delta=kpis["delta_egresos"],
            inverse_delta=True,
            delta_label=delta_label,
            subtitle="Salidas en efectivo" if kpis["delta_egresos"] is None else None,
        )
        kpi_card(
            title="Cash Balance",
            value=format_currency(kpis["balance"]),
            icon="account_balance_wallet",
            accent="teal",
            delta=kpis["delta_balance"],
            inverse_delta=False,
            delta_label=delta_label,
            subtitle="Flujo neto en efectivo" if kpis["delta_balance"] is None else None,
        )
        kpi_card(
            title="Card Balance",
            value=format_currency(kpis["card_balance"]),
            icon="credit_card",
            accent="gold",
            delta=kpis["delta_card"],
            inverse_delta=False,
            delta_label=delta_label,
            subtitle="Flujo neto en tarjetas" if kpis["delta_card"] is None else None,
        )

    # ── Compact Insight Strip: Tasa de Ahorro + Monthly Budget Snapshot ──────
    presupuestos = cargar_presupuestos()
    pres_activos = presupuestos[presupuestos["monto_mensual"] > 0]
    has_budget = not pres_activos.empty
    has_rate = kpis["tasa_ahorro"] is not None

    if has_rate or has_budget:
        cols_cls = "grid-cols-1 lg:grid-cols-2" if (has_rate and has_budget) else "grid-cols-1"
        with ui.element("div").classes(f"grid {cols_cls} gap-4 w-full mt-4"):
            if has_rate:
                rate = float(kpis["tasa_ahorro"])
                rate_accent = "var(--lm-income)" if rate >= 20 else ("#D99A00" if rate >= 0 else "var(--lm-expense)")
                with ui.element("div").classes("lm-card px-5 py-4 flex items-center justify-between gap-4 flex-wrap"):
                    with ui.row().classes("items-center gap-3"):
                        with ui.element("div").classes(
                            "w-10 h-10 rounded-xl flex items-center justify-center shrink-0"
                        ).style("background: var(--lm-teal-soft); color: var(--lm-teal);"):
                            ui.icon("trending_up", size="21px")
                        with ui.column().classes("gap-0.5"):
                            ui.label("TASA DE AHORRO DEL PERIODO").classes(
                                "text-[11px] font-bold uppercase tracking-wider"
                            ).style("color: var(--lm-muted);")
                            ui.label(
                                f"Ingresos {format_currency(kpis['all_ingresos'])} · Gastos {format_currency(kpis['all_egresos'])}"
                            ).classes("lm-mono text-xs").style("color: var(--lm-muted);")

                    with ui.row().classes("items-center gap-2.5"):
                        ui.label(f"{rate:.1f}%").classes("lm-mono text-2xl font-bold").style(
                            f"color: {rate_accent};"
                        )
                        if kpis["delta_tasa_ahorro"] is not None:
                            d_r = float(kpis["delta_tasa_ahorro"])
                            pill_cls = "lm-pill lm-pill-income" if d_r >= 0 else "lm-pill lm-pill-expense"
                            arrow = "▲" if d_r > 0 else ("▼" if d_r < 0 else "—")
                            ui.html(
                                f'<span class="{pill_cls} lm-mono">{arrow} {d_r:+.1f} pts</span>',
                                sanitize=False,
                            )

            if has_budget:
                n_months = max(1, int(df["mes_año"].dropna().nunique()))
                total_budget = float(pres_activos["monto_mensual"].sum()) * n_months
                egresos_df = df[(df["clasificacion"].isin(CLASIFICACION_EGRESO)) & (df["monto"] < 0)]
                budget_cats = set(pres_activos["categoria"].tolist())
                spent_in_budget = float(
                    egresos_df[egresos_df["categoria"].isin(budget_cats)]["monto"].abs().sum()
                )
                ratio = (spent_in_budget / total_budget) if total_budget > 0 else 0.0
                bar_color = "negative" if ratio > 1.0 else ("warning" if ratio >= 0.8 else "primary")

                with ui.element("div").classes("lm-card px-5 py-4 flex flex-col gap-2"):
                    with ui.row().classes("w-full items-center justify-between gap-2"):
                        with ui.row().classes("items-center gap-2"):
                            ui.icon("pie_chart", size="18px").style("color: var(--lm-teal);")
                            ui.label("PRESUPUESTO").classes(
                                "text-[11px] font-bold uppercase tracking-wider"
                            ).style("color: var(--lm-muted);")
                        with ui.row().classes("items-center gap-2"):
                            ui.label(
                                f"{format_currency(spent_in_budget)} / {format_currency(total_budget)} ({ratio * 100:.0f}%)"
                            ).classes("lm-mono text-xs font-bold")
                            if on_navigate is not None:
                                ui.button(
                                    "Ver detalle",
                                    on_click=lambda: on_navigate("presupuestos"),
                                ).props("flat dense no-caps color=primary").classes("text-xs px-1.5")
                    ui.linear_progress(value=min(ratio, 1.0), show_value=False).props(
                        f"rounded size=8px color={bar_color} track-color=grey-4"
                    ).classes("w-full")

    # ── Tecnología & IA snapshot (links to its own tab) ──────────────────────
    render_tech_strip(df, dark=dark, on_navigate=on_navigate)

    # ── 6 Charts in a responsive 2-column grid ───────────────────────────────
    with ui.element("div").classes("grid grid-cols-1 lg:grid-cols-2 gap-5 w-full mt-5"):
        chart_card(
            title="Egresos por Tipo de Pago y Categoría",
            subtitle="Desglose de salidas agrupadas por método de pago",
            figure=grafica_metodo_pago(df, dark=dark),
        )
        chart_card(
            title="Balance por Tipo de Pago",
            subtitle="Saldo neto (ingresos menos egresos) por método",
            figure=grafica_metodo_pago_tipo(df, dark=dark),
        )
        chart_card(
            title="Ingresos vs Gastos por Periodo",
            subtitle="Comparativa mensual de entradas y salidas",
            figure=grafica_ingresos_vs_egresos(df, dark=dark),
        )
        chart_card(
            title="Egresos por Categoría",
            subtitle="Distribución porcentual del gasto total",
            figure=grafica_egresos_por_categoria(df, dark=dark),
        )
        chart_card(
            title="Balance Neto Mensual",
            subtitle="Tendencia del flujo neto a lo largo del tiempo",
            figure=grafica_tendencia_mensual(df, dark=dark),
        )
        chart_card(
            title="Top Categorías de Gasto",
            subtitle="Las 8 categorías con mayor monto acumulado",
            figure=grafica_top_categorias(df, dark=dark),
        )
