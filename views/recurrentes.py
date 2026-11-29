from datetime import date
from typing import Callable

import pandas as pd
from nicegui import ui

from config import (
    BRAND_TEAL,
    CLASIFICACIONES_RECURRENTES,
    TIPO_PLAZO_FIJO,
    TIPO_RECURRENTE,
)
from data import (
    actualizar_plan_campos,
    actualizar_plan_completo,
    cancelar_plan,
    cargar_catalogos,
    cargar_cuotas,
    cargar_planes,
    contar_cuotas_mes_o_vencidas,
    crear_plan,
    db_mtime,
    lookup_id,
    marcar_cuota_pagada,
    reactivar_plan,
    toggle_plan_auto_pago,
)
from ui_components import empty_state, esc, format_currency, kpi_card


def _pago_label(r) -> str:
    """Human-readable label for a cuota row: '∞' for recurrentes, 'Pago N/T' for plazo fijo."""
    if str(r.get("tipo", "")) == TIPO_RECURRENTE:
        return "∞"
    return f"Pago {int(r['num_cuota'])}/{int(r['num_cuotas'])}"


def _is_plan_completed(plan) -> bool:
    if str(plan.get("tipo", "")) == TIPO_RECURRENTE:
        return False
    total_c = int(plan.get("num_cuotas") or 0)
    pagadas = int(plan.get("cuotas_pagadas") or 0)
    return total_c > 0 and pagadas >= total_c


def render_recurrentes(on_data_changed: Callable[[], None], dark: bool = False):
    """Render the Lunch Money-inspired Recurring & Installments view with edit, auto-pago switch & history."""
    mtime = db_mtime()
    planes = cargar_planes(mtime)
    cuotas = cargar_cuotas(mtime)
    categorias, tipos_abono = cargar_catalogos(mtime, solo_activos=True)
    categorias_all, tipos_abono_all = cargar_catalogos(mtime, solo_activos=False)

    cat_nombres = categorias["nombre"].tolist()
    abono_nombres = tipos_abono["nombre"].tolist()
    hoy = date.today()
    hoy_str = str(hoy)

    # Split plans into truly active (open) vs history (completed or cancelled)
    active_mask = (planes["activo"] == 1) & (~planes.apply(_is_plan_completed, axis=1)) if not planes.empty else pd.Series(dtype=bool)
    activos = planes[active_mask].copy() if not planes.empty else planes.copy()
    historial = planes[~active_mask].copy() if not planes.empty else planes.copy()

    egresos_activos = activos[activos["clasificacion"] != "Ingreso Recurrente"] if not activos.empty else activos
    compromiso_mensual = float(egresos_activos["monto_cuota"].sum()) if not egresos_activos.empty else 0.0
    pendientes_mes = contar_cuotas_mes_o_vencidas(cuotas, hoy)
    proxima = str(cuotas["fecha_programada"].min())[:10] if not cuotas.empty else "—"

    first_cuota_by_plan: dict[int, dict] = {}
    for _, crow in cuotas.iterrows():
        pid = int(crow["plan_id"])
        if pid not in first_cuota_by_plan:
            first_cuota_by_plan[pid] = crow.to_dict()

    # ── Modals ───────────────────────────────────────────────────────────────
    pay_dialog = ui.dialog()
    new_plan_dialog = ui.dialog()
    edit_plan_dialog = ui.dialog()
    cancel_dialog = ui.dialog()

    def open_pay_dialog(preselect_cuota_id: int | None = None):
        pay_dialog.clear()
        if cuotas.empty:
            ui.notify("No hay pagos pendientes por registrar.", type="info")
            return

        cuota_by_id: dict[int, dict] = {}
        options: dict[int, str] = {}
        for _, r in cuotas.iterrows():
            cid = int(r["id"])
            cuota_by_id[cid] = r.to_dict()
            options[cid] = (
                f"{r['plan_nombre']} · {_pago_label(r)} · "
                f"{str(r['fecha_programada'])[:10]} · {format_currency(float(r['monto_cuota']))}"
            )

        selected_id = preselect_cuota_id if preselect_cuota_id in cuota_by_id else next(iter(cuota_by_id))

        with pay_dialog, ui.card().classes("lm-dialog-card w-full max-w-xl p-6 gap-0"):
            with ui.row().classes("w-full items-center justify-between mb-4"):
                with ui.row().classes("items-center gap-2.5"):
                    with ui.element("div").classes(
                        "w-9 h-9 rounded-xl flex items-center justify-center"
                    ).style("background: var(--lm-income-soft); color: var(--lm-income);"):
                        ui.icon("check_circle", size="20px")
                    with ui.column().classes("gap-0"):
                        ui.label("Registrar pago").classes("text-base font-bold")
                        ui.label("Avanza la cuota y opcionalmente crea la transacción").classes("text-xs").style(
                            "color: var(--lm-muted);"
                        )
                ui.button(icon="close", on_click=pay_dialog.close).props("flat round dense")

            sel_cuota = ui.select(options, label="Pago a registrar", value=selected_id).props(
                "outlined dense"
            ).classes("w-full mb-3")

            ya_agregado_cb = ui.checkbox(
                "Pago ya agregado (registrado manualmente o por script)",
                value=False,
            ).classes("mb-1")
            ui.label(
                "No crea una transacción nueva — solo avanza este pago a la siguiente fecha."
            ).classes("text-xs ml-8 mb-4").style("color: var(--lm-muted);")

            with ui.element("div").classes("grid grid-cols-1 sm:grid-cols-2 gap-3.5 w-full"):
                f_fecha = ui.date_input("Fecha de pago", value=hoy_str).props("outlined dense").classes("w-full")
                f_monto = ui.number("Monto ($)", value=0.0, min=0.01, step=0.01, format="%.2f").props(
                    "outlined dense prefix=$"
                ).classes("w-full")
                f_clas = ui.select(CLASIFICACIONES_RECURRENTES, label="Clasificación").props(
                    "outlined dense"
                ).classes("w-full")
                f_cat = ui.select(cat_nombres, label="Categoría").props("outlined dense").classes("w-full")
                f_abono = ui.select(abono_nombres, label="Método de pago").props(
                    "outlined dense"
                ).classes("w-full")
                f_quien = ui.input("Quién").props("outlined dense").classes("w-full")

            perm_cb = ui.checkbox("Guardar cambios como permanentes", value=False).classes("mt-3")
            perm_hint = ui.label("").classes("text-xs ml-8").style("color: var(--lm-muted);")

            def populate_from_cuota(cid: int):
                r = cuota_by_id[cid]
                f_fecha.value = hoy_str
                f_monto.value = abs(float(r["monto_cuota"]))
                clas_val = (
                    str(r["clasificacion"])
                    if str(r["clasificacion"]) in CLASIFICACIONES_RECURRENTES
                    else CLASIFICACIONES_RECURRENTES[0]
                )
                f_clas.value = clas_val
                cat_val = str(r["categoria"]) if r.get("categoria") in cat_nombres else (cat_nombres[0] if cat_nombres else None)
                abono_val = str(r["metodo_pago"]) if r.get("metodo_pago") in abono_nombres else (abono_nombres[0] if abono_nombres else None)
                f_cat.value = cat_val
                f_abono.value = abono_val
                f_quien.value = str(r["quien"]) if pd.notna(r.get("quien")) else ""
                ya_agregado_cb.value = False
                perm_cb.value = False
                plan_tipo = str(r.get("tipo", TIPO_PLAZO_FIJO))
                perm_hint.text = (
                    "El próximo pago recurrente usará estos valores."
                    if plan_tipo == TIPO_RECURRENTE
                    else "Actualiza el plan: todos los pagos restantes usarán estos valores."
                )
                toggle_fields_enabled()

            def toggle_fields_enabled():
                disabled = bool(ya_agregado_cb.value)
                for ctrl in (f_monto, f_clas, f_cat, f_abono, f_quien, perm_cb):
                    ctrl.set_enabled(not disabled)

            sel_cuota.on_value_change(lambda e: populate_from_cuota(int(e.value)) if e.value else None)
            ya_agregado_cb.on_value_change(lambda _: toggle_fields_enabled())
            populate_from_cuota(selected_id)

            def submit_pay():
                r = cuota_by_id[int(sel_cuota.value)]
                ya_agregado = bool(ya_agregado_cb.value)
                permanent = bool(perm_cb.value)
                fecha_val = (f_fecha.value or "").strip()
                if not fecha_val:
                    ui.notify("Selecciona una fecha de pago.", type="warning")
                    return
                if not ya_agregado and (f_monto.value is None or float(f_monto.value) <= 0):
                    ui.notify("El monto debe ser mayor a 0.", type="warning")
                    return

                plan_tipo = str(r.get("tipo", TIPO_PLAZO_FIJO))
                cat_id = lookup_id(categorias_all, str(f_cat.value))
                abono_id = lookup_id(tipos_abono_all, str(f_abono.value))
                monto_edit = float(f_monto.value)
                clas_edit = str(f_clas.value)
                quien_edit = (f_quien.value or "").strip()

                marcar_cuota_pagada(
                    cuota_id=int(r["id"]),
                    plan_id=int(r["plan_id"]),
                    plan_nombre=r["plan_nombre"],
                    plan_tipo=plan_tipo,
                    num_cuota=int(r["num_cuota"]),
                    num_cuotas=int(r["num_cuotas"]),
                    monto_cuota=monto_edit,
                    fecha_pago=fecha_val,
                    fecha_programada=str(r["fecha_programada"]),
                    categoria_id=cat_id,
                    tipo_abono_id=abono_id,
                    clasificacion=clas_edit,
                    quien=quien_edit,
                    crear_transaccion=not ya_agregado,
                )
                if permanent and not ya_agregado:
                    actualizar_plan_campos(
                        plan_id=int(r["plan_id"]),
                        monto_cuota=monto_edit,
                        tipo_abono_id=abono_id,
                        categoria_id=cat_id,
                        clasificacion=clas_edit,
                        quien=quien_edit,
                    )

                pay_dialog.close()
                if ya_agregado:
                    ui.notify(
                        "Pago marcado como ya agregado — avanzó a la siguiente fecha.",
                        type="positive",
                    )
                else:
                    ui.notify(
                        "Pago registrado — la transacción fue creada automáticamente.",
                        type="positive",
                    )
                on_data_changed()

            with ui.row().classes("w-full justify-end gap-2 mt-6"):
                ui.button("Cancelar", on_click=pay_dialog.close).props("flat no-caps")
                ui.button("Registrar pago", icon="check", on_click=submit_pay).props(
                    "unelevated no-caps"
                ).classes("rounded-xl px-5 font-semibold").style(
                    f"background-color: {BRAND_TEAL}; color: white;"
                )

        pay_dialog.open()

    def open_edit_plan_dialog(plan_data: dict):
        edit_plan_dialog.clear()
        pid = int(plan_data["id"])
        es_rec = str(plan_data.get("tipo", "")) == TIPO_RECURRENTE

        c_opts = list(cat_nombres)
        if plan_data.get("categoria") and plan_data["categoria"] not in c_opts:
            c_opts = [str(plan_data["categoria"])] + c_opts
        a_opts = list(abono_nombres)
        if plan_data.get("metodo_pago") and plan_data["metodo_pago"] not in a_opts:
            a_opts = [str(plan_data["metodo_pago"])] + a_opts

        with edit_plan_dialog, ui.card().classes("lm-dialog-card w-full max-w-lg p-6 gap-0"):
            with ui.row().classes("w-full items-center justify-between mb-4"):
                with ui.row().classes("items-center gap-2.5"):
                    with ui.element("div").classes(
                        "w-9 h-9 rounded-xl flex items-center justify-center"
                    ).style("background: var(--lm-teal-soft); color: var(--lm-teal);"):
                        ui.icon("edit", size="20px")
                    with ui.column().classes("gap-0"):
                        ui.label("Editar plan").classes("text-base font-bold")
                        ui.label("Los cambios aplican a los próximos pagos").classes("text-xs").style(
                            "color: var(--lm-muted);"
                        )
                ui.button(icon="close", on_click=edit_plan_dialog.close).props("flat round dense")

            f_nombre = ui.input("Nombre", value=str(plan_data.get("nombre") or "")).props(
                "outlined dense"
            ).classes("w-full mb-3.5")

            with ui.element("div").classes("grid grid-cols-1 sm:grid-cols-2 gap-3.5 w-full"):
                f_monto = ui.number(
                    "Monto mensual" if es_rec else "Monto por cuota",
                    value=abs(float(plan_data["monto_cuota"])),
                    min=0.01,
                    step=0.01,
                    format="%.2f",
                ).props("outlined dense prefix=$").classes("w-full")
                clas_val = (
                    str(plan_data["clasificacion"])
                    if str(plan_data.get("clasificacion")) in CLASIFICACIONES_RECURRENTES
                    else CLASIFICACIONES_RECURRENTES[0]
                )
                f_clas = ui.select(
                    CLASIFICACIONES_RECURRENTES, label="Clasificación", value=clas_val
                ).props("outlined dense").classes("w-full")
                f_cat = ui.select(
                    c_opts,
                    label="Categoría",
                    value=plan_data.get("categoria") if plan_data.get("categoria") in c_opts else (c_opts[0] if c_opts else None),
                ).props("outlined dense").classes("w-full")
                f_abono = ui.select(
                    a_opts,
                    label="Método de pago",
                    value=plan_data.get("metodo_pago") if plan_data.get("metodo_pago") in a_opts else (a_opts[0] if a_opts else None),
                ).props("outlined dense").classes("w-full")
                f_quien = ui.input(
                    "Quién",
                    value="" if pd.isna(plan_data.get("quien")) else str(plan_data.get("quien") or ""),
                ).props("outlined dense").classes("w-full")

            f_auto = None
            if es_rec:
                f_auto = ui.checkbox(
                    "Auto-pago automático (cron)", value=bool(plan_data.get("auto_pago"))
                ).classes("mt-3")

            def save_edit():
                nombre_val = (f_nombre.value or "").strip()
                if not nombre_val:
                    ui.notify("El nombre es requerido.", type="warning")
                    return
                if f_monto.value is None or float(f_monto.value) <= 0:
                    ui.notify("El monto debe ser mayor a 0.", type="warning")
                    return
                actualizar_plan_completo(
                    plan_id=pid,
                    nombre=nombre_val,
                    monto_cuota=float(f_monto.value),
                    tipo_abono_id=lookup_id(tipos_abono_all, str(f_abono.value)),
                    categoria_id=lookup_id(categorias_all, str(f_cat.value)),
                    clasificacion=str(f_clas.value),
                    quien=(f_quien.value or "").strip(),
                    auto_pago=bool(f_auto.value) if f_auto is not None else False,
                )
                edit_plan_dialog.close()
                ui.notify(f"Plan '{nombre_val}' actualizado.", type="positive")
                on_data_changed()

            with ui.row().classes("w-full justify-end gap-2 mt-6"):
                ui.button("Cancelar", on_click=edit_plan_dialog.close).props("flat no-caps")
                ui.button("Guardar cambios", icon="check", on_click=save_edit).props(
                    "unelevated no-caps"
                ).classes("rounded-xl px-5 font-semibold").style(
                    f"background-color: {BRAND_TEAL}; color: white;"
                )

        edit_plan_dialog.open()

    def open_new_plan_dialog():
        new_plan_dialog.clear()
        with new_plan_dialog, ui.card().classes("lm-dialog-card w-full max-w-xl p-6 gap-0"):
            with ui.row().classes("w-full items-center justify-between mb-4"):
                with ui.row().classes("items-center gap-2.5"):
                    with ui.element("div").classes(
                        "w-9 h-9 rounded-xl flex items-center justify-center"
                    ).style("background: var(--lm-teal-soft); color: var(--lm-teal);"):
                        ui.icon("autorenew", size="20px")
                    with ui.column().classes("gap-0"):
                        ui.label("Nuevo plan de pago").classes("text-base font-bold")
                        ui.label("Configura un plazo fijo o una suscripción recurrente").classes("text-xs").style(
                            "color: var(--lm-muted);"
                        )
                ui.button(icon="close", on_click=new_plan_dialog.close).props("flat round dense")

            tipo_toggle = ui.toggle(
                {TIPO_PLAZO_FIJO: "Plazo fijo", TIPO_RECURRENTE: "Recurrente (sin fin)"},
                value=TIPO_PLAZO_FIJO,
            ).props("unelevated spread toggle-color=primary").classes("lm-toggle w-full mb-4")

            f_nombre = ui.input("Nombre", placeholder="Ej. TV Samsung").props("outlined dense").classes("w-full mb-3.5")

            fijo_row = ui.element("div").classes("grid grid-cols-1 sm:grid-cols-2 gap-3.5 w-full mb-3.5")
            with fijo_row:
                f_monto_total = ui.number(
                    "Monto total de la compra", value=0.0, min=0.0, step=0.01, format="%.2f"
                ).props("outlined dense prefix=$").classes("w-full")
                f_num_cuotas = ui.number(
                    "Número de cuotas", value=12, min=1, max=120, step=1, format="%.0f"
                ).props("outlined dense").classes("w-full")

            rec_banner = ui.row().classes(
                "w-full items-center gap-2 px-3.5 py-2.5 rounded-xl mb-3.5 text-xs"
            ).style("background: var(--lm-teal-soft); color: var(--lm-teal);")
            with rec_banner:
                ui.icon("info", size="16px")
                ui.label("Se renueva automáticamente cada mes al registrar el pago.")
            rec_banner.set_visibility(False)

            with ui.element("div").classes("grid grid-cols-1 sm:grid-cols-2 gap-3.5 w-full"):
                f_monto_cuota = ui.number(
                    "Monto por cuota", value=0.0, min=0.0, step=0.01, format="%.2f"
                ).props("outlined dense prefix=$").classes("w-full")
                f_fecha_inicio = ui.date_input("Fecha de la primera cuota", value=hoy_str).props(
                    "outlined dense"
                ).classes("w-full")
                f_clas = ui.select(
                    CLASIFICACIONES_RECURRENTES,
                    label="Clasificación",
                    value=CLASIFICACIONES_RECURRENTES[0],
                ).props("outlined dense").classes("w-full")
                f_cat = ui.select(
                    cat_nombres, label="Categoría", value=cat_nombres[0] if cat_nombres else None
                ).props("outlined dense").classes("w-full")
                f_abono = ui.select(
                    abono_nombres,
                    label="Método de pago",
                    value=abono_nombres[0] if abono_nombres else None,
                ).props("outlined dense").classes("w-full")
                f_quien = ui.input("Quién", placeholder="Ej. Josue").props("outlined dense").classes("w-full")

            auto_pago_wrap = ui.column().classes("w-full mt-3 gap-0")
            with auto_pago_wrap:
                f_auto_pago = ui.checkbox(
                    "Auto-pago — registrar automáticamente cuando venza (sin notificación)",
                    value=False,
                )
                ui.label(
                    "El cron diario pagará este gasto solo. Úsalo para suscripciones fijas como Netflix o Disney."
                ).classes("text-xs ml-8").style("color: var(--lm-muted);")
            auto_pago_wrap.set_visibility(False)

            def on_tipo_change(e):
                es_rec = e.value == TIPO_RECURRENTE
                fijo_row.set_visibility(not es_rec)
                rec_banner.set_visibility(es_rec)
                auto_pago_wrap.set_visibility(es_rec)
                f_nombre.props(f'placeholder="{"Ej. Netflix, Spotify" if es_rec else "Ej. TV Samsung"}"')
                f_monto_cuota.props(f'label="{"Monto mensual" if es_rec else "Monto por cuota"}"')
                f_fecha_inicio.props(
                    f'label="{"Fecha del primer pago" if es_rec else "Fecha de la primera cuota"}"'
                )

            tipo_toggle.on_value_change(on_tipo_change)

            def submit_plan():
                nombre_val = (f_nombre.value or "").strip()
                es_rec = tipo_toggle.value == TIPO_RECURRENTE
                if not nombre_val:
                    ui.notify("El nombre es requerido.", type="warning")
                    return
                if f_monto_cuota.value is None or float(f_monto_cuota.value) <= 0:
                    ui.notify("El monto mensual debe ser mayor a 0.", type="warning")
                    return
                if not f_fecha_inicio.value:
                    ui.notify("La fecha de inicio es requerida.", type="warning")
                    return
                if not f_cat.value or not f_abono.value:
                    ui.notify("Selecciona categoría y método de pago.", type="warning")
                    return

                monto_total_val = 0.0 if es_rec else float(f_monto_total.value or 0.0)
                num_cuotas_val = 0 if es_rec else max(1, int(f_num_cuotas.value or 1))
                auto_val = bool(f_auto_pago.value) if es_rec else False
                tipo_db = TIPO_RECURRENTE if es_rec else TIPO_PLAZO_FIJO

                crear_plan(
                    nombre_val,
                    monto_total_val,
                    num_cuotas_val,
                    float(f_monto_cuota.value),
                    date.fromisoformat(str(f_fecha_inicio.value)[:10]),
                    lookup_id(tipos_abono_all, str(f_abono.value)),
                    lookup_id(categorias_all, str(f_cat.value)),
                    str(f_clas.value),
                    (f_quien.value or "").strip(),
                    tipo_db,
                    auto_val,
                )
                new_plan_dialog.close()
                if es_rec:
                    ui.notify(f"Plan recurrente '{nombre_val}' creado.", type="positive")
                else:
                    ui.notify(
                        f"Plan '{nombre_val}' creado con {num_cuotas_val} cuotas.",
                        type="positive",
                    )
                on_data_changed()

            with ui.row().classes("w-full justify-end gap-2 mt-6"):
                ui.button("Cancelar", on_click=new_plan_dialog.close).props("flat no-caps")
                ui.button("Crear plan", icon="add", on_click=submit_plan).props(
                    "unelevated no-caps"
                ).classes("rounded-xl px-5 font-semibold").style(
                    f"background-color: {BRAND_TEAL}; color: white;"
                )

        new_plan_dialog.open()

    def open_cancel_dialog(plan_id: int, plan_nombre: str):
        cancel_dialog.clear()
        with cancel_dialog, ui.card().classes("lm-dialog-card w-full max-w-md p-6 gap-0"):
            with ui.row().classes("items-center gap-3 mb-3"):
                with ui.element("div").classes(
                    "w-10 h-10 rounded-xl flex items-center justify-center shrink-0"
                ).style("background: var(--lm-expense-soft); color: var(--lm-expense);"):
                    ui.icon("cancel", size="22px")
                with ui.column().classes("gap-0.5"):
                    ui.label("Cancelar plan").classes("text-base font-bold")
                    ui.label(plan_nombre).classes("text-xs font-medium").style("color: var(--lm-muted);")

            ui.label(
                "El plan se marcará como cancelado y dejará de mostrar cuotas pendientes. "
                "Las cuotas ya pagadas permanecen intactas en tus transacciones."
            ).classes("text-sm my-3")

            def confirm_cancel():
                cancelar_plan(plan_id)
                cancel_dialog.close()
                ui.notify(f"Plan '{plan_nombre}' cancelado.", type="positive")
                on_data_changed()

            with ui.row().classes("w-full justify-end gap-2 mt-4"):
                ui.button("Volver", on_click=cancel_dialog.close).props("flat no-caps")
                ui.button("Confirmar cancelación", icon="cancel", on_click=confirm_cancel).props(
                    "unelevated no-caps color=negative"
                ).classes("rounded-xl px-4 font-semibold")

        cancel_dialog.open()

    # ── Action Bar ───────────────────────────────────────────────────────────
    with ui.row().classes("w-full items-center justify-between gap-3 flex-wrap mb-4"):
        with ui.column().classes("gap-0.5"):
            ui.label("Suscripciones y planes a plazo fijo").classes("text-sm font-semibold").style(
                "color: var(--lm-muted);"
            )
        with ui.row().classes("items-center gap-2.5 flex-wrap"):
            reg_btn = ui.button(
                "Registrar pago",
                icon="check_circle_outline",
                on_click=lambda: open_pay_dialog(None),
            ).props("outline no-caps color=primary").classes("rounded-xl px-4 text-xs font-semibold")
            reg_btn.set_enabled(not cuotas.empty)

            ui.button(
                "Nuevo plan",
                icon="add",
                on_click=open_new_plan_dialog,
            ).props("unelevated no-caps").classes("rounded-xl px-4 text-xs font-semibold").style(
                f"background-color: {BRAND_TEAL}; color: white;"
            )

    # ── 4 KPI Cards ──────────────────────────────────────────────────────────
    with ui.element("div").classes("grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4 w-full"):
        kpi_card(
            title="Compromiso mensual",
            value=format_currency(compromiso_mensual),
            icon="credit_score",
            accent="expense",
            subtitle="Suscripciones y cuotas vigentes",
        )
        kpi_card(
            title="Planes activos",
            value=f"{len(activos)}",
            icon="autorenew",
            accent="teal",
            subtitle="Suscripciones + plazo fijo en curso",
        )
        kpi_card(
            title="Por vencer este mes",
            value=f"{pendientes_mes}",
            icon="event_note",
            accent="gold",
            subtitle=f"{len(cuotas)} cuota(s) totales programadas",
        )
        kpi_card(
            title="Próximo pago",
            value=proxima,
            icon="schedule",
            accent="neutral",
            subtitle="Fecha más próxima programada",
        )

    if activos.empty:
        with ui.column().classes("w-full mt-5"):
            empty_state(
                "autorenew",
                "No hay planes de pago activos",
                "Crea tu primera suscripción recurrente o compra a plazo fijo con el botón 'Nuevo plan'.",
            )
    else:
        recurrentes = activos[activos["tipo"] == TIPO_RECURRENTE].copy()
        fijos = activos[activos["tipo"] != TIPO_RECURRENTE].copy()

        # ── Suscripciones Recurrentes Section ────────────────────────────────
        if not recurrentes.empty:
            with ui.element("div").classes("lm-card w-full mt-5 overflow-hidden"):
                with ui.row().classes("w-full items-center justify-between px-5 py-4").style(
                    "border-bottom: 1px solid var(--lm-border);"
                ):
                    with ui.row().classes("items-center gap-2"):
                        ui.icon("all_inclusive", size="20px").style("color: var(--lm-teal);")
                        ui.label("Recurrentes").classes("text-sm font-bold")
                        ui.html(
                            f'<span class="lm-pill lm-pill-teal">{len(recurrentes)}</span>',
                            sanitize=False,
                        )
                    ui.label("Suscripciones continuas con renovación mensual").classes("text-xs hidden sm:block").style(
                        "color: var(--lm-muted);"
                    )

                with ui.column().classes("w-full gap-0"):
                    rec_rows = list(recurrentes.iterrows())
                    for idx_r, (_, plan) in enumerate(rec_rows):
                        pdict = plan.to_dict()
                        pid = int(plan["id"])
                        prox = str(plan["proxima_cuota"])[:10] if pd.notna(plan["proxima_cuota"]) and plan["proxima_cuota"] else "—"
                        is_due = prox != "—" and prox <= hoy_str
                        is_auto = bool(plan["auto_pago"])
                        is_income = str(plan["clasificacion"]) == "Ingreso Recurrente"
                        cuota_info = first_cuota_by_plan.get(pid)
                        border_style = (
                            "border-bottom: 1px solid var(--lm-border);" if idx_r < len(rec_rows) - 1 else ""
                        )

                        with ui.row().classes(
                            "w-full items-center justify-between px-5 py-3.5 gap-3 flex-wrap"
                        ).style(border_style):
                            with ui.row().classes("items-center gap-3 min-w-[200px] flex-1"):
                                with ui.element("div").classes(
                                    "w-9 h-9 rounded-xl flex items-center justify-center shrink-0"
                                ).style(
                                    "background: var(--lm-income-soft); color: var(--lm-income);"
                                    if is_income
                                    else "background: var(--lm-teal-soft); color: var(--lm-teal);"
                                ):
                                    ui.icon("trending_up" if is_income else "repeat", size="18px")
                                with ui.column().classes("gap-0.5"):
                                    ui.label(str(plan["nombre"])).classes("text-sm font-bold")
                                    ui.label(
                                        f"{plan['metodo_pago'] or '—'} · {plan['categoria'] or 'Sin categoría'}"
                                    ).classes("text-xs").style("color: var(--lm-muted);")

                            with ui.row().classes("items-center gap-4 flex-wrap"):
                                # Inline Auto-pago switch
                                def make_auto_handler(plan_id=pid, plan_name=str(plan["nombre"])):
                                    def _on_toggle(e):
                                        toggle_plan_auto_pago(plan_id, bool(e.value))
                                        ui.notify(
                                            f"Auto-pago {'activado' if e.value else 'desactivado'} para '{plan_name}'.",
                                            type="info",
                                        )
                                        on_data_changed()

                                    return _on_toggle

                                ui.switch(
                                    "Auto",
                                    value=is_auto,
                                    on_change=make_auto_handler(),
                                ).props("dense color=secondary").classes("text-xs")

                                with ui.column().classes("items-end gap-0 min-w-[115px]"):
                                    ui.label(f"{format_currency(float(plan['monto_cuota']))}/mes").classes(
                                        "lm-mono text-sm font-bold"
                                    ).style("color: var(--lm-income);" if is_income else "")
                                    if is_due:
                                        ui.html(
                                            f'<span class="lm-pill lm-pill-expense lm-mono">Vence {esc(prox)}</span>',
                                            sanitize=False,
                                        )
                                    else:
                                        ui.label(f"Próximo: {prox}").classes("lm-mono text-xs").style(
                                            "color: var(--lm-muted);"
                                        )

                                with ui.row().classes("items-center gap-1"):
                                    if cuota_info is not None:
                                        cid = int(cuota_info["id"])
                                        ui.button(
                                            "Pagar",
                                            icon="check",
                                            on_click=lambda cid=cid: open_pay_dialog(cid),
                                        ).props("outline dense no-caps color=primary").classes(
                                            "rounded-lg px-3 text-xs font-semibold"
                                        )
                                    ui.button(
                                        icon="edit",
                                        on_click=lambda d=pdict: open_edit_plan_dialog(d),
                                    ).props('flat round dense color=primary aria-label="Editar plan"').tooltip(
                                        "Editar plan"
                                    )
                                    ui.button(
                                        icon="cancel",
                                        on_click=lambda pid=pid, pname=str(plan["nombre"]): open_cancel_dialog(pid, pname),
                                    ).props('flat round dense color=negative aria-label="Cancelar plan"').tooltip(
                                        "Cancelar plan"
                                    )

        # ── Plazo Fijo Section ───────────────────────────────────────────────
        if not fijos.empty:
            with ui.row().classes("w-full items-center justify-between mt-6 mb-3"):
                with ui.row().classes("items-center gap-2"):
                    ui.icon("calendar_month", size="20px").style("color: var(--lm-teal);")
                    ui.label("Planes a plazo fijo").classes("text-sm font-bold")
                    ui.html(f'<span class="lm-pill lm-pill-teal">{len(fijos)}</span>', sanitize=False)

            with ui.element("div").classes("grid grid-cols-1 lg:grid-cols-2 gap-4 w-full"):
                for _, plan in fijos.iterrows():
                    pdict = plan.to_dict()
                    pid = int(plan["id"])
                    pagadas = int(plan["cuotas_pagadas"])
                    total_c = int(plan["num_cuotas"])
                    pct = pagadas / total_c if total_c else 0.0
                    prox = str(plan["proxima_cuota"])[:10] if pd.notna(plan["proxima_cuota"]) and plan["proxima_cuota"] else "—"
                    is_due = prox != "—" and prox <= hoy_str
                    cuota_info = first_cuota_by_plan.get(pid)

                    with ui.element("div").classes("lm-card lm-card-interactive p-5 flex flex-col gap-3"):
                        with ui.row().classes("w-full items-start justify-between gap-2 no-wrap"):
                            with ui.column().classes("gap-0.5 min-w-0"):
                                ui.label(str(plan["nombre"])).classes("text-base font-bold truncate")
                                ui.label(
                                    f"{plan['metodo_pago'] or '—'} · Total compra: {format_currency(float(plan['monto_total']))}"
                                ).classes("text-xs").style("color: var(--lm-muted);")
                            ui.label(f"{format_currency(float(plan['monto_cuota']))}/mes").classes(
                                "lm-mono text-base font-bold shrink-0"
                            ).style("color: var(--lm-teal);")

                        with ui.column().classes("w-full gap-1.5"):
                            with ui.row().classes("w-full items-center justify-between text-xs"):
                                ui.label(f"Pago {pagadas} de {total_c}").classes("font-semibold")
                                ui.label(f"{pct * 100:.0f}%").classes("lm-mono font-bold").style(
                                    "color: var(--lm-teal);"
                                )
                            ui.linear_progress(value=pct, show_value=False).props(
                                "rounded size=8px color=primary track-color=grey-4"
                            ).classes("w-full")

                        with ui.row().classes("w-full items-center justify-between pt-1 flex-wrap gap-2"):
                            if is_due:
                                ui.html(
                                    f'<span class="lm-pill lm-pill-expense lm-mono">Próximo: {esc(prox)}</span>',
                                    sanitize=False,
                                )
                            else:
                                ui.label(f"Próximo pago: {prox}").classes("lm-mono text-xs").style(
                                    "color: var(--lm-muted);"
                                )

                            with ui.row().classes("items-center gap-1"):
                                if cuota_info is not None:
                                    cid = int(cuota_info["id"])
                                    ui.button(
                                        "Registrar pago",
                                        icon="check",
                                        on_click=lambda cid=cid: open_pay_dialog(cid),
                                    ).props("outline dense no-caps color=primary").classes(
                                        "rounded-lg px-3 text-xs font-semibold"
                                    )
                                ui.button(
                                    icon="edit",
                                    on_click=lambda d=pdict: open_edit_plan_dialog(d),
                                ).props('flat round dense color=primary aria-label="Editar plan"').tooltip(
                                    "Editar plan"
                                )
                                ui.button(
                                    icon="cancel",
                                    on_click=lambda pid=pid, pname=str(plan["nombre"]): open_cancel_dialog(pid, pname),
                                ).props('flat round dense color=negative aria-label="Cancelar plan"').tooltip(
                                    "Cancelar plan"
                                )

    # ── Collapsible History (Completed & Cancelled Plans) ────────────────────
    if not historial.empty:
        with ui.element("div").classes("lm-card w-full mt-6 overflow-hidden"):
            with ui.expansion(
                f"Historial de planes ({len(historial)} completados o cancelados)",
                icon="history",
            ).classes("w-full").props("header-class='text-sm font-bold px-5 py-3'"):
                with ui.column().classes("w-full gap-0 px-5 pb-4"):
                    for idx_h, (_, plan) in enumerate(historial.iterrows()):
                        pid = int(plan["id"])
                        completed = _is_plan_completed(plan)
                        is_cancelled = int(plan["activo"]) == 0
                        badge_html = (
                            '<span class="lm-pill lm-pill-income">Completado</span>'
                            if completed
                            else '<span class="lm-pill lm-pill-neutral">Cancelado</span>'
                        )
                        border_style = (
                            "border-bottom: 1px solid var(--lm-border);" if idx_h < len(historial) - 1 else ""
                        )
                        with ui.row().classes(
                            "w-full items-center justify-between py-3 gap-3 flex-wrap"
                        ).style(border_style):
                            with ui.row().classes("items-center gap-2.5"):
                                ui.label(str(plan["nombre"])).classes("text-sm font-semibold")
                                ui.html(badge_html, sanitize=False)
                                ui.label(
                                    f"{format_currency(float(plan['monto_cuota']))}/mes · {plan['metodo_pago'] or '—'}"
                                ).classes("lm-mono text-xs").style("color: var(--lm-muted);")

                            if is_cancelled and not completed:
                                def make_reactivate(plan_id=pid, plan_name=str(plan["nombre"])):
                                    def _do():
                                        reactivar_plan(plan_id)
                                        ui.notify(f"Plan '{plan_name}' reactivado.", type="positive")
                                        on_data_changed()

                                    return _do

                                ui.button("Reactivar", icon="restore", on_click=make_reactivate()).props(
                                    "outline dense no-caps color=primary"
                                ).classes("rounded-lg px-3 text-xs font-semibold")
