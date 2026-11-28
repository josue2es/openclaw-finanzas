import hashlib
from nicegui import ui

from config import APP_CSS, BRAND_GOLD, BRAND_TEAL, HEAD_HTML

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


def apply_theme(dark: bool = False):
    """Inject Lunch Money-inspired fonts, CSS variables, Quasar brand colors, and dark mode state."""
    ui.add_head_html(HEAD_HTML, shared=True)
    ui.add_css(APP_CSS, shared=True)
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
                    f'<span class="{pill_cls} lm-mono">{arrow} {format_currency(delta, signed=True)}</span>',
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
