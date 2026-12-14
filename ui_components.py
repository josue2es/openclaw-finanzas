import hashlib
import html
from datetime import date
from functools import lru_cache
from typing import Callable

from nicegui import ui

from config import APP_CSS, BRAND_GOLD, BRAND_TEAL, CLASIFICACIONES, CLASIFICACION_INGRESO, HEAD_HTML
from data import actualizar_transaccion, agregar_transaccion, cargar_catalogos, lookup_id

_CLASIFICACION_POSITIVA = set(CLASIFICACION_INGRESO)

# Soft Lunch Money-inspired category pill palettes (bg_light, text_light, bg_dark, text_dark)
_CATEGORY_PILL_STYLES = [
    ("#E6F4F1", "#266B63", "rgba(68,149,140,0.22)", "#7AD3C9"),
    ("#FEF3C7", "#925E00", "rgba(251,183,0,0.20)", "#FCD34D"),
    ("#FDECE8", "#A83B2B", "rgba(223,90,73,0.20)", "#FCA59A"),
    ("#E8F1FA", "#2B5E8C", "rgba(91,143,185,0.22)", "#93C5FD"),
    ("#F1EBFA", "#5F3E94", "rgba(155,114,207,0.22)", "#C4B5FD"),
    ("#EAF5EE", "#256D49", "rgba(106,176,138,0.22)", "#86EFAC"),
    ("#FDF0E4", "#9A5218", "rgba(232,152,94,0.22)", "#FDBA74"),
    ("#FCEBF1", "#9B3357", "rgba(217,107,138,0.22)", "#F9A8D4"),
]


def esc(value) -> str:
    """Safely HTML-escape any value before rendering inside ui.html(..., sanitize=False)."""
    return html.escape("" if value is None else str(value), quote=True)


_THEME_ASSETS_INJECTED = False


def apply_theme(dark: bool = False):
    """Inject Lunch Money-inspired fonts, CSS variables, Quasar brand colors, and dark mode state."""
    global _THEME_ASSETS_INJECTED
    if not _THEME_ASSETS_INJECTED:
        ui.add_head_html(HEAD_HTML, shared=True)
        ui.add_css(APP_CSS, shared=True)
        _THEME_ASSETS_INJECTED = True
    ui.colors(
        primary=BRAND_TEAL,
        secondary=BRAND_GOLD,
        accent=BRAND_TEAL,
        positive="#2D9D78",
        negative="#DF5A49",
        warning="#E5A100",
        info="#5B8FB9",
    )
    return ui.dark_mode(value=dark)


@lru_cache(maxsize=256)
def category_badge_style(name: str, dark: bool = False) -> str:
    """Return deterministic inline CSS for a Lunch Money-style colored category pill."""
    key = (name or "Sin categoría").encode("utf-8")
    idx = int(hashlib.md5(key).hexdigest(), 16) % len(_CATEGORY_PILL_STYLES)
    bg_l, fg_l, bg_d, fg_d = _CATEGORY_PILL_STYLES[idx]
    bg, fg = (bg_d, fg_d) if dark else (bg_l, fg_l)
    return f"background-color: {bg}; color: {fg};"


def format_currency(value: float, signed: bool = False) -> str:
    if signed:
        sign = "+" if value > 0 else ("-" if value < 0 else "")
        return f"{sign}${abs(value):,.2f}"
    if value < 0:
        return f"-${abs(value):,.2f}"
    return f"${value:,.2f}"


def kpi_card(
    title: str,
    value: str,
    icon: str,
    accent: str = "teal",
    delta: float | None = None,
    inverse_delta: bool = False,
    delta_label: str = "vs. mes anterior",
    subtitle: str | None = None,
):
    """Render a clean Lunch Money-inspired KPI card with tabular figures and semantic delta pill."""
    accent_map = {
        "teal": ("var(--lm-teal-soft)", "var(--lm-teal)"),
        "income": ("var(--lm-income-soft)", "var(--lm-income)"),
        "expense": ("var(--lm-expense-soft)", "var(--lm-expense)"),
        "gold": ("var(--lm-gold-soft)", "#C28700"),
        "neutral": ("var(--lm-surface-subtle)", "var(--lm-text-secondary)"),
    }
    icon_bg, icon_fg = accent_map.get(accent, accent_map["teal"])

    with ui.element("div").classes("lm-card lm-card-interactive p-5 flex flex-col justify-between gap-3"):
        with ui.row().classes("w-full items-center justify-between no-wrap"):
            ui.label(title).classes("text-xs font-bold uppercase tracking-wider").style(
                "color: var(--lm-muted);"
            )
            with ui.element("div").classes(
                "w-9 h-9 rounded-xl flex items-center justify-center shrink-0"
            ).style(f"background: {icon_bg}; color: {icon_fg};"):
                ui.icon(icon, size="19px")

        ui.label(value).classes("lm-mono text-2xl sm:text-3xl font-bold tracking-tight leading-none")

        if delta is not None:
            is_positive_change = delta > 0
            is_zero = abs(delta) < 0.005
            if is_zero:
                pill_cls = "lm-pill lm-pill-neutral"
                arrow = "—"
            else:
                good = (not is_positive_change) if inverse_delta else is_positive_change
                pill_cls = "lm-pill lm-pill-income" if good else "lm-pill lm-pill-expense"
                arrow = "▲" if is_positive_change else "▼"
            with ui.row().classes("items-center gap-2 flex-wrap"):
                ui.html(
                    f'<span class="{pill_cls} lm-mono">{arrow} {esc(format_currency(delta, signed=True))}</span>',
                    sanitize=False,
                )
                ui.label(delta_label).classes("text-xs").style("color: var(--lm-muted);")
        elif subtitle:
            ui.label(subtitle).classes("text-xs").style("color: var(--lm-muted);")
        else:
            ui.element("div").classes("h-4")


def chart_card(
    title: str,
    subtitle: str,
    figure: dict | None,
    empty_text: str = "Sin datos suficientes para esta gráfica",
    height: str = "340px",
):
    """Render an elevated Lunch Money-style card wrapping a Plotly chart."""
    with ui.element("div").classes("lm-card p-5 flex flex-col gap-2 w-full"):
        with ui.column().classes("gap-0.5 mb-1"):
            ui.label(title).classes("text-sm font-bold tracking-tight")
            if subtitle:
                ui.label(subtitle).classes("text-xs").style("color: var(--lm-muted);")

        if figure is None:
            with ui.column().classes("w-full items-center justify-center gap-2").style(
                f"height: {height};"
            ):
                ui.icon("bar_chart", size="36px").style("color: var(--lm-border-strong);")
                ui.label(empty_text).classes("text-xs").style("color: var(--lm-muted);")
        else:
            ui.plotly(figure).classes("w-full").style(f"height: {height};")


def category_pill(name: str, dark: bool = False):
    """Render a Lunch Money-style colored category pill."""
    ui.html(
        f'<span class="lm-pill" style="{category_badge_style(name, dark=dark)}">{esc(name)}</span>',
        sanitize=False,
    )


def dialog_header(
    title: str,
    on_close: Callable[[], None],
    subtitle: str | None = None,
    icon: str | None = None,
    icon_bg: str = "var(--lm-teal-soft)",
    icon_fg: str = "var(--lm-teal)",
    margin_cls: str = "mb-4",
):
    """Render a consistent modal header with optional icon badge, title/subtitle, and close button."""
    with ui.row().classes(f"w-full items-center justify-between {margin_cls}"):
        with ui.row().classes("items-center gap-2.5"):
            if icon:
                with ui.element("div").classes(
                    "w-9 h-9 rounded-xl flex items-center justify-center shrink-0"
                ).style(f"background: {icon_bg}; color: {icon_fg};"):
                    ui.icon(icon, size="20px")
            if subtitle:
                with ui.column().classes("gap-0"):
                    ui.label(title).classes("text-base font-bold")
                    ui.label(subtitle).classes("text-xs").style("color: var(--lm-muted);")
            else:
                ui.label(title).classes("text-base font-bold")
        ui.button(icon="close", on_click=on_close).props("flat round dense")


def dialog_actions(
    on_cancel: Callable[[], None],
    confirm_label: str,
    on_confirm: Callable[[], None],
    *,
    confirm_icon: str = "check",
    cancel_label: str = "Cancelar",
    negative: bool = False,
    margin_cls: str = "mt-5",
):
    """Render a consistent modal footer with Cancel and primary/negative Confirm buttons."""
    with ui.row().classes(f"w-full justify-end gap-2 {margin_cls}"):
        ui.button(cancel_label, on_click=on_cancel).props("flat no-caps").style("color: var(--lm-muted);")
        if negative:
            ui.button(confirm_label, icon=confirm_icon, on_click=on_confirm).props(
                "unelevated no-caps color=negative"
            ).classes("rounded-xl px-4 font-semibold")
        else:
            ui.button(confirm_label, icon=confirm_icon, on_click=on_confirm).props(
                "unelevated no-caps"
            ).classes("rounded-xl px-5 font-semibold").style(
                f"background-color: {BRAND_TEAL}; color: white;"
            )


def open_confirm_dialog(
    dialog: ui.dialog,
    *,
    title: str,
    subtitle: str,
    summary: str,
    on_confirm: Callable[[], None],
    confirm_label: str = "Eliminar",
    confirm_icon: str = "delete",
    cancel_label: str = "Cancelar",
    icon: str = "delete_outline",
):
    """Open a reusable destructive confirmation modal."""
    dialog.clear()
    with dialog, ui.card().classes("lm-dialog-card w-full max-w-md p-6 gap-0"):
        with ui.row().classes("items-center gap-3 mb-3"):
            with ui.element("div").classes(
                "w-10 h-10 rounded-xl flex items-center justify-center shrink-0"
            ).style("background: var(--lm-expense-soft); color: var(--lm-expense);"):
                ui.icon(icon, size="22px")
            with ui.column().classes("gap-0.5"):
                ui.label(title).classes("text-base font-bold")
                ui.label(subtitle).classes("text-xs").style("color: var(--lm-muted);")
        ui.label(summary).classes("text-sm my-3")
        dialog_actions(
            dialog.close,
            confirm_label,
            on_confirm,
            confirm_icon=confirm_icon,
            cancel_label=cancel_label,
            negative=True,
            margin_cls="mt-4",
        )
    dialog.open()


def empty_state(icon: str, title: str, subtitle: str):
    """Render a friendly centered empty-state card."""
    with ui.element("div").classes(
        "lm-card p-10 w-full flex flex-col items-center justify-center text-center gap-2"
    ):
        with ui.element("div").classes(
            "w-12 h-12 rounded-2xl flex items-center justify-center mb-1"
        ).style("background: var(--lm-teal-soft); color: var(--lm-teal);"):
            ui.icon(icon, size="26px")
        ui.label(title).classes("text-base font-bold")
        ui.label(subtitle).classes("text-sm max-w-md").style("color: var(--lm-muted);")


def open_transaction_dialog(
    dialog: ui.dialog,
    on_saved: Callable[[], None],
    row_data: dict | None = None,
    default_date: str | None = None,
):
    """Open the shared Lunch Money-inspired Add / Edit Transaction modal."""
    categorias, tipos_abono = cargar_catalogos(solo_activos=True)
    categorias_all, tipos_abono_all = cargar_catalogos(solo_activos=False)
    cat_nombres = categorias["nombre"].tolist()
    abono_nombres = tipos_abono["nombre"].tolist()

    is_edit = row_data is not None
    dialog.clear()

    default_fecha = (
        str(row_data["fecha"])[:10]
        if is_edit and row_data.get("fecha")
        else (default_date or str(date.today()))
    )
    default_desc = str(row_data.get("descripcion") or "") if is_edit else ""
    default_monto = abs(float(row_data["monto"])) if is_edit else 0.0
    default_clas = (
        row_data["clasificacion"]
        if is_edit and row_data.get("clasificacion") in CLASIFICACIONES
        else CLASIFICACIONES[0]
    )
    clas_options = list(CLASIFICACIONES)
    if is_edit and row_data.get("clasificacion") and row_data["clasificacion"] not in clas_options:
        clas_options.append(row_data["clasificacion"])
        default_clas = row_data["clasificacion"]

    # If editing a row whose category/method was archived, keep it selectable so saving doesn't break
    if is_edit and row_data.get("categoria") and row_data["categoria"] not in cat_nombres:
        if row_data["categoria"] in categorias_all["nombre"].tolist():
            cat_nombres = [row_data["categoria"]] + cat_nombres
    if is_edit and row_data.get("metodo_pago") and row_data["metodo_pago"] not in abono_nombres:
        if row_data["metodo_pago"] in tipos_abono_all["nombre"].tolist():
            abono_nombres = [row_data["metodo_pago"]] + abono_nombres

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
    default_quien = (
        ""
        if not is_edit or str(row_data.get("quien") or "").strip() in ("", "—")
        else str(row_data["quien"])
    )

    with dialog, ui.card().classes("lm-dialog-card w-full max-w-lg p-6 gap-0"):
        dialog_header(
            f"Editar transacción #{row_data['id']}" if is_edit else "Nueva transacción",
            dialog.close,
            subtitle=(
                "Actualiza los detalles de este movimiento"
                if is_edit
                else "Ingresa el monto en positivo; el signo se asigna según el tipo"
            ),
            icon="edit" if is_edit else "add",
            margin_cls="mb-5",
        )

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
            cat_id = lookup_id(categorias_all, str(f_cat.value))
            abono_id = lookup_id(tipos_abono_all, str(f_abono.value))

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
                    revisado=1,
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
                    revisado=1,
                )
                ui.notify("Transacción agregada.", type="positive")

            dialog.close()
            on_saved()

        dialog_actions(
            dialog.close,
            "Guardar cambios" if is_edit else "Guardar transacción",
            save_tx,
            margin_cls="mt-6",
        )

    dialog.open()
