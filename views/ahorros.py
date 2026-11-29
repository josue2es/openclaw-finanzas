from datetime import date
from typing import Callable

import pandas as pd
from nicegui import ui

from charts import grafica_ahorros_barra, grafica_ahorros_donut
from config import BRAND_TEAL
from data import actualizar_ahorro, agregar_ahorro, eliminar_ahorro
from ui_components import chart_card, empty_state, esc, format_currency

_TIPOS_CUENTA = ["Ahorro", "Corriente", "Inversión", "Efectivo", "Cripto", "Otro"]


def render_ahorros(
    ahorros: pd.DataFrame,
    on_data_changed: Callable[[], None],
    dark: bool = False,
):
    """Render the Lunch Money-inspired Savings (Ahorros) view with full CRUD."""
    hoy_str = date.today().isoformat()
    account_dialog = ui.dialog()
    balance_dialog = ui.dialog()
    delete_dialog = ui.dialog()

    def open_account_dialog(row_data: dict | None = None):
        is_edit = row_data is not None
        account_dialog.clear()

        default_nombre = str(row_data.get("nombre") or "") if is_edit else ""
        default_banco = str(row_data.get("banco") or "") if is_edit else ""
        default_tipo = str(row_data.get("tipo_cuenta") or "Ahorro") if is_edit else "Ahorro"
        tipo_opts = list(_TIPOS_CUENTA)
        if default_tipo and default_tipo not in tipo_opts:
            tipo_opts.append(default_tipo)
        default_saldo = float(row_data["saldo"]) if is_edit else 0.0
        default_fecha = (
            str(row_data.get("fecha_actualizacion") or hoy_str)[:10] if is_edit else hoy_str
        )

        with account_dialog, ui.card().classes("lm-dialog-card w-full max-w-md p-6 gap-0"):
            with ui.row().classes("w-full items-center justify-between mb-4"):
                with ui.row().classes("items-center gap-2.5"):
                    with ui.element("div").classes(
                        "w-9 h-9 rounded-xl flex items-center justify-center"
                    ).style("background: var(--lm-teal-soft); color: var(--lm-teal);"):
                        ui.icon("edit" if is_edit else "savings", size="20px")
                    ui.label("Editar cuenta" if is_edit else "Nueva cuenta de ahorro").classes(
                        "text-base font-bold"
                    )
                ui.button(icon="close", on_click=account_dialog.close).props("flat round dense")

            f_nombre = ui.input("Nombre de la cuenta", value=default_nombre, placeholder="Ej. Fondo de Emergencia").props(
                "outlined dense"
            ).classes("w-full mb-3")
            with ui.element("div").classes("grid grid-cols-1 sm:grid-cols-2 gap-3 w-full mb-3"):
                f_banco = ui.input("Banco / Institución", value=default_banco, placeholder="Ej. Nu Bank, BBVA").props(
                    "outlined dense"
                ).classes("w-full")
                f_tipo = ui.select(tipo_opts, label="Tipo de cuenta", value=default_tipo).props(
                    "outlined dense"
                ).classes("w-full")
            with ui.element("div").classes("grid grid-cols-1 sm:grid-cols-2 gap-3 w-full"):
                f_saldo = ui.number("Saldo actual ($)", value=default_saldo, step=0.01, format="%.2f").props(
                    "outlined dense prefix=$"
                ).classes("w-full")
                f_fecha = ui.date_input("Actualizado", value=default_fecha).props("outlined dense").classes("w-full")

            def save():
                nombre_val = (f_nombre.value or "").strip()
                if not nombre_val:
                    ui.notify("El nombre de la cuenta es requerido.", type="warning")
                    return
                saldo_val = float(f_saldo.value or 0.0)
                banco_val = (f_banco.value or "").strip()
                tipo_val = str(f_tipo.value or "Ahorro")
                fecha_val = (f_fecha.value or hoy_str).strip()

                if is_edit:
                    actualizar_ahorro(int(row_data["id"]), nombre_val, banco_val, tipo_val, saldo_val, fecha_val)
                    ui.notify("Cuenta actualizada.", type="positive")
                else:
                    agregar_ahorro(nombre_val, banco_val, tipo_val, saldo_val, fecha_val)
                    ui.notify("Cuenta agregada.", type="positive")
                account_dialog.close()
                on_data_changed()

            with ui.row().classes("w-full justify-end gap-2 mt-5"):
                ui.button("Cancelar", on_click=account_dialog.close).props("flat no-caps")
                ui.button("Guardar", icon="check", on_click=save).props("unelevated no-caps").classes(
                    "rounded-xl px-5 font-semibold"
                ).style(f"background-color: {BRAND_TEAL}; color: white;")

        account_dialog.open()

    def open_quick_balance_dialog(row_data: dict):
        """Fast 1-field modal to update a savings account balance & stamp today's date."""
        balance_dialog.clear()
        with balance_dialog, ui.card().classes("lm-dialog-card w-full max-w-sm p-6 gap-0"):
            with ui.row().classes("w-full items-center justify-between mb-3"):
                with ui.column().classes("gap-0"):
                    ui.label("Actualizar saldo").classes("text-base font-bold")
                    ui.label(f"{row_data['nombre']} · {row_data.get('banco') or '—'}").classes("text-xs").style(
                        "color: var(--lm-muted);"
                    )
                ui.button(icon="close", on_click=balance_dialog.close).props("flat round dense")

            f_saldo = ui.number(
                "Nuevo saldo ($)", value=float(row_data["saldo"]), step=0.01, format="%.2f"
            ).props("outlined dense autofocus prefix=$").classes("w-full mt-2")

            def save_bal():
                actualizar_ahorro(
                    int(row_data["id"]),
                    str(row_data["nombre"]),
                    str(row_data.get("banco") or ""),
                    str(row_data.get("tipo_cuenta") or "Ahorro"),
                    float(f_saldo.value or 0.0),
                    hoy_str,
                )
                balance_dialog.close()
                ui.notify(f"Saldo de '{row_data['nombre']}' actualizado.", type="positive")
                on_data_changed()

            f_saldo.on("keydown.enter", lambda _: save_bal())

            with ui.row().classes("w-full justify-end gap-2 mt-5"):
                ui.button("Cancelar", on_click=balance_dialog.close).props("flat no-caps")
                ui.button("Actualizar", icon="check", on_click=save_bal).props("unelevated no-caps").classes(
                    "rounded-xl px-4 font-semibold"
                ).style(f"background-color: {BRAND_TEAL}; color: white;")

        balance_dialog.open()

    def open_delete_dialog(row_data: dict):
        delete_dialog.clear()
        with delete_dialog, ui.card().classes("lm-dialog-card w-full max-w-md p-6 gap-0"):
            with ui.row().classes("items-center gap-3 mb-3"):
                with ui.element("div").classes(
                    "w-10 h-10 rounded-xl flex items-center justify-center shrink-0"
                ).style("background: var(--lm-expense-soft); color: var(--lm-expense);"):
                    ui.icon("delete_outline", size="22px")
                with ui.column().classes("gap-0.5"):
                    ui.label("Eliminar cuenta").classes("text-base font-bold")
                    ui.label("Esta acción no se puede deshacer.").classes("text-xs").style(
                        "color: var(--lm-muted);"
                    )
            ui.label(
                f"¿Eliminar la cuenta \"{row_data['nombre']}\" ({format_currency(float(row_data['saldo']))})?"
            ).classes("text-sm my-3")

            def confirm():
                eliminar_ahorro(int(row_data["id"]))
                delete_dialog.close()
                ui.notify("Cuenta eliminada.", type="positive")
                on_data_changed()

            with ui.row().classes("w-full justify-end gap-2 mt-4"):
                ui.button("Cancelar", on_click=delete_dialog.close).props("flat no-caps")
                ui.button("Eliminar", icon="delete", on_click=confirm).props(
                    "unelevated no-caps color=negative"
                ).classes("rounded-xl px-4 font-semibold")

        delete_dialog.open()

    if ahorros.empty:
        with ui.row().classes("w-full justify-end mb-4"):
            ui.button("Nueva cuenta", icon="add", on_click=lambda: open_account_dialog(None)).props(
                "unelevated no-caps"
            ).classes("rounded-xl px-4 text-xs font-semibold").style(
                f"background-color: {BRAND_TEAL}; color: white;"
            )
        empty_state(
            "savings",
            "Sin cuentas de ahorro registradas",
            "Agrega tu primera cuenta de ahorro o inversión con el botón 'Nueva cuenta'.",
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
        "lm-card p-6 w-full flex flex-col md:flex-row md:items-center md:justify-between gap-4"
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
                ui.label("Actualizado").classes("text-[11px] uppercase font-semibold").style(
                    "color: var(--lm-muted);"
                )
                ui.label(ultima_act).classes("lm-mono text-base font-bold")

            ui.button("Nueva cuenta", icon="add", on_click=lambda: open_account_dialog(None)).props(
                "unelevated no-caps"
            ).classes("rounded-xl px-4 py-2.5 text-xs font-semibold").style(
                f"background-color: {BRAND_TEAL}; color: white;"
            )

    # ── Account Cards Strip ──────────────────────────────────────────────────
    sorted_ahorros = ahorros.sort_values("saldo", ascending=False)
    with ui.element("div").classes("grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4 w-full mt-5"):
        for _, row in sorted_ahorros.iterrows():
            rdict = row.to_dict()
            saldo = float(row["saldo"])
            pct = (saldo / total * 100) if total > 0 else 0.0
            tipo_safe = esc(row.get("tipo_cuenta") or "Cuenta")
            with ui.element("div").classes("lm-card lm-card-interactive p-4 flex flex-col gap-2.5"):
                with ui.row().classes("w-full items-start justify-between gap-2 no-wrap"):
                    with ui.column().classes("gap-0.5 min-w-0"):
                        ui.label(str(row["nombre"])).classes("text-sm font-bold truncate")
                        ui.label(str(row.get("banco") or "—")).classes("text-xs").style(
                            "color: var(--lm-muted);"
                        )
                    ui.html(f'<span class="lm-pill lm-pill-teal">{tipo_safe}</span>', sanitize=False)

                ui.label(format_currency(saldo)).classes("lm-mono text-xl font-bold")

                with ui.row().classes("w-full items-center justify-between text-xs pt-1").style(
                    "border-top: 1px solid var(--lm-border);"
                ):
                    ui.label(f"{pct:.1f}% · {str(row.get('fecha_actualizacion') or '—')[:10]}").classes(
                        "lm-mono text-[11px]"
                    ).style("color: var(--lm-muted);")

                    with ui.row().classes("items-center gap-0.5"):
                        ui.button(
                            icon="sync_alt",
                            on_click=lambda d=rdict: open_quick_balance_dialog(d),
                        ).props('flat round dense size=sm color=primary aria-label="Actualizar saldo"').tooltip(
                            "Actualizar saldo"
                        )
                        ui.button(
                            icon="edit",
                            on_click=lambda d=rdict: open_account_dialog(d),
                        ).props('flat round dense size=sm color=primary aria-label="Editar cuenta"').tooltip(
                            "Editar cuenta"
                        )
                        ui.button(
                            icon="delete_outline",
                            on_click=lambda d=rdict: open_delete_dialog(d),
                        ).props('flat round dense size=sm color=negative aria-label="Eliminar cuenta"').tooltip(
                            "Eliminar cuenta"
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
        {"name": "acciones", "label": "", "field": "id", "align": "right", "sortable": False},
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
                ui.label("Saldos registrados por institución").classes("text-xs").style(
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
        table.add_slot(
            "body-cell-acciones",
            """
            <q-td :props="props" class="text-right no-wrap">
                <q-btn flat round dense size="sm" icon="sync_alt" color="primary"
                       @click.stop="() => $parent.$emit('bal-row', props.row)">
                    <q-tooltip>Actualizar saldo</q-tooltip>
                </q-btn>
                <q-btn flat round dense size="sm" icon="edit" color="primary"
                       @click.stop="() => $parent.$emit('edit-row', props.row)">
                    <q-tooltip>Editar</q-tooltip>
                </q-btn>
                <q-btn flat round dense size="sm" icon="delete_outline" color="negative"
                       @click.stop="() => $parent.$emit('del-row', props.row)">
                    <q-tooltip>Eliminar</q-tooltip>
                </q-btn>
            </q-td>
            """,
        )
        table.on("bal-row", lambda e: open_quick_balance_dialog(e.args) if isinstance(e.args, dict) else None)
        table.on("edit-row", lambda e: open_account_dialog(e.args) if isinstance(e.args, dict) else None)
        table.on("del-row", lambda e: open_delete_dialog(e.args) if isinstance(e.args, dict) else None)
