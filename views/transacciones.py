from datetime import date
from typing import Callable

import pandas as pd
from nicegui import ui

from config import BRAND_TEAL
from data import (
    actualizar_categoria_transaccion,
    cargar_catalogos,
    contar_por_revisar,
    eliminar_transacciones,
    lookup_id,
    marcar_transacciones_revisadas,
)
from ui_components import (
    category_badge_style,
    empty_state,
    format_currency,
    open_transaction_dialog,
)

_SEARCH_COLS = ["descripcion", "categoria", "metodo_pago", "quien", "clasificacion"]


def render_transacciones(
    df: pd.DataFrame,
    on_data_changed: Callable[[], None],
    dark: bool = False,
):
    """Render the Lunch Money-inspired Transactions view with review queue, inline recategorization, totals bar & CSV export."""
    categorias_activas, _ = cargar_catalogos(solo_activos=True)
    cat_nombres_activas = categorias_activas["nombre"].tolist()

    monto_min_all = float(df["monto"].min()) if not df.empty else 0.0
    monto_max_all = float(df["monto"].max()) if not df.empty else 0.0
    has_range = (not df.empty) and (monto_min_all < monto_max_all)
    total_por_revisar = contar_por_revisar(df)

    local = {
        "search": "",
        "quien": [],
        "clasificacion": [],
        "categoria": [],
        "metodo": [],
        "solo_por_revisar": False,
        "monto_range": {"min": monto_min_all, "max": monto_max_all} if has_range else None,
        "selected_rows": [],
    }

    # ── Dialogs ──────────────────────────────────────────────────────────────
    tx_dialog = ui.dialog()
    del_dialog = ui.dialog()
    cat_dialog = ui.dialog()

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

    def open_quick_cat_dialog(row_data: dict):
        """1-click category reassignment popover for fast Lunch Money-style triage."""
        cat_dialog.clear()
        tx_id = int(row_data["id"])
        current_cat = row_data.get("categoria")

        with cat_dialog, ui.card().classes("lm-dialog-card w-full max-w-sm p-5 gap-3"):
            with ui.row().classes("w-full items-center justify-between"):
                with ui.column().classes("gap-0"):
                    ui.label("Cambiar categoría").classes("text-sm font-bold")
                    ui.label(row_data.get("descripcion") or f"Transacción #{tx_id}").classes(
                        "text-xs max-w-[240px] truncate"
                    ).style("color: var(--lm-muted);")
                ui.button(icon="close", on_click=cat_dialog.close).props("flat round dense size=sm")

            with ui.row().classes("w-full gap-1.5 flex-wrap"):
                for cat_name in cat_nombres_activas:
                    is_curr = cat_name == current_cat
                    pill_style = category_badge_style(cat_name, dark=dark)
                    border = "box-shadow: 0 0 0 2px var(--lm-teal);" if is_curr else ""

                    def pick_cat(cn=cat_name):
                        cat_id = lookup_id(categorias_activas, cn)
                        actualizar_categoria_transaccion(tx_id, cat_id, marcar_revisado=True)
                        cat_dialog.close()
                        ui.notify(f"Categoría actualizada a '{cn}' y marcada como revisada.", type="positive")
                        on_data_changed()

                    ui.button(cat_name, on_click=pick_cat).props("flat dense no-caps").classes(
                        "rounded-full px-3 py-1 text-xs font-semibold"
                    ).style(f"{pill_style} {border}")

        cat_dialog.open()

    # ── Filtering helper ─────────────────────────────────────────────────────
    def get_filtered_df() -> pd.DataFrame:
        sub = df
        if sub.empty:
            return sub

        if local["solo_por_revisar"]:
            unrev = sub["revisado"].fillna(0).astype(int) == 0 if "revisado" in sub.columns else False
            uncat = sub["categoria"].isna() | (sub["categoria"].astype(str).str.strip() == "")
            sub = sub[unrev | uncat]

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

        return sub.sort_values(["fecha", "id"], ascending=[False, False])

    def build_rows(sub: pd.DataFrame) -> list[dict]:
        rows = []
        for _, r in sub.iterrows():
            monto_val = float(r["monto"])
            has_cat = pd.notna(r["categoria"]) and str(r["categoria"]).strip() != ""
            cat_str = str(r["categoria"]) if has_cat else "Sin categoría"
            fecha_str = r["fecha"].strftime("%Y-%m-%d") if pd.notna(r["fecha"]) else ""
            rev_val = int(r["revisado"]) if "revisado" in r and pd.notna(r["revisado"]) else 0
            needs_review = (rev_val == 0) or (not has_cat)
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
                    "revisado": rev_val,
                    "needs_review": needs_review,
                }
            )
        return rows

    def export_csv():
        sub = get_filtered_df()
        if sub.empty:
            ui.notify("No hay transacciones para exportar.", type="warning")
            return
        export_df = sub[
            ["id", "fecha", "descripcion", "categoria", "monto", "clasificacion", "metodo_pago", "quien"]
        ].copy()
        export_df["fecha"] = export_df["fecha"].dt.strftime("%Y-%m-%d")
        csv_bytes = export_df.to_csv(index=False).encode("utf-8-sig")
        filename = f"finanzas_transacciones_{date.today().isoformat()}.csv"
        ui.download(csv_bytes, filename)
        ui.notify(f"Exportadas {len(export_df):,} transacciones a CSV.", type="positive")

    # ── Top Toolbar Card (Search + Review Filter + Export + Actions) ─────────
    bulk_delete_btn = None
    bulk_review_btn = None
    review_toggle_btn = None
    count_badge = None
    tot_ing_lbl = None
    tot_gas_lbl = None
    tot_net_lbl = None

    def update_bulk_buttons():
        n = len(local["selected_rows"])
        if bulk_delete_btn is not None:
            bulk_delete_btn.set_visibility(n > 0)
            bulk_delete_btn.text = f"Eliminar ({n})"
        if bulk_review_btn is not None:
            bulk_review_btn.set_visibility(n > 0)
            bulk_review_btn.text = f"Revisar ({n})"

    def update_summary_totals(sub: pd.DataFrame):
        ing = float(sub[sub["monto"] > 0]["monto"].sum()) if not sub.empty else 0.0
        gas = float(abs(sub[sub["monto"] < 0]["monto"].sum())) if not sub.empty else 0.0
        neto = float(sub["monto"].sum()) if not sub.empty else 0.0
        if tot_ing_lbl is not None:
            tot_ing_lbl.text = format_currency(ing, signed=True) if ing > 0 else "$0.00"
        if tot_gas_lbl is not None:
            tot_gas_lbl.text = f"-{format_currency(gas)}" if gas > 0 else "$0.00"
        if tot_net_lbl is not None:
            tot_net_lbl.text = format_currency(neto, signed=True)
            tot_net_lbl.style(
                "color: var(--lm-income);" if neto >= 0 else "color: var(--lm-expense);"
            )

    with ui.element("div").classes("lm-card p-4 w-full flex flex-col gap-3"):
        with ui.row().classes("w-full items-center justify-between gap-2.5 flex-wrap"):
            search_input = (
                ui.input(placeholder="Buscar descripción, categoría, método de pago, persona…")
                .props("outlined dense clearable debounce=180")
                .classes("flex-1 min-w-[220px]")
            )
            with search_input.add_slot("prepend"):
                ui.icon("search", size="18px").style("color: var(--lm-muted);")

            with ui.row().classes("items-center gap-2 flex-wrap"):
                def toggle_review_filter():
                    local["solo_por_revisar"] = not local["solo_por_revisar"]
                    if local["solo_por_revisar"]:
                        review_toggle_btn.props("unelevated no-caps color=warning")
                    else:
                        review_toggle_btn.props("outline no-caps color=warning")
                    refresh_table()

                review_toggle_btn = ui.button(
                    f"Por revisar ({total_por_revisar})",
                    icon="pending_actions",
                    on_click=toggle_review_filter,
                ).props("outline no-caps color=warning").classes(
                    "rounded-xl px-3.5 text-xs font-semibold"
                )
                review_toggle_btn.set_visibility(total_por_revisar > 0)

                def bulk_mark_reviewed():
                    ids = [int(r["id"]) for r in local["selected_rows"]]
                    if not ids:
                        return
                    marcar_transacciones_revisadas(ids, revisado=1)
                    ui.notify(f"{len(ids)} transacción(es) marcada(s) como revisada(s).", type="positive")
                    on_data_changed()

                bulk_review_btn = (
                    ui.button("Revisar (0)", icon="done_all", on_click=bulk_mark_reviewed)
                    .props("outline no-caps color=positive")
                    .classes("rounded-xl px-3.5 text-xs font-semibold")
                )
                bulk_review_btn.set_visibility(False)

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

                ui.button("CSV", icon="download", on_click=export_csv).props(
                    "outline no-caps color=primary"
                ).classes("rounded-xl px-3 text-xs font-semibold").tooltip("Exportar filas filtradas a CSV")

                ui.button(
                    "Nueva transacción",
                    icon="add",
                    on_click=lambda: open_transaction_dialog(tx_dialog, on_data_changed, None),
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
                local["solo_por_revisar"] = False
                review_toggle_btn.props("outline no-caps color=warning")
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

    # ── Empty Period Guard ───────────────────────────────────────────────────
    if df.empty:
        with ui.column().classes("w-full mt-4"):
            empty_state(
                "receipt_long",
                "Sin movimientos en este periodo",
                "Cambia los filtros superiores o agrega una nueva transacción con el botón superior.",
            )
        return

    # ── Live Filtered Summary Totals Strip ───────────────────────────────────
    initial_sub = get_filtered_df()
    initial_rows = build_rows(initial_sub)

    with ui.element("div").classes(
        "lm-card w-full mt-4 px-5 py-3 flex flex-wrap items-center justify-between gap-4"
    ):
        with ui.row().classes("items-center gap-2"):
            ui.label("Movimientos").classes("text-sm font-bold")
            count_badge = ui.label(f"{len(initial_rows):,} transacciones").classes("lm-pill lm-pill-teal")

        with ui.row().classes("items-center gap-5 flex-wrap"):
            with ui.row().classes("items-center gap-1.5"):
                ui.label("Ingresos:").classes("text-xs font-medium").style("color: var(--lm-muted);")
                tot_ing_lbl = ui.label("").classes("lm-mono text-sm font-bold").style(
                    "color: var(--lm-income);"
                )
            with ui.row().classes("items-center gap-1.5"):
                ui.label("Gastos:").classes("text-xs font-medium").style("color: var(--lm-muted);")
                tot_gas_lbl = ui.label("").classes("lm-mono text-sm font-bold").style(
                    "color: var(--lm-expense);"
                )
            with ui.row().classes("items-center gap-1.5"):
                ui.label("Neto:").classes("text-xs font-medium").style("color: var(--lm-muted);")
                tot_net_lbl = ui.label("").classes("lm-mono text-sm font-bold")

    update_summary_totals(initial_sub)

    # ── Transactions Table Card ──────────────────────────────────────────────
    columns = [
        {"name": "estado", "label": "", "field": "needs_review", "align": "center", "sortable": True},
        {"name": "fecha", "label": "Fecha", "field": "fecha", "align": "left", "sortable": True},
        {"name": "descripcion", "label": "Descripción", "field": "descripcion", "align": "left", "sortable": True},
        {"name": "categoria", "label": "Categoría", "field": "categoria", "align": "left", "sortable": True},
        {"name": "metodo_pago", "label": "Método", "field": "metodo_pago", "align": "left", "sortable": True},
        {"name": "clasificacion", "label": "Tipo", "field": "clasificacion", "align": "left", "sortable": True},
        {"name": "quien", "label": "Quién", "field": "quien", "align": "left", "sortable": True},
        {"name": "monto", "label": "Monto", "field": "monto", "align": "right", "sortable": True},
        {"name": "acciones", "label": "", "field": "id", "align": "right", "sortable": False},
    ]

    with ui.element("div").classes("lm-card w-full mt-3 overflow-hidden"):
        table = ui.table(
            columns=columns,
            rows=initial_rows,
            row_key="id",
            selection="multiple",
            pagination={"rowsPerPage": 25, "sortBy": "fecha", "descending": True},
        ).classes("lm-table w-full")

        table.add_slot(
            "body-cell-estado",
            """
            <q-td :props="props" class="text-center" style="width: 36px; padding-right: 4px !important;">
                <q-btn v-if="props.row.needs_review" flat round dense size="xs"
                       icon="radio_button_unchecked" color="warning" aria-label="Marcar revisada"
                       @click.stop="() => $parent.$emit('review-row', props.row)">
                    <q-tooltip>Por revisar — clic para aprobar</q-tooltip>
                </q-btn>
                <q-icon v-else name="check_circle" size="16px" style="color: var(--lm-income); opacity: 0.65;">
                    <q-tooltip>Revisada</q-tooltip>
                </q-icon>
            </q-td>
            """,
        )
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
                <div class="font-medium max-w-[210px] truncate" :title="props.value">
                    {{ props.value || '—' }}
                </div>
            </q-td>
            """,
        )
        table.add_slot(
            "body-cell-categoria",
            """
            <q-td :props="props">
                <span class="lm-pill cursor-pointer" :style="props.row.cat_style"
                      @click.stop="() => $parent.$emit('cat-row', props.row)">
                    {{ props.value }}
                    <q-tooltip>Clic para cambiar categoría</q-tooltip>
                </span>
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
            update_bulk_buttons()

        table.on("selection", on_select)
        table.on("update:selected", on_select)

        def on_edit_row(e):
            if isinstance(e.args, dict):
                open_transaction_dialog(tx_dialog, on_data_changed, e.args)

        def on_delete_row(e):
            row = e.args
            if isinstance(row, dict):
                open_delete_dialog(
                    [int(row["id"])],
                    f"¿Eliminar \"{row.get('descripcion') or 'Sin descripción'}\" ({row.get('monto_fmt')}) del {row.get('fecha')}?",
                )

        def on_review_row(e):
            row = e.args
            if isinstance(row, dict):
                marcar_transacciones_revisadas([int(row["id"])], revisado=1)
                ui.notify("Transacción marcada como revisada.", type="positive")
                on_data_changed()

        def on_cat_row(e):
            if isinstance(e.args, dict):
                open_quick_cat_dialog(e.args)

        table.on("edit-row", on_edit_row)
        table.on("delete-row", on_delete_row)
        table.on("review-row", on_review_row)
        table.on("cat-row", on_cat_row)

    # ── Wire reactive local filter handlers ──────────────────────────────────
    def refresh_table():
        sub = get_filtered_df()
        rows = build_rows(sub)
        table.rows = rows
        table.selected = []
        table.update()
        local["selected_rows"] = []
        update_bulk_buttons()
        update_summary_totals(sub)
        if count_badge is not None:
            count_badge.text = f"{len(rows):,} transacciones"

    search_input.on_value_change(lambda e: (local.update({"search": e.value or ""}), refresh_table()))
    sel_quien.on_value_change(lambda e: (local.update({"quien": list(e.value or [])}), refresh_table()))
    sel_clas.on_value_change(lambda e: (local.update({"clasificacion": list(e.value or [])}), refresh_table()))
    sel_cat.on_value_change(lambda e: (local.update({"categoria": list(e.value or [])}), refresh_table()))
    sel_met.on_value_change(lambda e: (local.update({"metodo": list(e.value or [])}), refresh_table()))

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
