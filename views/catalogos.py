from typing import Callable

from nicegui import ui

from config import BRAND_TEAL
from data import (
    actualizar_categoria,
    actualizar_tipo_abono,
    agregar_categoria,
    agregar_tipo_abono,
    cargar_catalogos,
    db_mtime,
    toggle_categoria_activo,
    toggle_tipo_abono_activo,
)
from tecnologia import TECH_GRUPO
from ui_components import category_badge_style, esc

_TIPOS_ABONO_TIPO = ["efectivo", "tarjeta", "transferencia", "otro"]


def render_catalogos(on_data_changed: Callable[[], None], dark: bool = False):
    """Render the Lunch Money-inspired Categories & Payment Methods manager (Catálogos)."""
    categorias, tipos_abono = cargar_catalogos(db_mtime(), solo_activos=False)

    cat_dialog = ui.dialog()
    abono_dialog = ui.dialog()

    def open_cat_dialog(row_data: dict | None = None):
        is_edit = row_data is not None
        cat_dialog.clear()
        with cat_dialog, ui.card().classes("lm-dialog-card w-full max-w-sm p-6 gap-0"):
            with ui.row().classes("w-full items-center justify-between mb-4"):
                ui.label("Editar categoría" if is_edit else "Nueva categoría").classes("text-base font-bold")
                ui.button(icon="close", on_click=cat_dialog.close).props("flat round dense")

            f_nombre = ui.input(
                "Nombre",
                value=str(row_data["nombre"]) if is_edit else "",
                placeholder="Ej. Mascotas, Gimnasio...",
            ).props("outlined dense autofocus").classes("w-full")

            # Groups let the dashboard treat several categories as one block — e.g. every
            # category in "Tecnología & IA" shows up in that tab.
            grupos_existentes = sorted(
                {str(g).strip() for g in categorias["grupo"].tolist() if str(g).strip()} | {TECH_GRUPO}
            )
            curr_grupo = str(row_data.get("grupo") or "").strip() if is_edit else ""
            f_grupo = ui.select(
                ["", *grupos_existentes],
                label="Grupo (opcional)",
                value=curr_grupo,
                new_value_mode="add-unique",
            ).props("outlined dense clearable hint='Escribe para crear un grupo nuevo'").classes("w-full mt-3")

            def save():
                nombre = (f_nombre.value or "").strip()
                grupo = str(f_grupo.value or "").strip()
                if not nombre:
                    ui.notify("El nombre es requerido.", type="warning")
                    return
                try:
                    if is_edit:
                        actualizar_categoria(int(row_data["id"]), nombre, grupo)
                        ui.notify("Categoría actualizada.", type="positive")
                    else:
                        agregar_categoria(nombre, grupo)
                        ui.notify(f"Categoría '{nombre}' agregada.", type="positive")
                except Exception as exc:
                    ui.notify(f"No se pudo guardar: {exc}", type="negative")
                    return
                cat_dialog.close()
                on_data_changed()

            f_nombre.on("keydown.enter", lambda _: save())

            with ui.row().classes("w-full justify-end gap-2 mt-5"):
                ui.button("Cancelar", on_click=cat_dialog.close).props("flat no-caps")
                ui.button("Guardar", icon="check", on_click=save).props("unelevated no-caps").classes(
                    "rounded-xl px-4 font-semibold"
                ).style(f"background-color: {BRAND_TEAL}; color: white;")

        cat_dialog.open()

    def open_abono_dialog(row_data: dict | None = None):
        is_edit = row_data is not None
        abono_dialog.clear()
        curr_tipo = str(row_data.get("tipo") or "tarjeta") if is_edit else "tarjeta"
        tipo_opts = list(_TIPOS_ABONO_TIPO)
        if curr_tipo and curr_tipo not in tipo_opts:
            tipo_opts.append(curr_tipo)

        with abono_dialog, ui.card().classes("lm-dialog-card w-full max-w-md p-6 gap-0"):
            with ui.row().classes("w-full items-center justify-between mb-4"):
                ui.label("Editar método de pago" if is_edit else "Nuevo método de pago").classes(
                    "text-base font-bold"
                )
                ui.button(icon="close", on_click=abono_dialog.close).props("flat round dense")

            f_nombre = ui.input(
                "Nombre",
                value=str(row_data["nombre"]) if is_edit else "",
                placeholder="Ej. Amex Gold, Efectivo...",
            ).props("outlined dense autofocus").classes("w-full mb-3")

            with ui.element("div").classes("grid grid-cols-1 sm:grid-cols-2 gap-3 w-full"):
                f_tipo = ui.select(tipo_opts, label="Tipo", value=curr_tipo).props("outlined dense").classes("w-full")
                f_alias = ui.input(
                    "Alias corto (opcional)",
                    value=str(row_data.get("alias") or "") if is_edit else "",
                    placeholder="Ej. amex",
                ).props("outlined dense").classes("w-full")

            def save():
                nombre = (f_nombre.value or "").strip()
                if not nombre:
                    ui.notify("El nombre es requerido.", type="warning")
                    return
                try:
                    if is_edit:
                        actualizar_tipo_abono(
                            int(row_data["id"]), nombre, str(f_tipo.value or ""), (f_alias.value or "").strip()
                        )
                        ui.notify("Método de pago actualizado.", type="positive")
                    else:
                        agregar_tipo_abono(nombre, str(f_tipo.value or ""), (f_alias.value or "").strip())
                        ui.notify(f"Método '{nombre}' agregado.", type="positive")
                except Exception as exc:
                    ui.notify(f"No se pudo guardar: {exc}", type="negative")
                    return
                abono_dialog.close()
                on_data_changed()

            with ui.row().classes("w-full justify-end gap-2 mt-5"):
                ui.button("Cancelar", on_click=abono_dialog.close).props("flat no-caps")
                ui.button("Guardar", icon="check", on_click=save).props("unelevated no-caps").classes(
                    "rounded-xl px-4 font-semibold"
                ).style(f"background-color: {BRAND_TEAL}; color: white;")

        abono_dialog.open()

    # ── Two-Column Layout: Categorías & Métodos de Pago ──────────────────────
    with ui.element("div").classes("grid grid-cols-1 lg:grid-cols-2 gap-5 w-full"):
        # Left Card: Categorías
        with ui.element("div").classes("lm-card overflow-hidden flex flex-col"):
            with ui.row().classes("w-full items-center justify-between px-5 py-4").style(
                "border-bottom: 1px solid var(--lm-border);"
            ):
                with ui.row().classes("items-center gap-2"):
                    ui.icon("label", size="20px").style("color: var(--lm-teal);")
                    ui.label("Categorías").classes("text-sm font-bold")
                    ui.html(f'<span class="lm-pill lm-pill-teal">{len(categorias)}</span>', sanitize=False)
                ui.button("Agregar", icon="add", on_click=lambda: open_cat_dialog(None)).props(
                    "unelevated dense no-caps"
                ).classes("rounded-lg px-3 text-xs font-semibold").style(
                    f"background-color: {BRAND_TEAL}; color: white;"
                )

            with ui.column().classes("w-full gap-0"):
                cat_rows = list(categorias.iterrows())
                for idx_c, (_, row) in enumerate(cat_rows):
                    rdict = row.to_dict()
                    cid = int(row["id"])
                    cname = str(row["nombre"])
                    activo = bool(int(row["activo"]))
                    b_style = "border-bottom: 1px solid var(--lm-border);" if idx_c < len(cat_rows) - 1 else ""
                    opacity_cls = "" if activo else "opacity-55"

                    with ui.row().classes(
                        f"w-full items-center justify-between px-5 py-3 gap-2 {opacity_cls}"
                    ).style(b_style):
                        with ui.row().classes("items-center gap-2"):
                            ui.html(
                                f'<span class="lm-pill" style="{category_badge_style(cname, dark=dark)}">'
                                f"{esc(cname)}</span>",
                                sanitize=False,
                            )
                            cgrupo = str(row.get("grupo") or "").strip()
                            if cgrupo:
                                ui.html(
                                    f'<span class="lm-pill lm-pill-neutral text-[11px]">{esc(cgrupo)}</span>',
                                    sanitize=False,
                                )
                            if not activo:
                                ui.html('<span class="lm-pill lm-pill-neutral">Archivada</span>', sanitize=False)

                        with ui.row().classes("items-center gap-1"):
                            ui.button(
                                icon="edit",
                                on_click=lambda d=rdict: open_cat_dialog(d),
                            ).props('flat round dense size=sm color=primary aria-label="Editar categoría"').tooltip(
                                "Editar nombre y grupo"
                            )

                            def make_cat_toggle(cat_id=cid, cat_name=cname, cur=activo):
                                def _do():
                                    toggle_categoria_activo(cat_id, not cur)
                                    ui.notify(
                                        f"Categoría '{cat_name}' {'archivada' if cur else 'reactivada'}.",
                                        type="info",
                                    )
                                    on_data_changed()

                                return _do

                            ui.button(
                                icon="archive" if activo else "unarchive",
                                color=None,
                                on_click=make_cat_toggle(),
                            ).props("flat round dense size=sm").style("color: var(--lm-muted);").tooltip(
                                "Archivar (ocultar en formularios)" if activo else "Reactivar"
                            )

        # Right Card: Métodos de Pago (tipos_abono)
        with ui.element("div").classes("lm-card overflow-hidden flex flex-col"):
            with ui.row().classes("w-full items-center justify-between px-5 py-4").style(
                "border-bottom: 1px solid var(--lm-border);"
            ):
                with ui.row().classes("items-center gap-2"):
                    ui.icon("credit_card", size="20px").style("color: var(--lm-teal);")
                    ui.label("Métodos de pago").classes("text-sm font-bold")
                    ui.html(f'<span class="lm-pill lm-pill-teal">{len(tipos_abono)}</span>', sanitize=False)
                ui.button("Agregar", icon="add", on_click=lambda: open_abono_dialog(None)).props(
                    "unelevated dense no-caps"
                ).classes("rounded-lg px-3 text-xs font-semibold").style(
                    f"background-color: {BRAND_TEAL}; color: white;"
                )

            with ui.column().classes("w-full gap-0"):
                ab_rows = list(tipos_abono.iterrows())
                for idx_a, (_, row) in enumerate(ab_rows):
                    rdict = row.to_dict()
                    aid = int(row["id"])
                    aname = str(row["nombre"])
                    atipo = str(row.get("tipo") or "")
                    aalias = str(row.get("alias") or "")
                    activo = bool(int(row["activo"]))
                    b_style = "border-bottom: 1px solid var(--lm-border);" if idx_a < len(ab_rows) - 1 else ""
                    opacity_cls = "" if activo else "opacity-55"

                    with ui.row().classes(
                        f"w-full items-center justify-between px-5 py-3 gap-2 {opacity_cls}"
                    ).style(b_style):
                        with ui.column().classes("gap-0.5"):
                            with ui.row().classes("items-center gap-2"):
                                ui.label(aname).classes("text-sm font-semibold")
                                if atipo:
                                    ui.html(
                                        f'<span class="lm-pill lm-pill-neutral">{esc(atipo)}</span>',
                                        sanitize=False,
                                    )
                                if not activo:
                                    ui.html('<span class="lm-pill lm-pill-neutral">Archivado</span>', sanitize=False)
                            if aalias:
                                ui.label(f"Alias: {aalias}").classes("lm-mono text-[11px]").style(
                                    "color: var(--lm-muted);"
                                )

                        with ui.row().classes("items-center gap-1"):
                            ui.button(
                                icon="edit",
                                on_click=lambda d=rdict: open_abono_dialog(d),
                            ).props('flat round dense size=sm color=primary aria-label="Editar método"').tooltip(
                                "Editar"
                            )

                            def make_abono_toggle(ab_id=aid, ab_name=aname, cur=activo):
                                def _do():
                                    toggle_tipo_abono_activo(ab_id, not cur)
                                    ui.notify(
                                        f"Método '{ab_name}' {'archivado' if cur else 'reactivado'}.",
                                        type="info",
                                    )
                                    on_data_changed()

                                return _do

                            ui.button(
                                icon="archive" if activo else "unarchive",
                                color=None,
                                on_click=make_abono_toggle(),
                            ).props("flat round dense size=sm").style("color: var(--lm-muted);").tooltip(
                                "Archivar (ocultar en formularios)" if activo else "Reactivar"
                            )
