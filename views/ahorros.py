import pandas as pd
from nicegui import ui

from charts import grafica_ahorros_barra, grafica_ahorros_donut
from config import BRAND_GOLD, BRAND_TEAL
from ui_components import chart_card, empty_state, format_currency


def render_ahorros(ahorros: pd.DataFrame, dark: bool = False):
    """Render the Lunch Money-inspired Savings (Ahorros) view."""
    if ahorros.empty:
        empty_state(
            "savings",
            "Sin cuentas de ahorro registradas",
            "Cuando registres cuentas en la tabla de ahorros, verás aquí tus balances y distribución.",
        )
        return

    total = float(ahorros["saldo"].sum())
    num_cuentas = len(ahorros)
    num_bancos = int(ahorros["banco"].dropna().nunique()) if "banco" in ahorros.columns else 0
    ultima_act = (
        str(ahorros["fecha_actualizacion"].dropna().max())[:10]
        if "fecha_actualizacion" in ahorros.columns and ahorros["fecha_actualizacion"].notna().any()
        else "—"
    )

    # ── Hero Total Savings Banner ────────────────────────────────────────────
    with ui.element("div").classes(
        "lm-card p-6 w-full flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4"
    ):
        with ui.row().classes("items-center gap-4"):
            with ui.element("div").classes(
                "w-12 h-12 rounded-2xl flex items-center justify-center shrink-0"
            ).style(f"background: linear-gradient(135deg, {BRAND_TEAL}, #2D9D78); color: white;"):
                ui.icon("savings", size="26px")
            with ui.column().classes("gap-0.5"):
                ui.label("TOTAL EN AHORROS").classes(
                    "text-xs font-bold uppercase tracking-wider"
                ).style("color: var(--lm-muted);")
                ui.label(format_currency(total)).classes(
                    "lm-mono text-3xl sm:text-4xl font-bold tracking-tight"
                )

        with ui.row().classes("items-center gap-3 flex-wrap"):
            with ui.element("div").classes("px-3.5 py-2 rounded-xl").style(
                "background: var(--lm-surface-subtle); border: 1px solid var(--lm-border);"
            ):
                ui.label("Cuentas").classes("text-[11px] uppercase font-semibold").style(
                    "color: var(--lm-muted);"
                )
                ui.label(f"{num_cuentas}").classes("lm-mono text-base font-bold")
            with ui.element("div").classes("px-3.5 py-2 rounded-xl").style(
                "background: var(--lm-surface-subtle); border: 1px solid var(--lm-border);"
            ):
                ui.label("Bancos").classes("text-[11px] uppercase font-semibold").style(
                    "color: var(--lm-muted);"
                )
                ui.label(f"{num_bancos}").classes("lm-mono text-base font-bold")
            with ui.element("div").classes("px-3.5 py-2 rounded-xl").style(
                "background: var(--lm-surface-subtle); border: 1px solid var(--lm-border);"
            ):
                ui.label("Última actualización").classes("text-[11px] uppercase font-semibold").style(
                    "color: var(--lm-muted);"
                )
                ui.label(ultima_act).classes("lm-mono text-base font-bold")

    # ── Account Cards Strip ──────────────────────────────────────────────────
    sorted_ahorros = ahorros.sort_values("saldo", ascending=False)
    with ui.element("div").classes("grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4 w-full mt-5"):
        for _, row in sorted_ahorros.iterrows():
            saldo = float(row["saldo"])
            pct = (saldo / total * 100) if total > 0 else 0.0
            with ui.element("div").classes("lm-card lm-card-interactive p-4 flex flex-col gap-2.5"):
                with ui.row().classes("w-full items-start justify-between gap-2 no-wrap"):
                    with ui.column().classes("gap-0.5 min-w-0"):
                        ui.label(str(row["nombre"])).classes("text-sm font-bold truncate")
                        ui.label(str(row.get("banco") or "—")).classes("text-xs").style(
                            "color: var(--lm-muted);"
                        )
                    ui.html(
                        f'<span class="lm-pill lm-pill-teal">{row.get("tipo_cuenta") or "Cuenta"}</span>',
                        sanitize=False,
                    )
                ui.label(format_currency(saldo)).classes("lm-mono text-xl font-bold")
                with ui.row().classes("w-full items-center justify-between text-xs"):
                    ui.label(f"{pct:.1f}% del total").style("color: var(--lm-muted);")
                    ui.label(str(row.get("fecha_actualizacion") or "—")[:10]).classes("lm-mono").style(
                        "color: var(--lm-muted);"
                    )

    # ── Charts ───────────────────────────────────────────────────────────────
    with ui.element("div").classes("grid grid-cols-1 lg:grid-cols-2 gap-5 w-full mt-5"):
        chart_card(
            title="Saldo por Cuenta",
            subtitle="Comparativa de saldos agrupados por banco",
            figure=grafica_ahorros_barra(ahorros, dark=dark),
        )
        chart_card(
            title="Distribución de Ahorros",
            subtitle="Participación porcentual de cada cuenta",
            figure=grafica_ahorros_donut(ahorros, dark=dark),
        )

    # ── Detailed Table ───────────────────────────────────────────────────────
    columns = [
        {"name": "nombre", "label": "Cuenta", "field": "nombre", "align": "left", "sortable": True},
        {"name": "banco", "label": "Banco", "field": "banco", "align": "left", "sortable": True},
        {"name": "tipo_cuenta", "label": "Tipo", "field": "tipo_cuenta", "align": "left", "sortable": True},
        {"name": "saldo", "label": "Saldo", "field": "saldo", "align": "right", "sortable": True},
        {
            "name": "fecha_actualizacion",
            "label": "Actualizado",
            "field": "fecha_actualizacion",
            "align": "right",
            "sortable": True,
        },
    ]
    rows = []
    for idx, row in sorted_ahorros.iterrows():
        rows.append(
            {
                "id": int(row["id"]) if "id" in row and pd.notna(row["id"]) else idx,
                "nombre": str(row.get("nombre") or ""),
                "banco": str(row.get("banco") or "—"),
                "tipo_cuenta": str(row.get("tipo_cuenta") or "—"),
                "saldo": float(row["saldo"]),
                "saldo_fmt": format_currency(float(row["saldo"])),
                "fecha_actualizacion": str(row.get("fecha_actualizacion") or "—")[:10],
            }
        )

    with ui.element("div").classes("lm-card w-full mt-5 overflow-hidden"):
        with ui.row().classes("w-full items-center justify-between px-5 py-4").style(
            "border-bottom: 1px solid var(--lm-border);"
        ):
            with ui.column().classes("gap-0.5"):
                ui.label("Detalle de cuentas").classes("text-sm font-bold")
                ui.label("Saldos registrados manualmente por institución").classes("text-xs").style(
                    "color: var(--lm-muted);"
                )
            ui.html(
                f'<span class="lm-pill lm-pill-gold">{num_cuentas} cuenta(s)</span>',
                sanitize=False,
            )

        table = ui.table(columns=columns, rows=rows, row_key="id").classes("lm-table w-full")
        table.add_slot(
            "body-cell-tipo_cuenta",
            """
            <q-td :props="props">
                <span class="lm-pill lm-pill-neutral">{{ props.value }}</span>
            </q-td>
            """,
        )
        table.add_slot(
            "body-cell-saldo",
            """
            <q-td :props="props" class="text-right">
                <span class="lm-mono font-bold" style="color: var(--lm-teal);">{{ props.row.saldo_fmt }}</span>
            </q-td>
            """,
        )
        table.add_slot(
            "body-cell-fecha_actualizacion",
            """
            <q-td :props="props" class="text-right">
                <span class="lm-mono text-xs" style="color: var(--lm-muted);">{{ props.value }}</span>
            </q-td>
            """,
        )
