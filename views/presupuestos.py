from typing import Callable

import pandas as pd
from nicegui import ui

from config import BRAND_TEAL
from data import cargar_presupuestos, egresos_df, guardar_presupuesto, guardar_presupuestos_lote
from ui_components import (
    category_pill,
    dialog_actions,
    dialog_header,
    empty_state,
    esc,
    format_currency,
    kpi_card,
)


def render_presupuestos(
    df: pd.DataFrame,
    n_periodos: int,
    on_data_changed: Callable[[], None],
    dark: bool = False,
):
    """Render the Lunch Money-inspired Monthly Budgets (Presupuestos) view."""
    presupuestos = cargar_presupuestos()
    months_scale = max(1, n_periodos)

    # Calculate actual spending per category for the selected period(s)
    egresos = egresos_df(df)
    spent_by_cat: dict[str, float] = (
        egresos.groupby("categoria")["monto"].sum().abs().to_dict() if not egresos.empty else {}
    )

    edit_one_dialog = ui.dialog()
    batch_dialog = ui.dialog()

    def open_single_budget_dialog(cat_id: int, cat_name: str, current_monthly: float):
        edit_one_dialog.clear()
        with edit_one_dialog, ui.card().classes("lm-dialog-card w-full max-w-sm p-6 gap-0"):
            dialog_header("Presupuesto mensual", edit_one_dialog.close, subtitle=cat_name, margin_cls="mb-3")

            f_monto = ui.number(
                "Tope mensual ($)",
                value=float(current_monthly),
                min=0.0,
                step=10.0,
                format="%.2f",
            ).props("outlined dense autofocus prefix=$").classes("w-full mt-2")
            ui.label("Usa $0 para quitar el presupuesto de esta categoría.").classes("text-xs mt-1.5").style(
                "color: var(--lm-muted);"
            )

            def save():
                guardar_presupuesto(cat_id, float(f_monto.value or 0.0))
                edit_one_dialog.close()
                ui.notify(f"Presupuesto de '{cat_name}' guardado.", type="positive")
                on_data_changed()

            f_monto.on("keydown.enter", lambda _: save())
            dialog_actions(edit_one_dialog.close, "Guardar", save)

        edit_one_dialog.open()

    def open_batch_dialog():
        batch_dialog.clear()
        inputs: list[tuple[int, ui.number]] = []
        with batch_dialog, ui.card().classes("lm-dialog-card w-full max-w-lg p-6 gap-0"):
            dialog_header(
                "Configurar presupuestos mensuales",
                batch_dialog.close,
                subtitle="Define el tope mensual por categoría ($0 = sin tope)",
                margin_cls="mb-3",
            )

            with ui.scroll_area().classes("w-full h-[380px] pr-2"):
                with ui.column().classes("w-full gap-2.5"):
                    for row in presupuestos.to_dict("records"):
                        cid = int(row["categoria_id"])
                        cname = str(row["categoria"])
                        curr = float(row["monto_mensual"])
                        with ui.row().classes("w-full items-center justify-between gap-3 no-wrap"):
                            category_pill(cname, dark=dark)
                            inp = ui.number(
                                value=curr, min=0.0, step=10.0, format="%.2f"
                            ).props("outlined dense prefix=$").classes("w-36")
                            inputs.append((cid, inp))

            def save_all():
                items = [(cid, float(inp.value or 0.0)) for cid, inp in inputs]
                guardar_presupuestos_lote(items)
                batch_dialog.close()
                ui.notify("Presupuestos actualizados.", type="positive")
                on_data_changed()

            dialog_actions(batch_dialog.close, "Guardar todo", save_all)

        batch_dialog.open()

    def render_unbudgeted_card(unbudgeted_df: pd.DataFrame, *, empty_mode: bool):
        items = sorted(
            [
                (int(r["categoria_id"]), str(r["categoria"]), spent_by_cat.get(str(r["categoria"]), 0.0))
                for r in unbudgeted_df.to_dict("records")
                if spent_by_cat.get(str(r["categoria"]), 0.0) > 0
            ],
            key=lambda x: x[2],
            reverse=True,
        )
        if not items:
            return
        with ui.element("div").classes("lm-card w-full mt-5 overflow-hidden"):
            with ui.row().classes("w-full items-center justify-between px-5 py-3.5").style(
                "border-bottom: 1px solid var(--lm-border);"
            ):
                if empty_mode:
                    ui.label("Categorías con gasto en este periodo").classes("text-sm font-bold")
                    ui.label("Fija un tope rápido").classes("text-xs").style("color: var(--lm-muted);")
                else:
                    with ui.row().classes("items-center gap-2"):
                        ui.label("Gastos sin presupuesto asignado").classes("text-sm font-bold")
                        ui.html(f'<span class="lm-pill lm-pill-neutral">{len(items)}</span>', sanitize=False)
                    ui.label(f"Total: {format_currency(sum(x[2] for x in items))}").classes(
                        "lm-mono text-xs font-bold"
                    ).style("color: var(--lm-muted);")

            with ui.column().classes("w-full gap-0"):
                for idx_u, (cid, cname, spent_val) in enumerate(items):
                    b_style = "border-bottom: 1px solid var(--lm-border);" if idx_u < len(items) - 1 else ""
                    with ui.row().classes(
                        "w-full items-center justify-between px-5 py-3 gap-3 flex-wrap"
                    ).style(b_style):
                        category_pill(cname, dark=dark)
                        with ui.row().classes("items-center gap-3"):
                            lbl = f"Gastado: {format_currency(spent_val)}" if empty_mode else format_currency(spent_val)
                            ui.label(lbl).classes("lm-mono text-sm font-semibold")
                            ui.button(
                                "Fijar tope",
                                icon="add",
                                on_click=lambda cid=cid, cn=cname, sv=spent_val: open_single_budget_dialog(
                                    cid, cn, round(sv / months_scale, -1) or round(sv, 2)
                                ),
                            ).props("outline dense no-caps color=primary").classes(
                                "rounded-lg px-3 text-xs font-semibold"
                            )

    # ── Header Action Bar ────────────────────────────────────────────────────
    with ui.row().classes("w-full items-center justify-between gap-3 flex-wrap mb-4"):
        scale_note = (
            f"Topes escalados a {months_scale} periodos seleccionados"
            if months_scale > 1
            else "Seguimiento mensual de gasto vs. tope por categoría"
        )
        ui.label(scale_note).classes("text-sm font-semibold").style("color: var(--lm-muted);")

        ui.button("Configurar presupuestos", icon="tune", on_click=open_batch_dialog).props(
            "unelevated no-caps"
        ).classes("rounded-xl px-4 text-xs font-semibold").style(
            f"background-color: {BRAND_TEAL}; color: white;"
        )

    if presupuestos.empty:
        empty_state(
            "pie_chart",
            "No hay categorías activas",
            "Crea categorías en la sección Catálogos para empezar a configurar presupuestos.",
        )
        return

    budgeted = presupuestos[presupuestos["monto_mensual"] > 0].copy()
    unbudgeted = presupuestos[presupuestos["monto_mensual"] <= 0].copy()

    if budgeted.empty:
        empty_state(
            "pie_chart",
            "Aún no has configurado presupuestos",
            "Haz clic en 'Configurar presupuestos' para asignar un tope mensual a tus categorías clave.",
        )
        render_unbudgeted_card(unbudgeted, empty_mode=True)
        return

    # ── Compute Summary KPIs ─────────────────────────────────────────────────
    budgeted["target_period"] = budgeted["monto_mensual"] * months_scale
    budgeted["gastado"] = budgeted["categoria"].map(lambda c: spent_by_cat.get(str(c), 0.0))
    budgeted["restante"] = budgeted["target_period"] - budgeted["gastado"]
    budgeted["pct"] = budgeted["gastado"].div(budgeted["target_period"]).where(budgeted["target_period"] > 0, 0.0)
    budgeted = budgeted.sort_values("pct", ascending=False)

    total_target = float(budgeted["target_period"].sum())
    total_spent = float(budgeted["gastado"].sum())
    total_remaining = total_target - total_spent
    overall_pct = (total_spent / total_target) if total_target > 0 else 0.0
    over_count = int((budgeted["pct"] > 1.0).sum())

    with ui.element("div").classes("grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4 w-full"):
        kpi_card(
            title="Presupuestado",
            value=format_currency(total_target),
            icon="pie_chart",
            accent="teal",
            subtitle=f"{len(budgeted)} categoría(s) con tope",
        )
        kpi_card(
            title="Gastado (en presupuesto)",
            value=format_currency(total_spent),
            icon="shopping_bag",
            accent="expense" if overall_pct > 1.0 else "gold",
            subtitle=f"{overall_pct * 100:.0f}% utilizado",
        )
        kpi_card(
            title="Disponible" if total_remaining >= 0 else "Excedido",
            value=format_currency(abs(total_remaining)),
            icon="savings" if total_remaining >= 0 else "warning_amber",
            accent="income" if total_remaining >= 0 else "expense",
            subtitle="Margen restante del periodo" if total_remaining >= 0 else "Por encima del tope total",
        )
        kpi_card(
            title="Categorías excedidas",
            value=f"{over_count}",
            icon="check_circle" if over_count == 0 else "error_outline",
            accent="income" if over_count == 0 else "expense",
            subtitle="Todo en orden" if over_count == 0 else "Requieren atención",
        )

    # ── Budgeted Categories List ─────────────────────────────────────────────
    with ui.element("div").classes("lm-card w-full mt-5 overflow-hidden"):
        with ui.row().classes("w-full items-center justify-between px-5 py-4").style(
            "border-bottom: 1px solid var(--lm-border);"
        ):
            with ui.row().classes("items-center gap-2"):
                ui.label("Presupuesto por categoría").classes("text-sm font-bold")
                ui.html(f'<span class="lm-pill lm-pill-teal">{len(budgeted)}</span>', sanitize=False)
            ui.label("Verde < 80% · Ámbar 80–100% · Rojo > 100%").classes("text-xs hidden sm:block").style(
                "color: var(--lm-muted);"
            )

        with ui.column().classes("w-full gap-0"):
            rows_list = budgeted.to_dict("records")
            for idx_b, row in enumerate(rows_list):
                cid = int(row["categoria_id"])
                cname = str(row["categoria"])
                monthly_cap = float(row["monto_mensual"])
                target_val = float(row["target_period"])
                spent_val = float(row["gastado"])
                rem_val = float(row["restante"])
                pct = float(row["pct"])

                if pct > 1.0:
                    bar_color, status_cls = "negative", "lm-pill lm-pill-expense"
                    status_txt = f"Excedido {format_currency(abs(rem_val))}"
                elif pct >= 0.8:
                    bar_color, status_cls = "warning", "lm-pill lm-pill-gold"
                    status_txt = f"Quedan {format_currency(rem_val)}"
                else:
                    bar_color, status_cls = "primary", "lm-pill lm-pill-income"
                    status_txt = f"Quedan {format_currency(rem_val)}"

                b_style = "border-bottom: 1px solid var(--lm-border);" if idx_b < len(rows_list) - 1 else ""
                with ui.column().classes("w-full px-5 py-4 gap-2").style(b_style):
                    with ui.row().classes("w-full items-center justify-between gap-3 flex-wrap"):
                        with ui.row().classes("items-center gap-2.5"):
                            category_pill(cname, dark=dark)
                            ui.html(
                                f'<span class="{status_cls} lm-mono">{esc(status_txt)}</span>',
                                sanitize=False,
                            )

                        with ui.row().classes("items-center gap-3"):
                            ui.label(
                                f"{format_currency(spent_val)} / {format_currency(target_val)} ({pct * 100:.0f}%)"
                            ).classes("lm-mono text-sm font-bold")
                            ui.button(
                                icon="edit",
                                on_click=lambda cid=cid, cn=cname, mc=monthly_cap: open_single_budget_dialog(
                                    cid, cn, mc
                                ),
                            ).props('flat round dense size=sm color=primary aria-label="Editar presupuesto"').tooltip(
                                "Editar presupuesto"
                            )

                    ui.linear_progress(value=min(pct, 1.0), show_value=False).props(
                        f"rounded size=9px color={bar_color} track-color=grey-4"
                    ).classes("w-full")

    # ── Unbudgeted categories with spending in this period ───────────────────
    render_unbudgeted_card(unbudgeted, empty_mode=False)
