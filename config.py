import os
from pathlib import Path

from dotenv import load_dotenv

# Load .env from project root if present (without overriding real env vars)
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

DB_PATH = Path(os.environ.get("FINANZAS_DB_PATH", "/home/hermes/finanzas/finanzas.db"))
APP_HOST = os.environ.get("FINANZAS_HOST", "0.0.0.0")
APP_PORT = int(os.environ.get("FINANZAS_PORT", "8501"))

# ── Transaction classifications ───────────────────────────────────────────────
CLASIFICACION_INGRESO = ["Ingreso Recurrente", "Ingreso", "Ajuste de Ingresos"]
CLASIFICACION_EGRESO = ["Gasto Recurrente", "Gasto", "Ajuste de Gastos"]
CLASIFICACION_AJUSTE = [c for c in CLASIFICACION_EGRESO + CLASIFICACION_INGRESO if "Ajuste" in c]

# ── Plan types (match values stored in DB) ────────────────────────────────────
TIPO_RECURRENTE = "recurrente"
TIPO_PLAZO_FIJO = "plazo_fijo"

# ── Global filter options ─────────────────────────────────────────────────────
TIPO_OPCIONES = ["Todos", "Ingresos", "Gastos", "Ajuste"]

# ── Transaction classification option lists (used in forms) ───────────────────
CLASIFICACIONES = ["Gasto", "Ingreso", "Ajuste de Gastos", "Ajuste de Ingresos"]
CLASIFICACIONES_RECURRENTES = ["Gasto Recurrente", "Ingreso Recurrente"]

# ── Payment methods counted as cash (not credit card) ─────────────────────────
METODOS_EFECTIVO = {"Efectivo", "Histórico/Efectivo"}

# ── Lunch Money-inspired brand & theme tokens ─────────────────────────────────
BRAND_TEAL = "#44958C"
BRAND_GOLD = "#FBB700"

CHART_PALETTE = [
    "#44958C",  # Brand teal
    "#FBB700",  # Brand gold
    "#E76F51",  # Warm coral
    "#5B8FB9",  # Soft slate blue
    "#6AB08A",  # Sage green
    "#9B72CF",  # Soft plum
    "#E8985E",  # Warm amber
    "#D96B8A",  # Muted rose
    "#3BA99C",  # Mint teal
    "#C4A035",  # Ochre
]

THEME_LIGHT = {
    "bg": "#F6F7F6",
    "surface": "#FFFFFF",
    "sidebar": "#FFFFFF",
    "border": "#E5E8E6",
    "text": "#1F2933",
    "muted": "#64748B",
    "ingreso": "#2D9D78",
    "egreso": "#DF5A49",
    "neutro": BRAND_TEAL,
    "gold": BRAND_GOLD,
    "grid": "#ECEFED",
    "tooltip_bg": "#1F2933",
    "tooltip_text": "#F8FAFC",
}

THEME_DARK = {
    "bg": "#111618",
    "surface": "#1A2124",
    "sidebar": "#151B1E",
    "border": "#2A3439",
    "text": "#EDF2F1",
    "muted": "#94A3A8",
    "ingreso": "#3CC496",
    "egreso": "#F06E5E",
    "neutro": "#55B3A8",
    "gold": BRAND_GOLD,
    "grid": "#242E33",
    "tooltip_bg": "#0F1416",
    "tooltip_text": "#EDF2F1",
}


def get_theme(dark: bool = False) -> dict:
    return THEME_DARK if dark else THEME_LIGHT


def get_chart_layout(dark: bool = False) -> dict:
    t = get_theme(dark)
    return dict(
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        font=dict(
            family="Plus Jakarta Sans, Avenir, -apple-system, BlinkMacSystemFont, sans-serif",
            color=t["text"],
            size=12,
        ),
        legend=dict(
            bgcolor="rgba(0,0,0,0)",
            bordercolor="rgba(0,0,0,0)",
            font=dict(size=11, color=t["muted"]),
        ),
        margin=dict(l=12, r=24, t=14, b=16),
        hovermode="closest",
        autotypenumbers="strict",
        hoverlabel=dict(
            bgcolor=t["tooltip_bg"],
            bordercolor=t["border"],
            align="left",
            font=dict(color=t["tooltip_text"], size=12),
        ),
        xaxis=dict(
            automargin=True,
            ticks="",
            gridcolor=t["grid"],
            linecolor=t["border"],
            zerolinecolor=t["border"],
            zerolinewidth=2,
            tickfont=dict(color=t["muted"], size=11),
        ),
        yaxis=dict(
            automargin=True,
            ticks="",
            gridcolor=t["grid"],
            linecolor=t["border"],
            zerolinecolor=t["border"],
            zerolinewidth=2,
            tickfont=dict(color=t["muted"], size=11),
        ),
    )


def get_chart_layout_pie(dark: bool = False) -> dict:
    layout = get_chart_layout(dark)
    layout.pop("xaxis", None)
    layout.pop("yaxis", None)
    layout["margin"] = dict(l=12, r=12, t=12, b=12)
    return layout


HEAD_HTML = """
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inconsolata:wght@500;600;700&family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap" rel="stylesheet">
"""

APP_CSS = """
:root {
    --lm-bg: #F6F7F6;
    --lm-surface: #FFFFFF;
    --lm-surface-subtle: #F9FAFA;
    --lm-sidebar: #FFFFFF;
    --lm-border: #E5E8E6;
    --lm-border-strong: #D4DAD6;
    --lm-text: #1F2933;
    --lm-text-secondary: #4B5563;
    --lm-muted: #6B7280;
    --lm-teal: #44958C;
    --lm-teal-hover: #367A72;
    --lm-teal-soft: rgba(68, 149, 140, 0.12);
    --lm-gold: #FBB700;
    --lm-gold-soft: rgba(251, 183, 0, 0.16);
    --lm-income: #2D9D78;
    --lm-income-soft: rgba(45, 157, 120, 0.12);
    --lm-expense: #DF5A49;
    --lm-expense-soft: rgba(223, 90, 73, 0.12);
    --lm-shadow: 0 1px 2px rgba(15, 23, 42, 0.04), 0 4px 12px rgba(15, 23, 42, 0.03);
    --lm-shadow-hover: 0 4px 16px rgba(15, 23, 42, 0.07);
}

body.body--dark {
    --lm-bg: #111618;
    --lm-surface: #1A2124;
    --lm-surface-subtle: #20292D;
    --lm-sidebar: #151B1E;
    --lm-border: #2A3439;
    --lm-border-strong: #3A474E;
    --lm-text: #EDF2F1;
    --lm-text-secondary: #CBD5D8;
    --lm-muted: #94A3A8;
    --lm-teal: #55B3A8;
    --lm-teal-hover: #44958C;
    --lm-teal-soft: rgba(85, 179, 168, 0.16);
    --lm-gold: #FBB700;
    --lm-gold-soft: rgba(251, 183, 0, 0.18);
    --lm-income: #3CC496;
    --lm-income-soft: rgba(60, 196, 150, 0.15);
    --lm-expense: #F06E5E;
    --lm-expense-soft: rgba(240, 110, 94, 0.15);
    --lm-shadow: 0 1px 2px rgba(0, 0, 0, 0.25), 0 6px 16px rgba(0, 0, 0, 0.2);
    --lm-shadow-hover: 0 6px 20px rgba(0, 0, 0, 0.35);
}

html, body {
    font-family: 'Plus Jakarta Sans', 'Avenir', -apple-system, BlinkMacSystemFont, sans-serif;
    background-color: var(--lm-bg) !important;
    color: var(--lm-text) !important;
    -webkit-font-smoothing: antialiased;
}

.lm-mono {
    font-family: 'Inconsolata', ui-monospace, SFMono-Regular, Menlo, monospace;
    font-variant-numeric: tabular-nums;
}

.q-page-container, .q-page {
    background-color: var(--lm-bg) !important;
}

.lm-sidebar {
    background-color: var(--lm-sidebar) !important;
    border-right: 1px solid var(--lm-border) !important;
}

.lm-header {
    background-color: var(--lm-surface) !important;
    border-bottom: 1px solid var(--lm-border) !important;
    color: var(--lm-text) !important;
}

.lm-card {
    background-color: var(--lm-surface);
    border: 1px solid var(--lm-border);
    border-radius: 14px;
    box-shadow: var(--lm-shadow);
    transition: box-shadow 0.18s ease, border-color 0.18s ease;
}

.lm-card-interactive:hover {
    box-shadow: var(--lm-shadow-hover);
    border-color: var(--lm-border-strong);
}

.lm-nav-item {
    border-radius: 10px;
    color: var(--lm-text-secondary);
    font-weight: 500;
    transition: background-color 0.15s ease, color 0.15s ease;
    cursor: pointer;
    position: relative;
}

.lm-nav-item:hover {
    background-color: var(--lm-surface-subtle);
    color: var(--lm-text);
}

.lm-nav-item-active {
    background-color: var(--lm-teal-soft) !important;
    color: var(--lm-teal) !important;
    font-weight: 700 !important;
}

.lm-nav-item-active::before {
    content: "";
    position: absolute;
    left: 0;
    top: 8px;
    bottom: 8px;
    width: 3.5px;
    border-radius: 0 4px 4px 0;
    background-color: var(--lm-teal);
}

.lm-filter-bar {
    background-color: var(--lm-surface);
    border: 1px solid var(--lm-border);
    border-radius: 14px;
    box-shadow: var(--lm-shadow);
}

.lm-pill {
    display: inline-flex;
    align-items: center;
    padding: 2px 10px;
    border-radius: 9999px;
    font-size: 0.75rem;
    font-weight: 600;
    line-height: 1.4;
    white-space: nowrap;
}

.lm-pill-teal {
    background-color: var(--lm-teal-soft);
    color: var(--lm-teal);
}

.lm-pill-gold {
    background-color: var(--lm-gold-soft);
    color: #9A6B00;
}

body.body--dark .lm-pill-gold {
    color: #FCD34D;
}

.lm-pill-income {
    background-color: var(--lm-income-soft);
    color: var(--lm-income);
}

.lm-pill-expense {
    background-color: var(--lm-expense-soft);
    color: var(--lm-expense);
}

.lm-pill-neutral {
    background-color: var(--lm-surface-subtle);
    border: 1px solid var(--lm-border);
    color: var(--lm-text-secondary);
}

/* Crisp Quasar table styling */
.lm-table.q-table__card {
    background-color: var(--lm-surface) !important;
    color: var(--lm-text) !important;
    box-shadow: none !important;
    border: none !important;
}

.lm-table thead tr th {
    font-size: 0.72rem !important;
    font-weight: 700 !important;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--lm-muted) !important;
    background-color: var(--lm-surface-subtle) !important;
    border-bottom: 1px solid var(--lm-border) !important;
    padding: 10px 10px !important;
}

.lm-table tbody tr td {
    border-bottom: 1px solid var(--lm-border) !important;
    padding: 9px 10px !important;
    font-size: 0.85rem;
}

.lm-table tbody tr:hover {
    background-color: var(--lm-surface-subtle) !important;
}

/* Segmented toggle polish */
.lm-toggle .q-btn {
    font-size: 0.78rem;
    font-weight: 600;
    text-transform: none;
    padding: 4px 12px;
}

/* Dialog card polish */
.lm-dialog-card {
    background-color: var(--lm-surface) !important;
    color: var(--lm-text) !important;
    border: 1px solid var(--lm-border);
    border-radius: 16px !important;
}

/* Subtle custom scrollbars */
::-webkit-scrollbar {
    width: 7px;
    height: 7px;
}
::-webkit-scrollbar-track {
    background: transparent;
}
::-webkit-scrollbar-thumb {
    background: var(--lm-border-strong);
    border-radius: 9999px;
}
"""
