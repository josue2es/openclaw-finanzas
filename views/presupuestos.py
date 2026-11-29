from typing import Callable

import pandas as pd
from nicegui import ui

from config import BRAND_TEAL, CLASIFICACION_EGRESO
from data import cargar_presupuestos, guardar_presupuesto, guardar_presupuestos_lote
from ui_components import category_badge_style, empty_state, esc, format_currency, kpi_card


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
    egresos = (
        df[(df["clasificacion"].isin(CLASIFICACION_EGRESO)) & (df["monto"] < 0)]
        if not df.empty
        else pd.DataFrame(columns=["categoria", "monto"])
    )
    spent_by_cat: dict[str, float] = (
        egresos.groupby("categoria")["monto"].sum().abs().to_dict() if not egresos.empty else {}
    )

    edit_one_dialog = ui.dialog()
    batch_dialog = ui.dialog()

    def open_single_budget_dialog(cat_id: int, cat_name: str, current_monthly: float):
        edit_one_dialog.clear()
        with edit_one_dialog, ui.card().classes("lm-dialog-card w-full max-w-sm p-6 gap-0"):
            with ui.row().classes("w-full items-center justify-between mb-3"):
                with ui.column().classes("gap-0"):
                    ui.label("Presupuesto mensual").classes("text-base font-bold")
                    ui.label(cat_name).classes("text-xs").style("color: var(--lm-muted);")
                ui.button(icon="close", on_click=edit_one_dialog.close).props("flat round dense")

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

            with ui.row().classes("w-full justify-end gap-2 mt-5"):
                ui.button("Cancelar", on_click=edit_one_dialog.close).props("flat no-caps")
                ui.button("Guardar", icon="check", on_click=save).props("unelevated no-caps").classes(
                    "rounded-xl px-4 font-semibold"
                ).style(f"background-color: {BRAND_TEAL}; color: white;")

        edit_one_dialog.open()

    def open_batch_dialog():
        batch_dialog.clear()
        inputs: list[tuple[int, ui.number]] = []
        with batch_dialog, ui.card().classes("lm-dialog-card w-full max-w-lg p-6 gap-0"):
            with ui.row().classes("w-full items-center justify-between mb-3"):
                with ui.column().classes("gap-0"):
                    ui.label("Configurar presupuestos mensuales").classes("text-base font-bold")
                    ui.label("Define el tope mensual por categoría ($0 = sin tope)").classes("text-xs").style(
                        "color: var(--lm-muted);"
                    )
                ui.button(icon="close", on_click=batch_dialog.close).props("flat round dense")

            with ui.scroll_area().classes("w-full h-[380px] pr-2"):
                with ui.column().classes("w-full gap-2.5"):
                    for _, row in presupuestos.iterrows():
                        cid = int(row["categoria_id"])
                        cname = str(row["categoria"])
                        curr = float(row["monto_mensual"])
                        with ui.row().classes("w-full items-center justify-between gap-3 no-wrap"):
                            ui.html(
                                f'<span class="lm-pill" style="{category_badge_style(cname, dark=dark)}">'
                                f"{esc(cname)}</span>",
                                sanitize=False,
                            )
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

            with ui.row().classes("w-full justify-end gap-2 mt-5"):
                ui.button("Cancelar", on_click=batch_dialog.close).props("flat no-caps")
                ui.button("Guardar todo", icon="check", on_click=save_all).props(
                    "unelevated no-caps"
                ).classes("rounded-xl px-5 font-semibold").style(
                    f"background-color: {BRAND_TEAL}; color: white;"
                )

        batch_dialog.open()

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
        # Also show categories with spending this period for 1-click setup
        if spent_by_cat:
            with ui.element("div").classes("lm-card w-full mt-5 overflow-hidden"):
                with ui.row().classes("w-full items-center justify-between px-5 py-3.5").style(
                    "border-bottom: 1px solid var(--lm-border);"
                ):
                    ui.label("Categorías con gasto en este periodo").classes("text-sm font-bold")
                    ui.label("Fija un tope rápido").classes("text-xs").style("color: var(--lm-muted);")
                with ui.column().classes("w-full gap-0"):
                    active_unbudgeted = [
                        (int(r["categoria_id"]), str(r["categoria"]), spent_by_cat.get(str(r["categoria"]), 0.0))
                        for _, r in unbudgeted.iterrows()
                        if spent_by_cat.get(str(r["categoria"]), 0.0) > 0
                    ]
                    active_unbudgeted.sort(key=lambda x: x[2], reverse=True)
                    for idx_u, (cid, cname, spent_val) in enumerate(active_unbudgeted):
                        b_style = (
                            "border-bottom: 1px solid var(--lm-border);" if idx_u < len(active_unbudgeted) - 1 else ""
                        )
                        with ui.row().classes(
                            "w-full items-center justify-between px-5 py-3 gap-3 flex-wrap"
                        ).style(b_style):
                            ui.html(
                                f'<span class="lm-pill" style="{category_badge_style(cname, dark=dark)}">'
                                f"{esc(cname)}</span>",
                                sanitize=False,
                            )
                            with ui.row().classes("items-center gap-3"):
                                ui.label(f"Gastado: {format_currency(spent_val)}").classes(
                                    "lm-mono text-sm font-semibold"
                                )
                                ui.button(
                                    "Fijar tope",
                                    icon="add",
                                    on_click=lambda cid=cid, cn=cname, sv=spent_val: open_single_budget_dialog(
                                        cid, cn, round(sv / months_scale, -1) or round(sv, 2)
                                    ),
                                ).props("outline dense no-caps color=primary").classes(
                                    "rounded-lg px-3 text-xs font-semibold"
                                )
        return

    # ── Compute Summary KPIs ─────────────────────────────────────────────────
    budgeted["target_period"] = budgeted["monto_mensual"] * months_scale
    budgeted["gastado"] = budgeted["categoria"].map(lambda c: spent_by_cat.get(str(c), 0.0))
    budgeted["restante"] = budgeted["target_period"] - budgeted["gastado"]
    budgeted["pct"] = budgeted.apply(
        lambda r: (r["gastado"] / r["target_period"]) if r["target_period"] > 0 else 0.0, axis=1
    )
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
            rows_list = list(budgeted.iterrows())
            for idx_b, (_, row) in enumerate(rows_list):
                cid = int(row["categoria_id"])
                cname = str(row["categoria"])
                monthly_cap = float(row["monto_mensual"])
                target_val = float(row["target_period"])
                spent_val = float(row["gastado"])
                rem_val = float(row["restante"])
                pct = float(row["pct"])

                if pct > 1.0:
                    bar_color = "negative"
                    status_cls = "lm-pill lm-pill-expense"
                    status_txt = f"Excedido {format_currency(abs(rem_val))}"
                elif pct >= 0.8:
                    bar_color = "warning"
                    status_cls = "lm-pill lm-pill-gold"
                    status_txt = f"Quedan {format_currency(rem_val)}"
                else:
                    bar_color = "primary"
                    status_cls = "lm-pill lm-pill-income"
                    status_txt = f"Quedan {format_currency(rem_val)}"

                b_style = "border-bottom: 1px solid var(--lm-border);" if idx_b < len(rows_list) - 1 else ""
                with ui.column().classes("w-full px-5 py-4 gap-2").style(b_style):
                    with ui.row().classes("w-full items-center justify-between gap-3 flex-wrap"):
                        with ui.row().classes("items-center gap-2.5"):
                            ui.html(
                                f'<span class="lm-pill" style="{category_badge_style(cname, dark=dark)}">'
                                f"{esc(cname)}</span>",
                                sanitize=False,
                            )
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
    unbudgeted_spent = [
        (int(r["categoria_id"]), str(r["categoria"]), spent_by_cat.get(str(r["categoria"]), 0.0))
        for _, r in unbudgeted.iterrows()
        if spent_by_cat.get(str(r["categoria"]), 0.0) > 0
    ]
    unbudgeted_spent.sort(key=lambda x: x[2], reverse=True)

    if unbudgeted_spent:
        with ui.element("div").classes("lm-card w-full mt-5 overflow-hidden"):
            with ui.row().classes("w-full items-center justify-between px-5 py-3.5").style(
                "border-bottom: 1px solid var(--lm-border);"
            ):
                with ui.row().classes("items-center gap-2"):
                    ui.label("Gastos sin presupuesto asignado").classes("text-sm font-bold")
                    ui.html(
                        f'<span class="lm-pill lm-pill-neutral">{len(unbudgeted_spent)}</span>',
                        sanitize=False,
                    )
                ui.label(
                    f"Total: {format_currency(sum(x[2] for x in unbudgeted_spent))}"
                ).classes("lm-mono text-xs font-bold").style("color: var(--lm-muted);")

            with ui.column().classes("w-full gap-0"):
                for idx_u, (cid, cname, spent_val) in enumerate(unbudgeted_spent):
                    b_style = (
                        "border-bottom: 1px solid var(--lm-border);" if idx_u < len(unbudgeted_spent) - 1 else ""
                    )
                    with ui.row().classes(
                        "w-full items-center justify-between px-5 py-3 gap-3 flex-wrap"
                    ).style(b_style):
                        ui.html(
                            f'<span class="lm-pill" style="{category_badge_style(cname, dark=dark)}">'
                            f"{esc(cname)}</span>",
                            sanitize=False,
                        )
                        with ui.row().classes("items-center gap-3"):
                            ui.label(format_currency(spent_val)).classes("lm-mono text-sm font-semibold")
                            ui.button(
                                "Fijar tope",
                                icon="add",
                                on_click=lambda cid=cid, cn=cname, sv=spent_val: open_single_budget_dialog(
                                    cid, cn, round(sv / months_scale, -1) or round(sv, 2)
                                ),
                            ).props("outline dense no-caps color=primary").classes(
                                "rounded-lg px-3 text-xs font-semibold"
                            )
