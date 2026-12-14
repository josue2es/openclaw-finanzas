"""Theme-aware Plotly chart builders returning declarative Plotly.js dicts directly."""

import pandas as pd

from config import (
    CHART_PALETTE,
    CLASIFICACION_INGRESO,
    get_chart_layout,
    get_chart_layout_pie,
    get_theme,
)
from data import egresos_df as _egresos
from tecnologia import TECH_CATEGORIAS, color_categoria_tech

PLOTLY_CONFIG = {"displayModeBar": False, "responsive": True}
_MONO = "Inconsolata, monospace"
# Minimal subset of plotly.io.templates["plotly"] so Plotly.js expands tight
# margins around tick labels/titles (automargin) and separates axis titles from
# tick labels (title.standoff=15) even when individual charts override axes.
_BASE_TEMPLATE = {
    "data": {"pie": [{"type": "pie", "automargin": True}]},
    "layout": {
        "autotypenumbers": "strict",
        "hovermode": "closest",
        "hoverlabel": {"align": "left"},
        "xaxis": {"automargin": True, "ticks": "", "title": {"standoff": 15}, "zerolinewidth": 2},
        "yaxis": {"automargin": True, "ticks": "", "title": {"standoff": 15}, "zerolinewidth": 2},
    },
}


def _figure(data: list[dict], layout: dict) -> dict:
    layout["template"] = _BASE_TEMPLATE
    return {"data": data, "layout": layout, "config": PLOTLY_CONFIG}


def _horizontal_legend(t: dict, *, x: float = 0, xanchor: str = "left", traceorder: str | None = None) -> dict:
    legend = {
        "orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": xanchor, "x": x,
        "bgcolor": "rgba(0,0,0,0)", "font": {"size": 11, "color": t["muted"]}, "title": {"text": ""},
    }
    if traceorder is not None:
        legend["traceorder"] = traceorder
    return legend


def _total_annotations(items, t: dict, *, vertical: bool = False) -> list[dict]:
    if vertical:
        return [
            {
                "x": k, "y": float(v), "text": f"${v:,.0f}", "yanchor": "bottom",
                "showarrow": False, "yshift": 2, "font": {"family": _MONO, "size": 11, "color": t["text"]},
            }
            for k, v in items if v > 0
        ]
    return [
        {
            "x": float(v), "y": k, "text": f"${v:,.0f}", "xanchor": "left",
            "showarrow": False, "xshift": 6, "font": {"family": _MONO, "size": 12, "color": t["text"]},
        }
        for k, v in items
    ]


def _donut_chart(
    labels: list[str], values: list[float], total: float, center_label: str, hole: float, dark: bool,
) -> dict:
    t = get_theme(dark)
    trace = {
        "type": "pie", "labels": labels, "values": values, "hole": hole,
        "automargin": True, "textposition": "outside", "textinfo": "percent+label",
        "textfont": {"size": 11, "color": t["text"]},
        "hovertemplate": "<b>%{label}</b><br>$%{value:,.2f} (%{percent})<extra></extra>",
    }
    layout = get_chart_layout_pie(dark)
    layout["piecolorway"] = CHART_PALETTE
    layout["showlegend"] = False
    layout["annotations"] = [{
        "text": (
            f"<span style='font-size:11px;color:{t['muted']}'>{center_label}</span><br>"
            f"<b style='font-family:Inconsolata,monospace;font-size:16px;color:{t['text']}'>${total:,.0f}</b>"
        ),
        "x": 0.5, "y": 0.5, "showarrow": False,
    }]
    return _figure([trace], layout)


# 1 - Egresos por Tipo de Pago y Categoría
def grafica_metodo_pago(df: pd.DataFrame, dark: bool = False) -> dict | None:
    egresos = _egresos(df)
    if egresos.empty:
        return None
    grouped = (
        pd.DataFrame({
            "metodo_pago": egresos["metodo_pago"].fillna("Sin método"),
            "categoria": egresos["categoria"].fillna("Sin categoría"),
            "monto": egresos["monto"].abs(),
        })
        .groupby(["metodo_pago", "categoria"], sort=False)["monto"]
        .sum()
        .reset_index()
    )
    # Sort ascending so that Plotly (bottom-to-top) renders the largest bar at the top
    totals = grouped.groupby("metodo_pago")["monto"].sum().sort_values(ascending=True)
    t = get_theme(dark)

    traces = [
        {
            "type": "bar", "orientation": "h", "name": str(cat),
            "x": sub["monto"].tolist(), "y": sub["metodo_pago"].tolist(),
            "marker": {"color": CHART_PALETTE[idx % len(CHART_PALETTE)], "line": {"width": 0}},
            "hovertemplate": "<b>%{y}</b> · %{fullData.name}<br>$%{x:,.2f}<extra></extra>",
        }
        for idx, (cat, sub) in enumerate(grouped.groupby("categoria", sort=False))
    ]
    layout = get_chart_layout(dark)
    layout["barmode"] = "stack"
    layout["margin"] = {"l": 12, "r": 56, "t": 12, "b": 16}
    layout["xaxis"] = {**layout["xaxis"], "title": {"text": "Total ($)"}}
    layout["yaxis"] = {**layout["yaxis"], "categoryorder": "array", "categoryarray": totals.index.tolist()}
    layout["legend"] = _horizontal_legend(t)
    # Plotly stacked bars don't show a grand total automatically — annotate each bar's right edge.
    layout["annotations"] = _total_annotations(totals.items(), t)
    return _figure(traces, layout)


# 2 - Balance por Tipo de Pago
def grafica_metodo_pago_tipo(df: pd.DataFrame, dark: bool = False) -> dict | None:
    if df.empty:
        return None
    balance = df["monto"].groupby(df["metodo_pago"].fillna("Sin método")).sum().sort_values(ascending=True)
    vals = [float(v) for v in balance.tolist()]
    t = get_theme(dark)
    min_v, max_v = min(vals), max(vals)
    span = max(abs(min_v), abs(max_v), 1.0)
    x_min = min(0.0, min_v) - (span * 0.24 if min_v < 0 else 0.0)
    x_max = max(0.0, max_v) + (span * 0.20 if max_v > 0 else 0.0)

    trace = {
        "type": "bar", "orientation": "h", "x": vals, "y": balance.index.tolist(),
        "marker": {"color": [t["ingreso"] if v >= 0 else t["egreso"] for v in vals], "line": {"width": 0}},
        "text": [f"-${abs(v):,.0f}" if v < 0 else f"${v:,.0f}" for v in vals],
        "textposition": "outside", "textfont": {"family": _MONO, "size": 12, "color": t["text"]},
        "hovertemplate": "<b>%{y}</b><br>Balance: $%{x:,.2f}<extra></extra>", "cliponaxis": False,
    }
    layout = get_chart_layout(dark)
    layout["margin"] = {"l": 12, "r": 32, "t": 12, "b": 24}
    layout["xaxis"] = {**layout["xaxis"], "title": {"text": "Balance ($)"}, "range": [x_min, x_max]}
    layout["yaxis"] = {**layout["yaxis"], "automargin": True, "ticksuffix": "  "}
    layout["shapes"] = [{
        "type": "line", "x0": 0, "x1": 0, "y0": 0, "y1": 1,
        "xref": "x", "yref": "paper", "line": {"width": 1, "color": t["border"]},
    }]
    return _figure([trace], layout)


# 3 - Ingresos vs Gastos por Periodo
def grafica_ingresos_vs_egresos(df: pd.DataFrame, dark: bool = False) -> dict | None:
    if df.empty:
        return None
    ing = df[df["clasificacion"].isin(CLASIFICACION_INGRESO)].groupby("mes_año")["monto"].sum().sort_index()
    gas = _egresos(df).groupby("mes_año")["monto"].sum().abs().sort_index()
    if ing.empty and gas.empty:
        return None

    t = get_theme(dark)
    traces = [
        {
            "type": "bar", "name": label, "x": series.index.tolist(), "y": series.tolist(),
            "marker": {"color": color, "line": {"width": 0}}, "opacity": 0.92,
            "texttemplate": "$%{y:,.0f}", "textposition": "outside",
            "textfont": {"family": _MONO, "size": 11, "color": t["text"]},
            "hovertemplate": "<b>%{x}</b> · %{fullData.name}<br>$%{y:,.2f}<extra></extra>",
            "cliponaxis": False,
        }
        for label, series, color in (("Ingresos", ing, t["ingreso"]), ("Gastos", gas, t["egreso"]))
        if not series.empty
    ]
    periodos = sorted(set(ing.index.tolist()) | set(gas.index.tolist()))
    layout = get_chart_layout(dark)
    layout["barmode"] = "group"
    layout["xaxis"] = {**layout["xaxis"], "type": "category", "categoryorder": "array", "categoryarray": periodos}
    layout["yaxis"] = {**layout["yaxis"], "title": {"text": "Monto ($)"}}
    layout["legend"] = _horizontal_legend(t, x=1, xanchor="right")
    return _figure(traces, layout)


# 4 - Egresos por Categoría
def grafica_egresos_por_categoria(df: pd.DataFrame, dark: bool = False) -> dict | None:
    eg = _egresos(df)
    if eg.empty:
        return None
    por_cat = eg["monto"].groupby(eg["categoria"].fillna("Sin categoría")).sum().abs().sort_values(ascending=False)
    return _donut_chart(por_cat.index.tolist(), por_cat.tolist(), float(por_cat.sum()), "Total", 0.6, dark)


# 5 - Balance Neto Mensual
def grafica_tendencia_mensual(df: pd.DataFrame, dark: bool = False) -> dict | None:
    if df.empty:
        return None
    ing = df[df["clasificacion"].isin(CLASIFICACION_INGRESO)].groupby("mes_año")["monto"].sum()
    gas = _egresos(df).groupby("mes_año")["monto"].sum().abs()
    if ing.empty and gas.empty:
        return None

    periodos = sorted(set(ing.index.tolist()) | set(gas.index.tolist()))
    t = get_theme(dark)
    trace = {
        "type": "scatter", "x": periodos, "y": [float(ing.get(p, 0.0) - gas.get(p, 0.0)) for p in periodos],
        "mode": "lines+markers",
        "line": {"color": t["neutro"], "width": 2.8, "shape": "spline", "smoothing": 0.5},
        "marker": {"size": 9, "color": t["neutro"], "line": {"color": t["surface"], "width": 2}},
        "fill": "tozeroy", "fillcolor": "rgba(68,149,140,0.14)" if not dark else "rgba(85,179,168,0.18)",
        "name": "Balance", "hovertemplate": "<b>%{x}</b><br>Balance: $%{y:,.2f}<extra></extra>",
    }
    layout = get_chart_layout(dark)
    layout["xaxis"] = {**layout["xaxis"], "type": "category", "title": {"text": ""}}
    layout["yaxis"] = {**layout["yaxis"], "title": {"text": "Balance ($)"}}
    layout["showlegend"] = False
    layout["shapes"] = [{
        "type": "line", "x0": 0, "x1": 1, "y0": 0, "y1": 0,
        "xref": "paper", "yref": "y", "opacity": 0.9, "line": {"dash": "dash", "color": t["border"]},
    }]
    return _figure([trace], layout)


# 6 - Top Categorías de Gasto
def grafica_top_categorias(df: pd.DataFrame, dark: bool = False) -> dict | None:
    eg = _egresos(df)
    if eg.empty:
        return None
    top = eg["monto"].groupby(eg["categoria"].fillna("Sin categoría")).sum().abs().sort_values(ascending=False).head(8)
    vals = top.tolist()
    t = get_theme(dark)
    trace = {
        "type": "bar", "orientation": "h", "x": vals, "y": top.index.tolist(),
        "marker": {"color": vals, "coloraxis": "coloraxis", "line": {"width": 0}},
        "text": vals, "texttemplate": "$%{x:,.0f}", "textposition": "outside",
        "textfont": {"family": _MONO, "size": 12, "color": t["text"]},
        "hovertemplate": "<b>%{y}</b><br>$%{x:,.2f}<extra></extra>",
        "cliponaxis": False, "showlegend": False,
    }
    layout = get_chart_layout(dark)
    layout["margin"] = {"l": 12, "r": 56, "t": 12, "b": 16}
    layout["xaxis"] = {**layout["xaxis"], "title": {"text": "Total ($)"}}
    layout["yaxis"] = {**layout["yaxis"], "categoryorder": "total ascending"}
    layout["coloraxis"] = {
        "colorscale": [[0, "#F3B3A6" if not dark else "#7C332B"], [1, t["egreso"]]], "showscale": False,
    }
    return _figure([trace], layout)


# 7 - Ahorros: Saldo por Cuenta
def grafica_ahorros_barra(ahorros: pd.DataFrame, dark: bool = False) -> dict | None:
    if ahorros.empty:
        return None
    sorted_ah = ahorros.sort_values("saldo", ascending=False)
    t = get_theme(dark)
    traces = [
        {
            "type": "bar", "name": "" if pd.isna(banco) else str(banco),
            "x": sub["nombre"].tolist(), "y": sub["saldo"].tolist(),
            "marker": {"color": CHART_PALETTE[idx % len(CHART_PALETTE)], "line": {"width": 0}},
            "texttemplate": "$%{y:,.0f}", "textposition": "outside",
            "textfont": {"family": _MONO, "size": 11, "color": t["text"]},
            "hovertemplate": "<b>%{x}</b> (%{fullData.name})<br>$%{y:,.2f}<extra></extra>",
            "cliponaxis": False,
        }
        for idx, (banco, sub) in enumerate(sorted_ah.groupby("banco", sort=False, dropna=False))
    ]
    layout = get_chart_layout(dark)
    layout["barmode"] = "relative"
    layout["xaxis"] = {**layout["xaxis"], "categoryorder": "array", "categoryarray": sorted_ah["nombre"].tolist()}
    layout["yaxis"] = {**layout["yaxis"], "title": {"text": "Saldo ($)"}}
    layout["legend"] = _horizontal_legend(t, x=1, xanchor="right")
    return _figure(traces, layout)


# 8 - Ahorros: Distribución
def grafica_ahorros_donut(ahorros: pd.DataFrame, dark: bool = False) -> dict | None:
    if ahorros.empty:
        return None
    return _donut_chart(ahorros["nombre"].tolist(), ahorros["saldo"].tolist(), float(ahorros["saldo"].sum()), "Ahorros", 0.58, dark)


# ── Tecnología & IA ───────────────────────────────────────────────────────────

def _tech_categorias_ordenadas(categorias) -> list[str]:
    """Standard tech categories in their fixed order, then any custom ones alphabetically."""
    presentes = set(categorias)
    return [c for c in TECH_CATEGORIAS if c in presentes] + sorted(presentes - set(TECH_CATEGORIAS))


def grafica_tech_mensual(df_tech: pd.DataFrame, meses: list[str], dark: bool = False) -> dict | None:
    """Stacked monthly spend per tech category, with the month total labeled above each bar.

    `df_tech` comes from data.gastos_tech(); `meses` is the full list of YYYY-MM periods to
    show (months with no spend still appear as an empty slot so gaps are visible).
    """
    sub = df_tech[df_tech["mes_año"].isin(meses)]
    if sub.empty:
        return None
    t = get_theme(dark)
    pivot = (
        sub.groupby(["mes_año", "categoria"])["gasto"].sum().unstack(fill_value=0.0).reindex(meses, fill_value=0.0)
    )
    x_vals = pivot.index.tolist()
    traces = [
        {
            "type": "bar", "x": x_vals, "y": pivot[cat].tolist(), "name": cat,
            # 2px surface-colored outline = visual gap between stacked segments
            "marker": {"color": color_categoria_tech(cat, dark), "line": {"width": 2, "color": t["surface"]}},
            "hovertemplate": f"<b>%{{x}}</b> · {cat}<br>$%{{y:,.2f}}<extra></extra>",
        }
        for cat in _tech_categorias_ordenadas(pivot.columns)
    ]
    layout = get_chart_layout(dark)
    layout["xaxis"] = {**layout["xaxis"], "type": "category"}
    layout["yaxis"] = {**layout["yaxis"], "tickprefix": "$", "rangemode": "tozero"}
    layout["legend"] = _horizontal_legend(t, traceorder="normal")
    layout["margin"] = {"l": 12, "r": 16, "t": 40, "b": 16}
    layout["barmode"] = "stack"
    layout["bargap"] = 0.35
    layout["barcornerradius"] = 4
    layout["annotations"] = _total_annotations(pivot.sum(axis=1).items(), t, vertical=True)
    return _figure(traces, layout)


def grafica_tech_proveedores(df_tech: pd.DataFrame, dark: bool = False, top_n: int = 12) -> dict | None:
    """Horizontal bars: spend per provider in the period, colored by tech category."""
    if df_tech.empty:
        return None
    t = get_theme(dark)
    por_prov = df_tech.groupby(["proveedor", "categoria"])["gasto"].sum().reset_index()
    totales = por_prov.groupby("proveedor")["gasto"].sum().sort_values(ascending=False)
    if len(totales) > top_n:
        # Long tail folds into a single "Otros" bar instead of inventing more colors.
        keep = set(totales.index[: top_n - 1])
        por_prov.loc[~por_prov["proveedor"].isin(keep), "proveedor"] = "Otros"
        por_prov = por_prov.groupby(["proveedor", "categoria"])["gasto"].sum().reset_index()
        totales = por_prov.groupby("proveedor")["gasto"].sum().sort_values(ascending=False)
    orden = totales.index.tolist()[::-1]  # Plotly draws bottom→top: largest on top

    traces = [
        {
            "type": "bar", "orientation": "h", "name": cat,
            "x": d["gasto"].tolist(), "y": d["proveedor"].tolist(),
            "marker": {"color": color_categoria_tech(cat, dark), "line": {"width": 2, "color": t["surface"]}},
            "hovertemplate": f"<b>%{{y}}</b> · {cat}<br>$%{{x:,.2f}}<extra></extra>",
        }
        for cat in _tech_categorias_ordenadas(por_prov["categoria"].unique())
        for d in (por_prov[por_prov["categoria"] == cat],)
    ]
    layout = get_chart_layout(dark)
    layout["yaxis"] = {**layout["yaxis"], "categoryorder": "array", "categoryarray": orden}
    layout["xaxis"] = {**layout["xaxis"], "tickprefix": "$"}
    layout["legend"] = _horizontal_legend(t, traceorder="normal")
    layout["margin"] = {"l": 12, "r": 64, "t": 40, "b": 16}
    layout["barmode"] = "stack"
    layout["bargap"] = 0.3
    layout["barcornerradius"] = 4
    layout["annotations"] = _total_annotations(totales.items(), t)
    return _figure(traces, layout)
