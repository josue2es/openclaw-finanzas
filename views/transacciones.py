from datetime import date
from typing import Callable

import pandas as pd
from nicegui import ui

from config import BRAND_TEAL, CLASIFICACIONES, CLASIFICACION_INGRESO
from data import (
    actualizar_transaccion,
    agregar_transaccion,
    cargar_catalogos,
    eliminar_transacciones,
)
from ui_components import category_badge_style, empty_state, format_currency

_CLASIFICACION_POSITIVA = set(CLASIFICACION_INGRESO)  # income types produce a positive monto
_SEARCH_COLS = ["descripcion", "categoria", "metodo_pago", "quien", "clasificacion"]


def _lookup_id(df: pd.DataFrame, nombre: str) -> int:
    return int(df.loc[df["nombre"] == nombre, "id"].iloc[0])


def render_transacciones(
    df_full: pd.DataFrame,
    df: pd.DataFrame,
    on_data_changed: Callable[[], None],
    dark: bool = False,
):
    """Render the Lunch Money-inspired Transactions view with modals, filters, and inline actions."""
    categorias, tipos_abono = cargar_catalogos()
    cat_nombres = categorias["nombre"].tolist()
    abono_nombres = tipos_abono["nombre"].tolist()

    # Local filter state for this view render
    monto_min_all = float(df["monto"].min()) if not df.empty else 0.0
    monto_max_all = float(df["monto"].max()) if not df.empty else 0.0
    has_range = (not df.empty) and (monto_min_all < monto_max_all)

    local = {
        "search": "",
        "quien": [],
        "clasificacion": [],
        "categoria": [],
        "metodo": [],
        "monto_range": {"min": monto_min_all, "max": monto_max_all} if has_range else None,
        "selected_rows": [],
    }

    # ── Add / Edit Transaction Modal ─────────────────────────────────────────
    tx_dialog = ui.dialog()

    def open_tx_dialog(row_data: dict | None = None):
        is_edit = row_data is not None
        tx_dialog.clear()

        default_fecha = (
            str(row_data["fecha"])[:10] if is_edit and row_data.get("fecha") else str(date.today())
        )
        default_desc = str(row_data.get("descripcion") or "") if is_edit else ""
        default_monto = abs(float(row_data["monto"])) if is_edit else 0.0
        default_clas = (
            row_data["clasificacion"]
            if is_edit and row_data.get("clasificacion") in CLASIFICACIONES
            else CLASIFICACIONES[0]
        )
        # Allow editing a transaction whose classification is a recurring type (e.g. Gasto Recurrente)
        clas_options = list(CLASIFICACIONES)
        if is_edit and row_data.get("clasificacion") and row_data["clasificacion"] not in clas_options:
            clas_options.append(row_data["clasificacion"])
            default_clas = row_data["clasificacion"]

        default_cat = (
            row_data["categoria"]
            if is_edit and row_data.get("categoria") in cat_nombres
            else (cat_nombres[0] if cat_nombres else None)
        )
        default_abono = (
            row_data["metodo_pago"]
            if is_edit and row_data.get("metodo_pago") in abono_nombres
            else (abono_nombres[0] if abono_nombres else None)
        )
        default_quien = str(row_data.get("quien") or "") if is_edit else ""

        with tx_dialog, ui.card().classes("lm-dialog-card w-full max-w-lg p-6 gap-0"):
            with ui.row().classes("w-full items-center justify-between mb-5"):
                with ui.row().classes("items-center gap-2.5"):
                    with ui.element("div").classes(
                        "w-9 h-9 rounded-xl flex items-center justify-center"
                    ).style("background: var(--lm-teal-soft); color: var(--lm-teal);"):
                        ui.icon("edit" if is_edit else "add", size="20px")
                    with ui.column().classes("gap-0"):
                        ui.label(
                            f"Editar transacción #{row_data['id']}" if is_edit else "Nueva transacción"
                        ).classes("text-base font-bold")
                        ui.label(
                            "Actualiza los detalles de este movimiento"
                            if is_edit
                            else "Ingresa el monto en positivo; el signo se asigna según el tipo"
                        ).classes("text-xs").style("color: var(--lm-muted);")
                ui.button(icon="close", on_click=tx_dialog.close).props("flat round dense")

            with ui.element("div").classes("grid grid-cols-1 sm:grid-cols-2 gap-3.5 w-full"):
                f_fecha = ui.date_input("Fecha", value=default_fecha).props("outlined dense").classes("w-full")
                f_monto = ui.number(
                    "Monto ($)", value=default_monto, min=0.0, step=0.01, format="%.2f"
                ).props("outlined dense prefix=$").classes("w-full")

            f_desc = ui.input(
                "Descripción", value=default_desc, placeholder="Ej. Supermercado, Café, Nómina..."
            ).props("outlined dense").classes("w-full mt-3.5")

            with ui.element("div").classes("grid grid-cols-1 sm:grid-cols-2 gap-3.5 w-full mt-3.5"):
                f_clas = ui.select(clas_options, label="Clasificación", value=default_clas).props(
                    "outlined dense"
                ).classes("w-full")
                f_cat = ui.select(cat_nombres, label="Categoría", value=default_cat).props(
                    "outlined dense"
                ).classes("w-full")
                f_abono = ui.select(abono_nombres, label="Método de pago", value=default_abono).props(
                    "outlined dense"
                ).classes("w-full")
                f_quien = ui.input("Quién", value=default_quien, placeholder="Ej. Josue").props(
                    "outlined dense"
                ).classes("w-full")

            def save_tx():
                fecha_val = (f_fecha.value or "").strip()
                if not fecha_val:
                    ui.notify("La fecha es requerida.", type="warning")
                    return
                if f_monto.value is None or float(f_monto.value) < 0:
                    ui.notify("Ingresa un monto válido.", type="warning")
                    return
                if not f_cat.value or not f_abono.value:
                    ui.notify("Selecciona categoría y método de pago.", type="warning")
                    return

                # The user always enters a positive amount; we apply the sign here based on
                # classification so the DB contract (negative = expense, positive = income) is
                # enforced in one place rather than scattered across callers.
                monto_raw = abs(float(f_monto.value))
                clas_val = str(f_clas.value)
                monto_signed = monto_raw if clas_val in _CLASIFICACION_POSITIVA else -monto_raw
                cat_id = _lookup_id(categorias, str(f_cat.value))
                abono_id = _lookup_id(tipos_abono, str(f_abono.value))

                if is_edit:
                    actualizar_transaccion(
                        int(row_data["id"]),
                        fecha_val,
                        (f_desc.value or "").strip(),
                        monto_signed,
                        clas_val,
                        cat_id,
                        abono_id,
                        (f_quien.value or "").strip(),
                    )
                    ui.notify("Transacción actualizada.", type="positive")
                else:
                    agregar_transaccion(
                        fecha_val,
                        (f_desc.value or "").strip(),
                        monto_signed,
                        clas_val,
                        cat_id,
                        abono_id,
                        (f_quien.value or "").strip(),
                    )
                    ui.notify("Transacción agregada.", type="positive")

                tx_dialog.close()
                on_data_changed()

            with ui.row().classes("w-full justify-end gap-2 mt-6"):
                ui.button("Cancelar", on_click=tx_dialog.close).props("flat no-caps").style(
                    "color: var(--lm-muted);"
                )
                ui.button(
                    "Guardar cambios" if is_edit else "Guardar transacción",
                    icon="check",
                    on_click=save_tx,
                ).props("unelevated no-caps").classes("rounded-xl px-5 font-semibold").style(
                    f"background-color: {BRAND_TEAL}; color: white;"
                )

        tx_dialog.open()

    # ── Delete Confirmation Modal ────────────────────────────────────────────
    del_dialog = ui.dialog()

    def open_delete_dialog(ids: list[int], summary: str):
        del_dialog.clear()
        with del_dialog, ui.card().classes("lm-dialog-card w-full max-w-md p-6 gap-0"):
            with ui.row().classes("items-center gap-3 mb-3"):
                with ui.element("div").classes(
                    "w-10 h-10 rounded-xl flex items-center justify-center shrink-0"
                ).style("background: var(--lm-expense-soft); color: var(--lm-expense);"):
                    ui.icon("delete_outline", size="22px")
                with ui.column().classes("gap-0.5"):
                    ui.label("Confirmar eliminación").classes("text-base font-bold")
                    ui.label("Esta acción no se puede deshacer.").classes("text-xs").style(
                        "color: var(--lm-muted);"
                    )

            ui.label(summary).classes("text-sm my-3")

            def confirm_delete():
                eliminar_transacciones(ids)
                del_dialog.close()
                ui.notify(f"{len(ids)} transacción(es) eliminada(s).", type="positive")
                on_data_changed()

            with ui.row().classes("w-full justify-end gap-2 mt-4"):
                ui.button("Cancelar", on_click=del_dialog.close).props("flat no-caps")
                ui.button("Eliminar", icon="delete", on_click=confirm_delete).props(
                    "unelevated no-caps color=negative"
                ).classes("rounded-xl px-4 font-semibold")

        del_dialog.open()

    # ── Filtering helper ─────────────────────────────────────────────────────
    def get_filtered_rows() -> list[dict]:
        sub = df
        if sub.empty:
            return []

        q = (local["search"] or "").strip()
        if q:
            mask = pd.concat(
                [sub[c].astype(str).str.contains(q, case=False, na=False) for c in _SEARCH_COLS],
                axis=1,
            ).any(axis=1)
            sub = sub[mask]

        if local["quien"]:
            sub = sub[sub["quien"].isin(local["quien"])]
        if local["clasificacion"]:
            sub = sub[sub["clasificacion"].isin(local["clasificacion"])]
        if local["categoria"]:
            sub = sub[sub["categoria"].isin(local["categoria"])]
        if local["metodo"]:
            sub = sub[sub["metodo_pago"].isin(local["metodo"])]
        if local["monto_range"] is not None:
            rmin = float(local["monto_range"]["min"])
            rmax = float(local["monto_range"]["max"])
            sub = sub[(sub["monto"] >= rmin) & (sub["monto"] <= rmax)]

        sub = sub.sort_values(["fecha", "id"], ascending=[False, False])
        rows = []
        for _, r in sub.iterrows():
            monto_val = float(r["monto"])
            cat_str = str(r["categoria"]) if pd.notna(r["categoria"]) else "Sin categoría"
            fecha_str = r["fecha"].strftime("%Y-%m-%d") if pd.notna(r["fecha"]) else ""
            rows.append(
                {
                    "id": int(r["id"]),
                    "fecha": fecha_str,
                    "descripcion": str(r["descripcion"]) if pd.notna(r["descripcion"]) else "",
                    "categoria": cat_str,
                    "cat_style": category_badge_style(cat_str, dark=dark),
                    "monto": monto_val,
                    "monto_fmt": format_currency(monto_val, signed=True),
                    "is_positive": monto_val >= 0,
                    "clasificacion": str(r["clasificacion"]) if pd.notna(r["clasificacion"]) else "",
                    "metodo_pago": str(r["metodo_pago"]) if pd.notna(r["metodo_pago"]) else "—",
                    "quien": str(r["quien"]) if pd.notna(r["quien"]) and str(r["quien"]).strip() else "—",
                }
            )
        return rows

    # ── Top Toolbar Card (Search + Actions + Advanced Filters) ───────────────
    bulk_delete_btn = None
    count_badge = None

    def update_bulk_button():
        n = len(local["selected_rows"])
        if bulk_delete_btn is not None:
            bulk_delete_btn.set_visibility(n > 0)
            bulk_delete_btn.text = f"Eliminar ({n})"

    with ui.element("div").classes("lm-card p-4 w-full flex flex-col gap-3"):
        with ui.row().classes("w-full items-center justify-between gap-3 flex-wrap"):
            search_input = (
                ui.input(placeholder="Buscar descripción, categoría, método de pago, persona…")
                .props("outlined dense clearable debounce=180")
                .classes("flex-1 min-w-[240px]")
            )
            with search_input.add_slot("prepend"):
                ui.icon("search", size="18px").style("color: var(--lm-muted);")

            with ui.row().classes("items-center gap-2 flex-wrap"):
                bulk_delete_btn = (
                    ui.button(
                        "Eliminar (0)",
                        icon="delete_outline",
                        on_click=lambda: open_delete_dialog(
                            [int(r["id"]) for r in local["selected_rows"]],
                            f"Se eliminarán {len(local['selected_rows'])} transacción(es) seleccionadas.",
                        ),
                    )
                    .props("outline no-caps color=negative")
                    .classes("rounded-xl px-3.5 text-xs font-semibold")
                )
                bulk_delete_btn.set_visibility(False)

                ui.button(
                    "Nueva transacción",
                    icon="add",
                    on_click=lambda: open_tx_dialog(None),
                ).props("unelevated no-caps").classes("rounded-xl px-4 text-xs font-semibold").style(
                    f"background-color: {BRAND_TEAL}; color: white;"
                )

        # Collapsible Advanced Filters
        with ui.expansion("Filtros avanzados", icon="tune").classes("w-full").props(
            "dense header-class='text-xs font-semibold px-1' expand-separator"
        ):
            with ui.element("div").classes("grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 pt-3 pb-1"):
                quien_opts = sorted(df["quien"].dropna().unique().tolist()) if not df.empty else []
                clas_opts = sorted(df["clasificacion"].dropna().unique().tolist()) if not df.empty else []
                cat_opts = sorted(df["categoria"].dropna().unique().tolist()) if not df.empty else []
                met_opts = sorted(df["metodo_pago"].dropna().unique().tolist()) if not df.empty else []

                sel_quien = ui.select(
                    quien_opts, label="Quién", multiple=True, value=[]
                ).props("outlined dense use-chips clearable").classes("w-full")
                sel_clas = ui.select(
                    clas_opts, label="Clasificación", multiple=True, value=[]
                ).props("outlined dense use-chips clearable").classes("w-full")
                sel_cat = ui.select(
                    cat_opts, label="Categoría", multiple=True, value=[]
                ).props("outlined dense use-chips clearable").classes("w-full")
                sel_met = ui.select(
                    met_opts, label="Método de pago", multiple=True, value=[]
                ).props("outlined dense use-chips clearable").classes("w-full")

            range_slider = None
            range_caption = None
            if has_range:
                with ui.column().classes("w-full pt-3 gap-1"):
                    with ui.row().classes("w-full items-center justify-between"):
                        ui.label("Rango de monto").classes("text-xs font-semibold").style(
                            "color: var(--lm-muted);"
                        )
                        range_caption = ui.label(
                            f"{format_currency(monto_min_all)} — {format_currency(monto_max_all)}"
                        ).classes("lm-mono text-xs font-semibold")
                    range_slider = ui.range(
                        min=round(monto_min_all, 2),
                        max=round(monto_max_all, 2),
                        step=1.0,
                        value={"min": round(monto_min_all, 2), "max": round(monto_max_all, 2)},
                    ).props("color=primary").classes("w-full px-2")

            def clear_local_filters():
                local["search"] = ""
                local["quien"] = []
                local["clasificacion"] = []
                local["categoria"] = []
                local["metodo"] = []
                search_input.value = ""
                sel_quien.value = []
                sel_clas.value = []
                sel_cat.value = []
                sel_met.value = []
                if has_range and range_slider is not None:
                    val = {"min": round(monto_min_all, 2), "max": round(monto_max_all, 2)}
                    local["monto_range"] = val
                    range_slider.value = val
                    if range_caption is not None:
                        range_caption.text = f"{format_currency(monto_min_all)} — {format_currency(monto_max_all)}"
                refresh_table()

            with ui.row().classes("w-full justify-end pt-2"):
                ui.button("Limpiar filtros", icon="filter_alt_off", on_click=clear_local_filters).props(
                    "flat dense no-caps"
                ).classes("text-xs").style("color: var(--lm-muted);")

    # ── Transactions Table Card ──────────────────────────────────────────────
    columns = [
        {"name": "fecha", "label": "Fecha", "field": "fecha", "align": "left", "sortable": True},
        {"name": "descripcion", "label": "Descripción", "field": "descripcion", "align": "left", "sortable": True},
        {"name": "categoria", "label": "Categoría", "field": "categoria", "align": "left", "sortable": True},
        {"name": "metodo_pago", "label": "Método", "field": "metodo_pago", "align": "left", "sortable": True},
        {"name": "clasificacion", "label": "Tipo", "field": "clasificacion", "align": "left", "sortable": True},
        {"name": "quien", "label": "Quién", "field": "quien", "align": "left", "sortable": True},
        {"name": "monto", "label": "Monto", "field": "monto", "align": "right", "sortable": True},
        {"name": "acciones", "label": "", "field": "id", "align": "right", "sortable": False},
    ]

    initial_rows = get_filtered_rows()

    with ui.element("div").classes("lm-card w-full mt-4 overflow-hidden"):
        with ui.row().classes("w-full items-center justify-between px-5 py-3.5").style(
            "border-bottom: 1px solid var(--lm-border);"
        ):
            with ui.row().classes("items-center gap-2"):
                ui.label("Movimientos").classes("text-sm font-bold")
                count_badge = ui.label(f"{len(initial_rows):,} transacciones").classes(
                    "lm-pill lm-pill-teal"
                )
            ui.label("Haz clic en editar o selecciona filas para eliminar en lote").classes(
                "text-xs hidden sm:block"
            ).style("color: var(--lm-muted);")

        table_container = ui.column().classes("w-full gap-0")

        with table_container:
            table = ui.table(
                columns=columns,
                rows=initial_rows,
                row_key="id",
                selection="multiple",
                pagination={"rowsPerPage": 25, "sortBy": "fecha", "descending": True},
            ).classes("lm-table w-full")

            table.add_slot(
                "body-cell-fecha",
                """
                <q-td :props="props">
                    <span class="lm-mono text-xs" style="color: var(--lm-muted);">{{ props.value }}</span>
                </q-td>
                """,
            )
            table.add_slot(
                "body-cell-descripcion",
                """
                <q-td :props="props">
                    <div class="font-medium max-w-[300px] truncate" :title="props.value">
                        {{ props.value || '—' }}
                    </div>
                </q-td>
                """,
            )
            table.add_slot(
                "body-cell-categoria",
                """
                <q-td :props="props">
                    <span class="lm-pill" :style="props.row.cat_style">{{ props.value }}</span>
                </q-td>
                """,
            )
            table.add_slot(
                "body-cell-metodo_pago",
                """
                <q-td :props="props">
                    <span class="text-xs font-medium" style="color: var(--lm-text-secondary);">{{ props.value }}</span>
                </q-td>
                """,
            )
            table.add_slot(
                "body-cell-clasificacion",
                """
                <q-td :props="props">
                    <span class="lm-pill lm-pill-neutral text-[11px]">{{ props.value }}</span>
                </q-td>
                """,
            )
            table.add_slot(
                "body-cell-monto",
                """
                <q-td :props="props" class="text-right">
                    <span class="lm-mono font-bold text-sm"
                          :style="props.row.is_positive ? 'color: var(--lm-income);' : 'color: var(--lm-expense);'">
                        {{ props.row.monto_fmt }}
                    </span>
                </q-td>
                """,
            )
            table.add_slot(
                "body-cell-acciones",
                """
                <q-td :props="props" class="text-right no-wrap">
                    <q-btn flat round dense size="sm" icon="edit" color="primary" aria-label="Editar"
                           @click.stop="() => $parent.$emit('edit-row', props.row)">
                        <q-tooltip>Editar</q-tooltip>
                    </q-btn>
                    <q-btn flat round dense size="sm" icon="delete_outline" color="negative" aria-label="Eliminar fila"
                           @click.stop="() => $parent.$emit('delete-row', props.row)">
                        <q-tooltip>Eliminar</q-tooltip>
                    </q-btn>
                </q-td>
                """,
            )

            def on_select(e):
                local["selected_rows"] = list(table.selected or [])
                update_bulk_button()

            table.on("selection", on_select)
            table.on("update:selected", on_select)

            def on_edit_row(e):
                row = e.args
                if isinstance(row, dict):
                    open_tx_dialog(row)

            def on_delete_row(e):
                row = e.args
                if isinstance(row, dict):
                    open_delete_dialog(
                        [int(row["id"])],
                        f"¿Eliminar \"{row.get('descripcion') or 'Sin descripción'}\" ({row.get('monto_fmt')}) del {row.get('fecha')}?",
                    )

            table.on("edit-row", on_edit_row)
            table.on("delete-row", on_delete_row)

            if df.empty:
                with ui.column().classes("w-full p-6"):
                    empty_state(
                        "receipt_long",
                        "Sin movimientos en este periodo",
                        "Cambia los filtros superiores o agrega una nueva transacción con el botón superior.",
                    )

    # ── Wire reactive local filter handlers ──────────────────────────────────
    def refresh_table():
        rows = get_filtered_rows()
        table.rows = rows
        table.selected = []
        table.update()
        local["selected_rows"] = []
        update_bulk_button()
        if count_badge is not None:
            count_badge.text = f"{len(rows):,} transacciones"

    def on_search_change(e):
        local["search"] = e.value or ""
        refresh_table()

    def on_quien_change(e):
        local["quien"] = list(e.value or [])
        refresh_table()

    def on_clas_change(e):
        local["clasificacion"] = list(e.value or [])
        refresh_table()

    def on_cat_change(e):
        local["categoria"] = list(e.value or [])
        refresh_table()

    def on_met_change(e):
        local["metodo"] = list(e.value or [])
        refresh_table()

    search_input.on_value_change(on_search_change)
    sel_quien.on_value_change(on_quien_change)
    sel_clas.on_value_change(on_clas_change)
    sel_cat.on_value_change(on_cat_change)
    sel_met.on_value_change(on_met_change)

    if has_range and range_slider is not None:
        def on_range_change(e):
            if e.value:
                local["monto_range"] = e.value
                if range_caption is not None:
                    range_caption.text = (
                        f"{format_currency(float(e.value['min']))} — "
                        f"{format_currency(float(e.value['max']))}"
                    )
                refresh_table()

        range_slider.on_value_change(on_range_change)
