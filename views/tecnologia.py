from typing import Callable

import pandas as pd
from nicegui import ui

from charts import grafica_tech_mensual, grafica_tech_proveedores
from config import CLASIFICACION_EGRESO
from data import (
    actualizar_categorias_lote,
    aplicar_filtros,
    cargar_catalogos,
    gastos_tech,
    sugerencias_tech,
)
from tecnologia import (
    CAT_HOSTING,
    CAT_IA_API,
    CAT_IA_SUSCRIPCIONES,
    CAT_SOFTWARE,
    CAT_TTS,
    CAT_VOZ,
    TECH_CATEGORIAS,
    TECH_GRUPO,
    color_categoria_tech,
)
from ui_components import chart_card, empty_state, esc, format_currency, kpi_card

_MESES_TENDENCIA = 12
_MESES_TABLA = 6


def _meses_hasta(ref: str, n: int) -> list[str]:
    """The n YYYY-MM periods ending at `ref` (inclusive), oldest first."""
    return [str(p) for p in pd.period_range(end=pd.Period(ref, freq="M"), periods=n, freq="M")]


def _gasto(df_tech: pd.DataFrame, *categorias: str) -> float:
    return float(df_tech[df_tech["categoria"].isin(categorias)]["gasto"].sum()) if not df_tech.empty else 0.0


def resumen_tech_periodo(df: pd.DataFrame) -> dict:
    """Totals used both by this tab and by the compact strip in Resumen."""
    tech = gastos_tech(df)
    total = float(tech["gasto"].sum()) if not tech.empty else 0.0
    egresos = df[(df["clasificacion"].isin(CLASIFICACION_EGRESO)) & (df["monto"] < 0)] if not df.empty else df
    total_gastos = float(egresos["monto"].abs().sum()) if not egresos.empty else 0.0
    por_cat = tech.groupby("categoria")["gasto"].sum().to_dict() if not tech.empty else {}
    return {
        "tech": tech,
        "total": total,
        "share": (total / total_gastos * 100.0) if total_gastos > 0 else None,
        "por_categoria": por_cat,
    }


def render_tecnologia(
    df: pd.DataFrame,
    df_todas: pd.DataFrame,
    periodos: list[str],
    quien: str,
    on_data_changed: Callable[[], None],
    dark: bool = False,
):
    """Tecnología & IA tab: AI subscriptions/API, hosting, voice & TTS spend by month and provider."""
    categorias_activas, _ = cargar_catalogos(solo_activos=True)
    cats_tech = categorias_activas[categorias_activas["grupo"] == TECH_GRUPO]
    if cats_tech.empty:
        empty_state(
            "memory",
            "Aún no hay categorías de Tecnología & IA",
            f"Crea categorías en Catálogos y asígnales el grupo '{TECH_GRUPO}' "
            f"(sugeridas: {', '.join(TECH_CATEGORIAS)}).",
        )
        return

    res = resumen_tech_periodo(df)
    tech = res["tech"]

    # Time series ignore the month selector (they need history) but honor the Persona filter.
    df_persona = aplicar_filtros(df_todas, [], quien, "Todos")
    tech_hist = gastos_tech(df_persona)
    todos_periodos = sorted(df_todas["mes_año"].dropna().unique())
    ref = max(periodos) if periodos else (todos_periodos[-1] if todos_periodos else None)

    # ── Delta vs previous month (only meaningful when exactly one month is selected) ──
    delta_total = None
    delta_label = "vs. mes anterior"
    if len(periodos) == 1 and not tech_hist.empty:
        prev = str(pd.Period(periodos[0], freq="M") - 1)
        prev_total = float(tech_hist[tech_hist["mes_año"] == prev]["gasto"].sum())
        delta_total = round(res["total"] - prev_total, 2)
        delta_label = f"vs. {prev}"

    # ── KPI cards ────────────────────────────────────────────────────────────
    ia_sub = _gasto(tech, CAT_IA_SUSCRIPCIONES)
    ia_api = _gasto(tech, CAT_IA_API)
    hosting = _gasto(tech, CAT_HOSTING)
    software = _gasto(tech, CAT_SOFTWARE)
    voz = _gasto(tech, CAT_VOZ)
    tts = _gasto(tech, CAT_TTS)

    share_txt = f"{res['share']:.1f}% de tus gastos del periodo" if res["share"] is not None else "Sin gastos"
    with ui.element("div").classes("grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4 w-full"):
        kpi_card(
            title="Total Tecnología & IA",
            value=format_currency(res["total"]),
            icon="memory",
            accent="teal",
            delta=delta_total,
            inverse_delta=True,
            delta_label=delta_label,
            subtitle=share_txt,
        )
        kpi_card(
            title="Inteligencia Artificial",
            value=format_currency(ia_sub + ia_api),
            icon="psychology",
            accent="gold",
            subtitle=f"Suscripciones {format_currency(ia_sub)} · API {format_currency(ia_api)}",
        )
        kpi_card(
            title="Hosting & Software",
            value=format_currency(hosting + software),
            icon="dns",
            accent="neutral",
            subtitle=f"Hosting {format_currency(hosting)} · Software {format_currency(software)}",
        )
        kpi_card(
            title="Voz & TTS",
            value=format_currency(voz + tts),
            icon="record_voice_over",
            accent="neutral",
            subtitle=f"Voz {format_currency(voz)} · TTS {format_currency(tts)}",
        )
    if res["share"] is not None and delta_total is not None:
        ui.label(share_txt).classes("text-xs mt-2 px-1").style("color: var(--lm-muted);")

    # ── Charts ───────────────────────────────────────────────────────────────
    with ui.element("div").classes("grid grid-cols-1 lg:grid-cols-2 gap-5 w-full mt-5"):
        with ui.element("div").classes("lg:col-span-2"):
            chart_card(
                title=f"Gasto mensual en Tecnología & IA (últimos {_MESES_TENDENCIA} meses)",
                subtitle=f"Por categoría, hasta {ref}" if ref else "Por categoría",
                figure=grafica_tech_mensual(tech_hist, _meses_hasta(ref, _MESES_TENDENCIA), dark=dark)
                if ref
                else None,
                empty_text="Sin gastos de tecnología en los últimos meses",
            )
        chart_card(
            title="Gasto por proveedor",
            subtitle="Periodo seleccionado, coloreado por categoría",
            figure=grafica_tech_proveedores(tech, dark=dark),
            empty_text="Sin gastos de tecnología en este periodo",
        )
        _render_movimientos(tech)

    # ── Provider × month table ───────────────────────────────────────────────
    if ref:
        _render_tabla_mensual(tech_hist, _meses_hasta(ref, _MESES_TABLA), dark)

    # ── Suggestions to reclassify history ────────────────────────────────────
    _render_sugerencias(df_todas, categorias_activas, on_data_changed)


def _render_movimientos(tech: pd.DataFrame):
    """Compact list of the period's tech transactions (newest first)."""
    with ui.element("div").classes("lm-card p-5 flex flex-col gap-2 w-full"):
        with ui.column().classes("gap-0.5 mb-1"):
            ui.label("Movimientos del periodo").classes("text-sm font-bold tracking-tight")
            ui.label(f"{len(tech):,} pagos de tecnología").classes("text-xs").style("color: var(--lm-muted);")
        if tech.empty:
            ui.label("Sin pagos en este periodo.").classes("text-xs py-6 text-center w-full").style(
                "color: var(--lm-muted);"
            )
            return
        with ui.column().classes("w-full gap-0 overflow-y-auto").style("max-height: 340px;"):
            for r in tech.sort_values(["fecha", "id"], ascending=[False, False]).to_dict("records"):
                fecha = r["fecha"].strftime("%Y-%m-%d") if pd.notna(r["fecha"]) else ""
                with ui.row().classes("w-full items-center justify-between gap-3 py-2 no-wrap").style(
                    "border-bottom: 1px solid var(--lm-border);"
                ):
                    with ui.column().classes("gap-0 min-w-0"):
                        ui.label(str(r["proveedor"])).classes("text-sm font-semibold truncate")
                        ui.label(f"{fecha} · {r['categoria']}").classes("text-xs truncate").style(
                            "color: var(--lm-muted);"
                        ).tooltip(str(r["descripcion"] or ""))
                    ui.label(f"-{format_currency(float(r['gasto']))}").classes(
                        "lm-mono text-sm font-bold shrink-0"
                    ).style("color: var(--lm-expense);")


def _render_tabla_mensual(tech_hist: pd.DataFrame, meses: list[str], dark: bool):
    """Pivot: one row per provider, one column per month — what each provider costs every month."""
    sub = tech_hist[tech_hist["mes_año"].isin(meses)] if not tech_hist.empty else tech_hist
    with ui.element("div").classes("lm-card w-full mt-5 overflow-hidden"):
        with ui.column().classes("gap-0.5 px-5 pt-5 pb-3"):
            ui.label("Pago mensual por proveedor").classes("text-sm font-bold tracking-tight")
            ui.label(
                f"Últimos {len(meses)} meses ({meses[0]} a {meses[-1]}) · respeta el filtro de Persona"
            ).classes("text-xs").style("color: var(--lm-muted);")
        if sub.empty:
            ui.label("Sin pagos de tecnología en estos meses.").classes("text-xs px-5 pb-6").style(
                "color: var(--lm-muted);"
            )
            return

        # A provider's category = where most of its spend went (a provider can have both
        # API usage and a subscription, e.g. OpenAI).
        cat_principal = (
            sub.groupby(["proveedor", "categoria"])["gasto"].sum().reset_index()
            .sort_values("gasto", ascending=False).drop_duplicates("proveedor")
            .set_index("proveedor")["categoria"]
        )
        pivot = sub.pivot_table(index="proveedor", columns="mes_año", values="gasto", aggfunc="sum", fill_value=0.0)
        pivot = pivot.reindex(columns=meses, fill_value=0.0)
        pivot["total"] = pivot[meses].sum(axis=1)
        pivot = pivot.sort_values("total", ascending=False)

        rows = []
        for prov, r in zip(pivot.index.tolist(), pivot.to_dict("records")):
            cat = cat_principal.get(prov, "")
            total_val = float(r["total"])
            row = {
                "proveedor": prov,
                "categoria": cat,
                "color": color_categoria_tech(cat, dark),
                "total": round(total_val, 2),
                "total_fmt": format_currency(total_val),
                "promedio_fmt": format_currency(total_val / len(meses)),
            }
            for m in meses:
                v = float(r[m])
                row[m] = format_currency(v) if v > 0 else "—"
            rows.append(row)

        totales = {"proveedor": "Total", "categoria": "", "color": "transparent"}
        for m in meses:
            v = float(pivot[m].sum())
            totales[m] = format_currency(v) if v > 0 else "—"
        totales["total_fmt"] = format_currency(float(pivot["total"].sum()))
        totales["promedio_fmt"] = format_currency(float(pivot["total"].sum()) / len(meses))
        rows.append(totales)

        columns = [
            {"name": "proveedor", "label": "Proveedor", "field": "proveedor", "align": "left"},
            {"name": "categoria", "label": "Categoría", "field": "categoria", "align": "left"},
            *[{"name": m, "label": m, "field": m, "align": "right"} for m in meses],
            {"name": "promedio", "label": "Promedio", "field": "promedio_fmt", "align": "right"},
            {"name": "total", "label": "Total", "field": "total_fmt", "align": "right"},
        ]
        table = ui.table(columns=columns, rows=rows, row_key="proveedor", pagination=0).classes(
            "lm-table w-full"
        ).props("flat dense hide-bottom")
        table.add_slot(
            "body",
            """
            <q-tr :props="props" :style="props.row.proveedor === 'Total'
                    ? 'font-weight: 700; background: var(--lm-surface-subtle);' : ''">
                <q-td v-for="col in props.cols" :key="col.name" :props="props">
                    <template v-if="col.name === 'categoria'">
                        <span v-if="col.value" class="inline-flex items-center gap-1.5 text-xs"
                              style="color: var(--lm-text-secondary);">
                            <span :style="'width:8px;height:8px;border-radius:9999px;display:inline-block;background:'
                                          + props.row.color"></span>
                            {{ col.value }}
                        </span>
                    </template>
                    <template v-else-if="col.name === 'proveedor'">
                        <span class="font-semibold">{{ col.value }}</span>
                    </template>
                    <template v-else>
                        <span class="lm-mono"
                              :style="col.value === '—' ? 'color: var(--lm-muted);' : ''">{{ col.value }}</span>
                    </template>
                </q-td>
            </q-tr>
            """,
        )


def _render_sugerencias(df_todas: pd.DataFrame, categorias_activas: pd.DataFrame, on_data_changed):
    """Detect historical expenses from known tech providers that sit in other categories."""
    sug = sugerencias_tech(df_todas, categorias_activas)
    if sug.empty:
        return

    rows = [
        {
            "id": int(r["id"]),
            "fecha": r["fecha"].strftime("%Y-%m-%d") if pd.notna(r["fecha"]) else "",
            "descripcion": str(r["descripcion"] or ""),
            "actual": str(r["categoria"]) if pd.notna(r["categoria"]) else "Sin categoría",
            "sugerida": str(r["sugerida"]),
            "sugerida_id": int(r["sugerida_id"]),
            "proveedor": str(r["proveedor"]),
            "monto_fmt": format_currency(float(r["monto"]), signed=True),
        }
        for r in sug.to_dict("records")
    ]

    with ui.element("div").classes("lm-card w-full mt-5 overflow-hidden"):
        with ui.row().classes("w-full items-center justify-between gap-3 px-5 pt-5 pb-3 flex-wrap"):
            with ui.row().classes("items-center gap-3 no-wrap"):
                with ui.element("div").classes(
                    "w-9 h-9 rounded-xl flex items-center justify-center shrink-0"
                ).style("background: var(--lm-gold-soft); color: #C28700;"):
                    ui.icon("auto_fix_high", size="19px")
                with ui.column().classes("gap-0"):
                    ui.label(f"Sugerencias de reclasificación ({len(rows)})").classes(
                        "text-sm font-bold tracking-tight"
                    )
                    ui.label(
                        "Pagos de proveedores tecnológicos conocidos que están en otra categoría (todo el historial)."
                    ).classes("text-xs").style("color: var(--lm-muted);")

            with ui.row().classes("items-center gap-2"):
                apply_sel_btn = ui.button("Aplicar seleccionadas", icon="done").props(
                    "outline no-caps color=primary"
                ).classes("rounded-xl px-3.5 text-xs font-semibold")
                apply_sel_btn.set_visibility(False)
                apply_all_btn = ui.button(f"Aplicar todas ({len(rows)})", icon="done_all").props(
                    "unelevated no-caps color=primary"
                ).classes("rounded-xl px-3.5 text-xs font-semibold")

        table = ui.table(
            columns=[
                {"name": "fecha", "label": "Fecha", "field": "fecha", "align": "left", "sortable": True},
                {"name": "descripcion", "label": "Descripción", "field": "descripcion", "align": "left"},
                {"name": "proveedor", "label": "Proveedor", "field": "proveedor", "align": "left", "sortable": True},
                {"name": "actual", "label": "Categoría actual", "field": "actual", "align": "left"},
                {"name": "sugerida", "label": "Sugerida", "field": "sugerida", "align": "left", "sortable": True},
                {"name": "monto", "label": "Monto", "field": "monto_fmt", "align": "right"},
            ],
            rows=rows,
            row_key="id",
            selection="multiple",
            pagination={"rowsPerPage": 10, "sortBy": "fecha", "descending": True},
        ).classes("lm-table w-full")
        table.add_slot(
            "body-cell-descripcion",
            """
            <q-td :props="props">
                <div class="max-w-[260px] truncate" :title="props.value">{{ props.value }}</div>
            </q-td>
            """,
        )
        table.add_slot(
            "body-cell-sugerida",
            """
            <q-td :props="props"><span class="lm-pill lm-pill-teal">→ {{ props.value }}</span></q-td>
            """,
        )
        table.add_slot(
            "body-cell-monto",
            """
            <q-td :props="props" class="text-right">
                <span class="lm-mono font-bold" style="color: var(--lm-expense);">{{ props.value }}</span>
            </q-td>
            """,
        )

        def aplicar(seleccion: list[dict]):
            if not seleccion:
                return
            actualizar_categorias_lote([(int(r["id"]), int(r["sugerida_id"])) for r in seleccion])
            ui.notify(f"{len(seleccion)} transacción(es) reclasificada(s).", type="positive")
            on_data_changed()

        def on_select(_=None):
            n = len(table.selected or [])
            apply_sel_btn.set_visibility(n > 0)
            apply_sel_btn.text = f"Aplicar seleccionadas ({n})"

        table.on("selection", on_select)
        apply_sel_btn.on_click(lambda: aplicar(list(table.selected or [])))
        apply_all_btn.on_click(lambda: aplicar(rows))


def render_tech_strip(df: pd.DataFrame, dark: bool = False, on_navigate: Callable[[str], None] | None = None):
    """Compact Tecnología & IA summary for the Resumen tab (hidden when there is no tech spend)."""
    res = resumen_tech_periodo(df)
    if res["total"] <= 0:
        return
    por_cat = res["por_categoria"]
    orden = [c for c in TECH_CATEGORIAS if c in por_cat] + sorted(set(por_cat) - set(TECH_CATEGORIAS))

    with ui.element("div").classes("lm-card px-5 py-4 w-full mt-4 flex flex-col gap-3"):
        with ui.row().classes("w-full items-center justify-between gap-3 flex-wrap"):
            with ui.row().classes("items-center gap-3 no-wrap"):
                with ui.element("div").classes(
                    "w-10 h-10 rounded-xl flex items-center justify-center shrink-0"
                ).style("background: var(--lm-teal-soft); color: var(--lm-teal);"):
                    ui.icon("memory", size="21px")
                with ui.column().classes("gap-0.5"):
                    ui.label("TECNOLOGÍA & IA").classes("text-[11px] font-bold uppercase tracking-wider").style(
                        "color: var(--lm-muted);"
                    )
                    if res["share"] is not None:
                        ui.label(f"{res['share']:.1f}% de los gastos del periodo").classes("text-xs").style(
                            "color: var(--lm-muted);"
                        )
            with ui.row().classes("items-center gap-2"):
                ui.label(format_currency(res["total"])).classes("lm-mono text-2xl font-bold")
                if on_navigate is not None:
                    ui.button("Ver detalle", on_click=lambda: on_navigate("tecnologia")).props(
                        "flat dense no-caps color=primary"
                    ).classes("text-xs px-1.5")

        with ui.row().classes("w-full gap-x-5 gap-y-1.5 flex-wrap"):
            for cat in orden:
                ui.html(
                    f'<span class="inline-flex items-center gap-1.5 text-xs" style="color: var(--lm-text-secondary);">'
                    f'<span style="width:8px;height:8px;border-radius:9999px;display:inline-block;'
                    f'background:{color_categoria_tech(cat, dark)};"></span>'
                    f'{esc(cat)} <span class="lm-mono font-bold" style="color: var(--lm-text);">'
                    f"{esc(format_currency(float(por_cat[cat])))}</span></span>",
                    sanitize=False,
                )
