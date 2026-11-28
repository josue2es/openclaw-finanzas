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
from data import calcular_kpis
from ui_components import chart_card, empty_state, format_currency, kpi_card


def render_resumen(
    df: pd.DataFrame,
    df_todas: pd.DataFrame,
    quien: str,
    tipo: str,
    dark: bool = False,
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

    # ── 4 KPI Cards ──────────────────────────────────────────────────────────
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
