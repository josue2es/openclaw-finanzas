import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from config import (
    CHART_PALETTE,
    CLASIFICACION_EGRESO,
    CLASIFICACION_INGRESO,
    get_chart_layout,
    get_chart_layout_pie,
    get_theme,
)

PLOTLY_CONFIG = {"displayModeBar": False, "responsive": True}


def _to_nicegui_figure(fig: go.Figure) -> dict:
    d = fig.to_dict()
    d["config"] = PLOTLY_CONFIG
    return d


def _egresos(df: pd.DataFrame) -> pd.DataFrame:
    # Both filters are required: "Ajuste de Gastos" rows are in CLASIFICACION_EGRESO
    # but can carry positive amounts (reversals). monto < 0 keeps only actual outflows.
    return df[(df["clasificacion"].isin(CLASIFICACION_EGRESO)) & (df["monto"] < 0)]


# 1 - Egresos por Tipo de Pago y Categoría
def grafica_metodo_pago(df: pd.DataFrame, dark: bool = False) -> dict | None:
    egresos = _egresos(df).copy()
    if egresos.empty:
        return None
    egresos["monto"] = egresos["monto"].abs()
    egresos["categoria"] = egresos["categoria"].fillna("Sin categoría")
    egresos["metodo_pago"] = egresos["metodo_pago"].fillna("Sin método")

    # Sort ascending so that Plotly (bottom-to-top) renders the largest bar at the top
    totals = egresos.groupby("metodo_pago")["monto"].sum().sort_values(ascending=True)
    orden = totals.index.tolist()
    t = get_theme(dark)

    fig = px.bar(
        egresos,
        x="monto",
        y="metodo_pago",
        color="categoria",
        orientation="h",
        barmode="stack",
        labels={"monto": "Total ($)", "metodo_pago": "", "categoria": "Categoría"},
        category_orders={"metodo_pago": orden},
        color_discrete_sequence=CHART_PALETTE,
    )
    layout = get_chart_layout(dark)
    layout["margin"] = dict(l=12, r=56, t=12, b=16)
    layout["legend"] = dict(
        orientation="h",
        yanchor="bottom",
        y=1.02,
        xanchor="left",
        x=0,
        bgcolor="rgba(0,0,0,0)",
        font=dict(size=11, color=t["muted"]),
        title_text="",
    )
    fig.update_layout(**layout)
    fig.update_traces(
        marker_line_width=0,
        hovertemplate="<b>%{y}</b> · %{fullData.name}<br>$%{x:,.2f}<extra></extra>",
    )
    # Plotly stacked bars don't show a grand total automatically — add one annotation
    # per bar at its right edge so the reader sees the full spend per payment method.
    for metodo, total in totals.items():
        fig.add_annotation(
            x=total,
            y=metodo,
            text=f"${total:,.0f}",
            xanchor="left",
            showarrow=False,
            font=dict(family="Inconsolata, monospace", size=12, color=t["text"]),
            xshift=6,
        )
    return _to_nicegui_figure(fig)


# 2 - Balance por Tipo de Pago
def grafica_metodo_pago_tipo(df: pd.DataFrame, dark: bool = False) -> dict | None:
    if df.empty:
        return None
    tmp = df.copy()
    tmp["metodo_pago"] = tmp["metodo_pago"].fillna("Sin método")
    balance = tmp.groupby("metodo_pago")["monto"].sum().reset_index()
    balance = balance.sort_values("monto", ascending=True)
    t = get_theme(dark)
    colors = [t["ingreso"] if v >= 0 else t["egreso"] for v in balance["monto"]]

    def _fmt(v: float) -> str:
        return f"-${abs(v):,.0f}" if v < 0 else f"${v:,.0f}"

    min_v = float(balance["monto"].min())
    max_v = float(balance["monto"].max())
    span = max(abs(min_v), abs(max_v), 1.0)
    x_min = min(0.0, min_v) - (span * 0.24 if min_v < 0 else 0.0)
    x_max = max(0.0, max_v) + (span * 0.20 if max_v > 0 else 0.0)

    fig = go.Figure(
        go.Bar(
            x=balance["monto"],
            y=balance["metodo_pago"],
            orientation="h",
            marker_color=colors,
            marker_line_width=0,
            text=balance["monto"].apply(_fmt),
            textposition="outside",
            textfont=dict(family="Inconsolata, monospace", size=12, color=t["text"]),
            hovertemplate="<b>%{y}</b><br>Balance: $%{x:,.2f}<extra></extra>",
            cliponaxis=False,
        )
    )
    layout = get_chart_layout(dark)
    layout["margin"] = dict(l=12, r=32, t=12, b=24)
    layout["xaxis"] = dict(
        **layout["xaxis"],
        range=[x_min, x_max],
    )
    layout["yaxis"] = dict(
        **layout["yaxis"],
        automargin=True,
        ticksuffix="  ",
    )
    fig.update_layout(xaxis_title="Balance ($)", **layout)
    fig.add_vline(x=0, line_width=1, line_color=t["border"])
    return _to_nicegui_figure(fig)


# 3 - Ingresos vs Gastos por Periodo
def grafica_ingresos_vs_egresos(df: pd.DataFrame, dark: bool = False) -> dict | None:
    if df.empty:
        return None
    ing = df[df["clasificacion"].isin(CLASIFICACION_INGRESO)].groupby("mes_año")["monto"].sum().reset_index()
    ing["tipo"] = "Ingresos"
    gas = _egresos(df).groupby("mes_año")["monto"].sum().abs().reset_index()
    gas["tipo"] = "Gastos"
    resumen = pd.concat([ing, gas], ignore_index=True)
    if resumen.empty:
        return None

    resumen = resumen.sort_values("mes_año")
    t = get_theme(dark)
    fig = px.bar(
        resumen,
        x="mes_año",
        y="monto",
        color="tipo",
        barmode="group",
        color_discrete_map={"Ingresos": t["ingreso"], "Gastos": t["egreso"]},
        labels={"monto": "Monto ($)", "mes_año": "", "tipo": ""},
    )
    layout = get_chart_layout(dark)
    layout["xaxis"] = dict(**layout["xaxis"], type="category")
    layout["legend"] = dict(
        orientation="h",
        yanchor="bottom",
        y=1.02,
        xanchor="right",
        x=1,
        bgcolor="rgba(0,0,0,0)",
        font=dict(size=11, color=t["muted"]),
        title_text="",
    )
    fig.update_layout(**layout)
    fig.update_traces(
        marker_line_width=0,
        opacity=0.92,
        texttemplate="$%{y:,.0f}",
        textposition="outside",
        textfont=dict(family="Inconsolata, monospace", size=11, color=t["text"]),
        hovertemplate="<b>%{x}</b> · %{fullData.name}<br>$%{y:,.2f}<extra></extra>",
        cliponaxis=False,
    )
    return _to_nicegui_figure(fig)


# 4 - Egresos por Categoría
def grafica_egresos_por_categoria(df: pd.DataFrame, dark: bool = False) -> dict | None:
    eg = _egresos(df).copy()
    if eg.empty:
        return None
    eg["categoria"] = eg["categoria"].fillna("Sin categoría")
    por_cat = eg.groupby("categoria")["monto"].sum().abs().sort_values(ascending=False).reset_index()
    total = float(por_cat["monto"].sum())
    t = get_theme(dark)

    fig = px.pie(
        por_cat,
        values="monto",
        names="categoria",
        hole=0.6,
        color_discrete_sequence=CHART_PALETTE,
    )
    fig.update_traces(
        textposition="outside",
        textinfo="percent+label",
        textfont=dict(size=11, color=t["text"]),
        hovertemplate="<b>%{label}</b><br>$%{value:,.2f} (%{percent})<extra></extra>",
    )
    layout = get_chart_layout_pie(dark)
    layout["showlegend"] = False
    layout["annotations"] = [
        dict(
            text=f"<span style='font-size:11px;color:{t['muted']}'>Total</span><br>"
                 f"<b style='font-family:Inconsolata,monospace;font-size:16px;color:{t['text']}'>${total:,.0f}</b>",
            x=0.5,
            y=0.5,
            showarrow=False,
        )
    ]
    fig.update_layout(**layout)
    return _to_nicegui_figure(fig)


# 5 - Balance Neto Mensual
def grafica_tendencia_mensual(df: pd.DataFrame, dark: bool = False) -> dict | None:
    if df.empty:
        return None
    ing = df[df["clasificacion"].isin(CLASIFICACION_INGRESO)].groupby("mes_año")["monto"].sum().rename("ingreso")
    gas = _egresos(df).groupby("mes_año")["monto"].sum().abs().rename("egreso")
    mensual = pd.concat([ing, gas], axis=1).fillna(0).reset_index()
    if mensual.empty:
        return None

    mensual["balance"] = mensual["ingreso"] - mensual["egreso"]
    mensual = mensual.sort_values("mes_año")
    t = get_theme(dark)

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=mensual["mes_año"],
            y=mensual["balance"],
            mode="lines+markers",
            line=dict(color=t["neutro"], width=2.8, shape="spline", smoothing=0.5),
            marker=dict(size=9, color=t["neutro"], line=dict(color=t["surface"], width=2)),
            fill="tozeroy",
            fillcolor="rgba(68,149,140,0.14)" if not dark else "rgba(85,179,168,0.18)",
            name="Balance",
            hovertemplate="<b>%{x}</b><br>Balance: $%{y:,.2f}<extra></extra>",
        )
    )
    fig.add_hline(y=0, line_dash="dash", line_color=t["border"], opacity=0.9)
    layout = get_chart_layout(dark)
    layout["xaxis"] = dict(**layout["xaxis"], type="category")
    fig.update_layout(
        xaxis_title="",
        yaxis_title="Balance ($)",
        showlegend=False,
        **layout,
    )
    return _to_nicegui_figure(fig)


# 6 - Top Categorías de Gasto
def grafica_top_categorias(df: pd.DataFrame, dark: bool = False) -> dict | None:
    eg = _egresos(df).copy()
    if eg.empty:
        return None
    eg["categoria"] = eg["categoria"].fillna("Sin categoría")
    top = (
        eg.groupby("categoria")["monto"]
        .sum()
        .abs()
        .sort_values(ascending=False)
        .head(8)
        .reset_index()
    )
    t = get_theme(dark)

    fig = px.bar(
        top,
        x="monto",
        y="categoria",
        orientation="h",
        labels={"monto": "Total ($)", "categoria": ""},
        color="monto",
        color_continuous_scale=[[0, "#F3B3A6" if not dark else "#7C332B"], [1, t["egreso"]]],
    )
    layout = get_chart_layout(dark)
    layout["margin"] = dict(l=12, r=56, t=12, b=16)
    layout["yaxis"] = dict(
        categoryorder="total ascending",
        gridcolor=t["grid"],
        linecolor=t["border"],
        tickfont=dict(color=t["muted"], size=11),
    )
    fig.update_layout(**layout, coloraxis_showscale=False)
    fig.update_traces(
        marker_line_width=0,
        text=top["monto"],
        texttemplate="$%{x:,.0f}",
        textposition="outside",
        textfont=dict(family="Inconsolata, monospace", size=12, color=t["text"]),
        hovertemplate="<b>%{y}</b><br>$%{x:,.2f}<extra></extra>",
        cliponaxis=False,
    )
    return _to_nicegui_figure(fig)


# 7 - Ahorros: Saldo por Cuenta
def grafica_ahorros_barra(ahorros: pd.DataFrame, dark: bool = False) -> dict | None:
    if ahorros.empty:
        return None
    t = get_theme(dark)
    fig = px.bar(
        ahorros.sort_values("saldo", ascending=False),
        x="nombre",
        y="saldo",
        color="banco",
        labels={"saldo": "Saldo ($)", "nombre": "", "banco": "Banco"},
        color_discrete_sequence=CHART_PALETTE,
    )
    layout = get_chart_layout(dark)
    layout["legend"] = dict(
        orientation="h",
        yanchor="bottom",
        y=1.02,
        xanchor="right",
        x=1,
        bgcolor="rgba(0,0,0,0)",
        font=dict(size=11, color=t["muted"]),
        title_text="",
    )
    fig.update_layout(**layout)
    fig.update_traces(
        marker_line_width=0,
        texttemplate="$%{y:,.0f}",
        textposition="outside",
        textfont=dict(family="Inconsolata, monospace", size=11, color=t["text"]),
        hovertemplate="<b>%{x}</b> (%{fullData.name})<br>$%{y:,.2f}<extra></extra>",
        cliponaxis=False,
    )
    return _to_nicegui_figure(fig)


# 8 - Ahorros: Distribución
def grafica_ahorros_donut(ahorros: pd.DataFrame, dark: bool = False) -> dict | None:
    if ahorros.empty:
        return None
    total = float(ahorros["saldo"].sum())
    t = get_theme(dark)
    fig = px.pie(
        ahorros,
        values="saldo",
        names="nombre",
        hole=0.58,
        color_discrete_sequence=CHART_PALETTE,
    )
    fig.update_traces(
        textposition="outside",
        textinfo="percent+label",
        textfont=dict(size=11, color=t["text"]),
        hovertemplate="<b>%{label}</b><br>$%{value:,.2f} (%{percent})<extra></extra>",
    )
    layout = get_chart_layout_pie(dark)
    layout["showlegend"] = False
    layout["annotations"] = [
        dict(
            text=f"<span style='font-size:11px;color:{t['muted']}'>Ahorros</span><br>"
                 f"<b style='font-family:Inconsolata,monospace;font-size:16px;color:{t['text']}'>${total:,.0f}</b>",
            x=0.5,
            y=0.5,
            showarrow=False,
        )
    ]
    fig.update_layout(**layout)
    return _to_nicegui_figure(fig)


# ── Tecnología & IA ───────────────────────────────────────────────────────────

def _tech_categorias_ordenadas(categorias) -> list[str]:
    """Standard tech categories in their fixed order, then any custom ones alphabetically."""
    from tecnologia import TECH_CATEGORIAS

    presentes = set(categorias)
    return [c for c in TECH_CATEGORIAS if c in presentes] + sorted(presentes - set(TECH_CATEGORIAS))


def grafica_tech_mensual(df_tech: pd.DataFrame, meses: list[str], dark: bool = False) -> dict | None:
    """Stacked monthly spend per tech category, with the month total labeled above each bar.

    `df_tech` comes from data.gastos_tech(); `meses` is the full list of YYYY-MM periods to
    show (months with no spend still appear as an empty slot so gaps are visible).
    """
    from tecnologia import color_categoria_tech

    sub = df_tech[df_tech["mes_año"].isin(meses)]
    if sub.empty:
        return None
    t = get_theme(dark)
    pivot = (
        sub.groupby(["mes_año", "categoria"])["gasto"].sum().unstack(fill_value=0.0).reindex(meses, fill_value=0.0)
    )
    fig = go.Figure()
    for cat in _tech_categorias_ordenadas(pivot.columns):
        fig.add_trace(
            go.Bar(
                x=pivot.index,
                y=pivot[cat],
                name=cat,
                marker_color=color_categoria_tech(cat, dark),
                # 2px surface-colored outline = visual gap between stacked segments
                marker_line=dict(width=2, color=t["surface"]),
                hovertemplate="<b>%{x}</b> · " + cat + "<br>$%{y:,.2f}<extra></extra>",
            )
        )
    totals = pivot.sum(axis=1)
    for mes, total in totals.items():
        if total > 0:
            fig.add_annotation(
                x=mes, y=total, text=f"${total:,.0f}", yanchor="bottom", showarrow=False, yshift=2,
                font=dict(family="Inconsolata, monospace", size=11, color=t["text"]),
            )
    layout = get_chart_layout(dark)
    layout["xaxis"] = dict(**layout["xaxis"], type="category")
    layout["yaxis"] = dict(**layout["yaxis"], tickprefix="$", rangemode="tozero")
    layout["legend"] = dict(
        orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0,
        bgcolor="rgba(0,0,0,0)", font=dict(size=11, color=t["muted"]), title_text="",
        traceorder="normal",  # same order as the fixed category palette
    )
    layout["margin"] = dict(l=12, r=16, t=40, b=16)
    fig.update_layout(**layout, barmode="stack", bargap=0.35, barcornerradius=4)
    return _to_nicegui_figure(fig)


def grafica_tech_proveedores(df_tech: pd.DataFrame, dark: bool = False, top_n: int = 12) -> dict | None:
    """Horizontal bars: spend per provider in the period, colored by tech category."""
    from tecnologia import color_categoria_tech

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

    fig = go.Figure()
    for cat in _tech_categorias_ordenadas(por_prov["categoria"].unique()):
        d = por_prov[por_prov["categoria"] == cat]
        fig.add_trace(
            go.Bar(
                x=d["gasto"], y=d["proveedor"], name=cat, orientation="h",
                marker_color=color_categoria_tech(cat, dark),
                marker_line=dict(width=2, color=t["surface"]),
                hovertemplate="<b>%{y}</b> · " + cat + "<br>$%{x:,.2f}<extra></extra>",
            )
        )
    for prov, total in totales.items():
        fig.add_annotation(
            x=total, y=prov, text=f"${total:,.0f}", xanchor="left", showarrow=False, xshift=6,
            font=dict(family="Inconsolata, monospace", size=12, color=t["text"]),
        )
    layout = get_chart_layout(dark)
    layout["yaxis"] = dict(**layout["yaxis"], categoryorder="array", categoryarray=orden)
    layout["xaxis"] = dict(**layout["xaxis"], tickprefix="$")
    layout["legend"] = dict(
        orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0,
        bgcolor="rgba(0,0,0,0)", font=dict(size=11, color=t["muted"]), title_text="",
        traceorder="normal",  # same order as the fixed category palette
    )
    layout["margin"] = dict(l=12, r=64, t=40, b=16)
    fig.update_layout(**layout, barmode="stack", bargap=0.3, barcornerradius=4)
    return _to_nicegui_figure(fig)

