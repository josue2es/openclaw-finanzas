"""
Agent-friendly CLI wrapper over data.py — outputs deterministic JSON.
Run with: uv run python cli.py <command> [options]
"""

import argparse
import json
import sys
from datetime import date

import pandas as pd

from config import (
    CLASIFICACIONES,
    CLASIFICACIONES_RECURRENTES,
    CLASIFICACION_EGRESO,
    CLASIFICACION_INGRESO,
    DB_PATH,
    TIPO_OPCIONES,
    TIPO_RECURRENTE,
)
from data import (
    actualizar_ahorro,
    actualizar_categoria,
    actualizar_categorias_lote,
    actualizar_categoria_transacciones,
    actualizar_plan_campos,
    actualizar_transaccion,
    agregar_transaccion,
    aplicar_filtros,
    calcular_kpis,
    cargar_catalogos,
    cargar_cuotas,
    cargar_datos,
    cargar_planes,
    cargar_presupuestos,
    contar_cuotas_mes_o_vencidas,
    contar_por_revisar,
    db_mtime,
    eliminar_transacciones,
    gastos_tech,
    guardar_presupuesto,
    init_planes_tables,
    marcar_cuota_pagada,
    marcar_transacciones_revisadas,
    sugerencias_tech,
)

_ALL_CLASIFICACIONES = CLASIFICACIONES + CLASIFICACIONES_RECURRENTES
_POSITIVAS = set(CLASIFICACION_INGRESO)


def _out(payload: dict, exit_code: int = 0):
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    sys.exit(exit_code)


def _err(message: str, **extra):
    payload = {"ok": False, "error": message}
    payload.update(extra)
    _out(payload, exit_code=1)


def _resolve_catalog_item(df: pd.DataFrame, query: str, label: str) -> tuple[int, str]:
    """Case-insensitive exact match (with unique substring fallback) against a catalog DataFrame."""
    q = (query or "").strip()
    if not q:
        _err(f"{label} es requerido.", opciones=df["nombre"].tolist())
    lower_q = q.lower()
    exact = df[df["nombre"].str.lower() == lower_q]
    if not exact.empty:
        row = exact.iloc[0]
        return int(row["id"]), str(row["nombre"])
    partial = df[df["nombre"].str.lower().str.contains(lower_q, regex=False, na=False)]
    if len(partial) == 1:
        row = partial.iloc[0]
        return int(row["id"]), str(row["nombre"])
    _err(
        f"{label} '{q}' no encontrado o ambiguo.",
        opciones=df["nombre"].tolist(),
    )
    raise AssertionError("unreachable")


def _resolve_clasificacion(value: str) -> str:
    lower_v = (value or "").strip().lower()
    for c in _ALL_CLASIFICACIONES:
        if c.lower() == lower_v:
            return c
    _err(f"Clasificación inválida: '{value}'.", opciones=_ALL_CLASIFICACIONES)
    raise AssertionError("unreachable")


def _tx_to_dict(r) -> dict:
    return {
        "id": int(r["id"]),
        "fecha": r["fecha"].strftime("%Y-%m-%d") if pd.notna(r["fecha"]) else None,
        "monto": round(float(r["monto"]), 2),
        "clasificacion": str(r["clasificacion"]) if pd.notna(r["clasificacion"]) else None,
        "descripcion": str(r["descripcion"]) if pd.notna(r["descripcion"]) else "",
        "categoria": str(r["categoria"]) if pd.notna(r["categoria"]) else None,
        "grupo": (
            str(r["grupo_categoria"])
            if "grupo_categoria" in r and pd.notna(r["grupo_categoria"]) and str(r["grupo_categoria"]).strip()
            else None
        ),
        "metodo_pago": str(r["metodo_pago"]) if pd.notna(r["metodo_pago"]) else None,
        "quien": str(r["quien"]) if pd.notna(r["quien"]) else "",
        "revisado": bool(int(r["revisado"])) if "revisado" in r and pd.notna(r["revisado"]) else False,
    }


# ── Subcommand handlers ──────────────────────────────────────────────────────

def cmd_catalogos(args):
    cats, abonos = cargar_catalogos(solo_activos=not args.todos)
    df_todas, _ = cargar_datos()
    personas = sorted([p for p in df_todas["quien"].dropna().unique().tolist() if str(p).strip()])
    _out({
        "ok": True,
        "categorias": cats.to_dict(orient="records"),
        "metodos_pago": abonos.to_dict(orient="records"),
        "clasificaciones": _ALL_CLASIFICACIONES,
        "personas": personas,
    })


def cmd_resumen(args):
    df_todas, ahorros = cargar_datos()
    cuotas = cargar_cuotas()
    mes = args.mes or date.today().strftime("%Y-%m")
    df = aplicar_filtros(df_todas, [mes], args.quien, args.tipo)
    kpis = calcular_kpis(df, df_todas=df_todas, quien=args.quien, tipo=args.tipo)

    eg = df[(df["clasificacion"].isin(CLASIFICACION_EGRESO)) & (df["monto"] < 0)]
    top_cats = (
        eg.groupby("categoria")["monto"].sum().abs().sort_values(ascending=False).head(8)
        if not eg.empty
        else pd.Series(dtype=float)
    )
    _out({
        "ok": True,
        "periodo": mes,
        "filtros": {"quien": args.quien, "tipo": args.tipo},
        "transacciones": len(df),
        "kpis": kpis,
        "top_categorias_gasto": [
            {"categoria": str(k), "monto": round(float(v), 2)} for k, v in top_cats.items()
        ],
        "total_ahorros": round(float(ahorros["saldo"].sum()), 2) if not ahorros.empty else 0.0,
        "por_revisar_total": contar_por_revisar(df_todas),
        "cuotas_por_vencer_mes": contar_cuotas_mes_o_vencidas(cuotas),
    })


def cmd_listar(args):
    df_todas, _ = cargar_datos()
    periodos = [args.mes] if args.mes else []
    sub = aplicar_filtros(df_todas, periodos, args.quien, args.tipo)

    if args.por_revisar:
        unrev = sub["revisado"].fillna(0).astype(int) == 0
        uncat = sub["categoria"].isna() | (sub["categoria"].astype(str).str.strip() == "")
        sub = sub[unrev | uncat]
    if args.categoria:
        sub = sub[sub["categoria"].fillna("").str.lower() == args.categoria.strip().lower()]
    if args.metodo:
        sub = sub[sub["metodo_pago"].fillna("").str.lower() == args.metodo.strip().lower()]
    if args.buscar:
        q = args.buscar.strip()
        cols = ["descripcion", "categoria", "metodo_pago", "quien", "clasificacion"]
        mask = pd.concat(
            [sub[c].astype(str).str.contains(q, case=False, na=False) for c in cols],
            axis=1,
        ).any(axis=1)
        sub = sub[mask]

    sub = sub.sort_values(["fecha", "id"], ascending=[False, False])
    total_count = len(sub)
    ingresos = round(float(sub[sub["monto"] > 0]["monto"].sum()), 2) if not sub.empty else 0.0
    gastos = round(float(abs(sub[sub["monto"] < 0]["monto"].sum())), 2) if not sub.empty else 0.0
    neto = round(float(sub["monto"].sum()), 2) if not sub.empty else 0.0

    limited = sub.head(args.limite)
    _out({
        "ok": True,
        "total": total_count,
        "mostrando": len(limited),
        "totales": {"ingresos": ingresos, "gastos": gastos, "neto": neto},
        "transacciones": [_tx_to_dict(r) for r in limited.to_dict("records")],
    })


def cmd_por_revisar(args):
    args.mes = None
    args.quien = "Todos"
    args.tipo = "Todos"
    args.categoria = None
    args.metodo = None
    args.buscar = None
    args.por_revisar = True
    cmd_listar(args)


def cmd_agregar(args):
    if args.monto < 0:
        _err("Ingresa --monto como número positivo; el signo se asigna automáticamente según --clasificacion.")
    clas = _resolve_clasificacion(args.clasificacion)
    cats, abonos = cargar_catalogos(solo_activos=True)
    cat_id, cat_name = _resolve_catalog_item(cats, args.categoria, "Categoría")
    abono_id, abono_name = _resolve_catalog_item(abonos, args.metodo, "Método de pago")

    fecha_str = args.fecha or date.today().isoformat()
    try:
        date.fromisoformat(fecha_str)
    except ValueError:
        _err(f"Fecha inválida '{fecha_str}'. Usa formato YYYY-MM-DD.")

    monto_signed = abs(args.monto) if clas in _POSITIVAS else -abs(args.monto)
    revisado = 0 if args.sin_revisar else 1
    agregar_transaccion(
        fecha_str,
        args.desc.strip(),
        monto_signed,
        clas,
        cat_id,
        abono_id,
        (args.quien or "").strip(),
        revisado=revisado,
    )
    _out({
        "ok": True,
        "accion": "agregada",
        "transaccion": {
            "fecha": fecha_str,
            "monto": round(monto_signed, 2),
            "clasificacion": clas,
            "descripcion": args.desc.strip(),
            "categoria": cat_name,
            "metodo_pago": abono_name,
            "quien": (args.quien or "").strip(),
            "revisado": bool(revisado),
        },
    })


def cmd_editar(args):
    df_todas, _ = cargar_datos()
    match = df_todas[df_todas["id"] == args.id]
    if match.empty:
        _err(f"Transacción #{args.id} no encontrada.")
    row = match.iloc[0]

    cats_all, abonos_all = cargar_catalogos(solo_activos=False)
    fecha_str = args.fecha or (row["fecha"].strftime("%Y-%m-%d") if pd.notna(row["fecha"]) else date.today().isoformat())
    try:
        date.fromisoformat(fecha_str)
    except ValueError:
        _err(f"Fecha inválida '{fecha_str}'. Usa formato YYYY-MM-DD.")

    clas = _resolve_clasificacion(args.clasificacion) if args.clasificacion else str(row["clasificacion"])
    desc = args.desc.strip() if args.desc is not None else (str(row["descripcion"]) if pd.notna(row["descripcion"]) else "")
    quien = args.quien.strip() if args.quien is not None else (str(row["quien"]) if pd.notna(row["quien"]) else "")

    if args.categoria is not None:
        cat_id, cat_name = _resolve_catalog_item(cats_all, args.categoria, "Categoría")
    else:
        cat_id = int(row["categoria_id"]) if pd.notna(row["categoria_id"]) else None
        cat_name = str(row["categoria"]) if pd.notna(row["categoria"]) else None

    if args.metodo is not None:
        abono_id, abono_name = _resolve_catalog_item(abonos_all, args.metodo, "Método de pago")
    else:
        abono_id = int(row["tipo_abono_id"]) if pd.notna(row["tipo_abono_id"]) else None
        abono_name = str(row["metodo_pago"]) if pd.notna(row["metodo_pago"]) else None

    monto_abs = abs(args.monto) if args.monto is not None else abs(float(row["monto"]))
    monto_signed = monto_abs if clas in _POSITIVAS else -monto_abs

    actualizar_transaccion(args.id, fecha_str, desc, monto_signed, clas, cat_id, abono_id, quien, revisado=1)
    _out({
        "ok": True,
        "accion": "actualizada",
        "transaccion": {
            "id": args.id,
            "fecha": fecha_str,
            "monto": round(monto_signed, 2),
            "clasificacion": clas,
            "descripcion": desc,
            "categoria": cat_name,
            "metodo_pago": abono_name,
            "quien": quien,
            "revisado": True,
        },
    })


def cmd_recategorizar(args):
    ids = list(dict.fromkeys(([args.id] if args.id is not None else []) + list(args.ids or [])))
    if not ids:
        _err("Indica --id o --ids.")
    df_todas, _ = cargar_datos()
    faltantes = sorted(set(ids) - set(df_todas["id"].astype(int).tolist()))
    if faltantes:
        _err(f"Transacción(es) no encontrada(s): {faltantes}")
    cats, _ = cargar_catalogos(solo_activos=True)
    cat_id, cat_name = _resolve_catalog_item(cats, args.categoria, "Categoría")
    actualizar_categoria_transacciones(ids, cat_id, marcar_revisado=True)
    payload = {"ok": True, "categoria": cat_name, "revisado": True}
    payload.update({"id": ids[0]} if len(ids) == 1 else {"ids": ids, "total": len(ids)})
    _out(payload)


def cmd_tecnologia(args):
    """Gasto en Tecnología & IA de un mes: total, por categoría, por proveedor y tendencia."""
    df_todas, _ = cargar_datos()
    mes = args.mes or date.today().strftime("%Y-%m")
    df_persona = aplicar_filtros(df_todas, [], args.quien, "Todos")
    tech_all = gastos_tech(df_persona)
    tech = tech_all[tech_all["mes_año"] == mes] if not tech_all.empty else tech_all

    meses = [str(p) for p in pd.period_range(end=pd.Period(mes, freq="M"), periods=args.meses, freq="M")]
    tendencia = (
        tech_all[tech_all["mes_año"].isin(meses)].groupby("mes_año")["gasto"].sum()
        if not tech_all.empty
        else pd.Series(dtype=float)
    )

    def _agrupar(col):
        if tech.empty:
            return []
        g = tech.groupby(col)["gasto"].sum().sort_values(ascending=False)
        return [{col: str(k), "monto": round(float(v), 2)} for k, v in g.items()]

    _out({
        "ok": True,
        "periodo": mes,
        "filtros": {"quien": args.quien},
        "total": round(float(tech["gasto"].sum()), 2) if not tech.empty else 0.0,
        "por_categoria": _agrupar("categoria"),
        "por_proveedor": _agrupar("proveedor"),
        "tendencia_mensual": [
            {"mes": m, "monto": round(float(tendencia.get(m, 0.0)), 2)} for m in meses
        ],
        "transacciones": [
            {
                "id": int(r["id"]),
                "fecha": r["fecha"].strftime("%Y-%m-%d") if pd.notna(r["fecha"]) else None,
                "descripcion": r["descripcion"],
                "proveedor": r["proveedor"],
                "categoria": r["categoria"],
                "monto": round(float(r["gasto"]), 2),
            }
            for r in tech.sort_values("fecha").to_dict("records")
        ],
    })


def cmd_sugerencias_tech(args):
    """Listar (o aplicar) reclasificaciones sugeridas hacia las categorías de Tecnología & IA."""
    df_todas, _ = cargar_datos()
    cats, _ = cargar_catalogos(solo_activos=True)
    sug = sugerencias_tech(df_todas, cats)

    if args.aplicar:
        if args.ids:
            pedidos = list(dict.fromkeys(args.ids))
            invalidos = sorted(set(pedidos) - set(sug["id"].astype(int).tolist()))
            if invalidos:
                _err(
                    f"Estos IDs no tienen sugerencia pendiente: {invalidos}",
                    sugerencias_pendientes=len(sug),
                    ayuda="Ejecuta 'sugerencias-tech' (sin --aplicar) para ver los IDs válidos.",
                )
            sug = sug[sug["id"].astype(int).isin(pedidos)]
        asignaciones = list(zip(sug["id"].astype(int).tolist(), sug["sugerida_id"].astype(int).tolist()))
        actualizar_categorias_lote(asignaciones, marcar_revisado=True)
        _out({
            "ok": True,
            "aplicadas": len(asignaciones),
            "por_categoria": {str(k): int(v) for k, v in sug["sugerida"].value_counts().items()},
            "ids": [tx_id for tx_id, _ in asignaciones],
        })

    total = len(sug)
    por_categoria = {str(k): int(v) for k, v in sug["sugerida"].value_counts().items()}
    if args.limite and args.limite > 0:
        sug = sug.head(args.limite)
    _out({
        "ok": True,
        "total": total,
        "mostradas": len(sug),
        "por_categoria": por_categoria,
        "sugerencias": [
            {
                "id": int(r["id"]),
                "fecha": r["fecha"].strftime("%Y-%m-%d") if pd.notna(r["fecha"]) else None,
                "descripcion": r["descripcion"],
                "monto": round(float(r["monto"]), 2),
                "categoria_actual": str(r["categoria"]) if pd.notna(r["categoria"]) else None,
                "proveedor": r["proveedor"],
                "categoria_sugerida": r["sugerida"],
            }
            for r in sug.to_dict("records")
        ],
    })


def cmd_grupo_categoria(args):
    """Asignar (o quitar, con --grupo "") el grupo de una categoría."""
    cats, _ = cargar_catalogos(solo_activos=False)
    cat_id, cat_name = _resolve_catalog_item(cats, args.categoria, "Categoría")
    grupo = (args.grupo or "").strip()
    actualizar_categoria(cat_id, cat_name, grupo)
    _out({"ok": True, "id": cat_id, "categoria": cat_name, "grupo": grupo or None})


def cmd_aprobar(args):
    if args.todos:
        df_todas, _ = cargar_datos()
        unrev = df_todas[df_todas["revisado"].fillna(0).astype(int) == 0]
        ids = [int(x) for x in unrev["id"].tolist()]
    else:
        ids = args.ids or []
    if not ids:
        _out({"ok": True, "aprobadas": 0, "ids": []})
    marcar_transacciones_revisadas(ids, revisado=1)
    _out({"ok": True, "aprobadas": len(ids), "ids": ids})


def cmd_eliminar(args):
    eliminar_transacciones(args.ids)
    _out({"ok": True, "eliminadas": len(args.ids), "ids": args.ids})


def cmd_presupuestos(args):
    df_todas, _ = cargar_datos()
    mes = args.mes or date.today().strftime("%Y-%m")
    df = aplicar_filtros(df_todas, [mes], args.quien, "Todos")
    pres = cargar_presupuestos()

    eg = df[(df["clasificacion"].isin(CLASIFICACION_EGRESO)) & (df["monto"] < 0)]
    spent_by_cat = eg.groupby("categoria")["monto"].sum().abs().to_dict() if not eg.empty else {}

    budgeted = []
    unbudgeted = []
    total_cap = 0.0
    total_spent = 0.0
    for row in pres.to_dict("records"):
        cname = str(row["categoria"])
        cap = float(row["monto_mensual"])
        spent = float(spent_by_cat.get(cname, 0.0))
        if cap > 0:
            pct = round(spent / cap * 100.0, 1)
            estado = "excedido" if pct > 100 else ("alerta" if pct >= 80 else "ok")
            budgeted.append({
                "categoria": cname,
                "presupuesto": round(cap, 2),
                "gastado": round(spent, 2),
                "restante": round(cap - spent, 2),
                "pct": pct,
                "estado": estado,
            })
            total_cap += cap
            total_spent += spent
        elif spent > 0:
            unbudgeted.append({"categoria": cname, "gastado": round(spent, 2)})

    budgeted.sort(key=lambda x: x["pct"], reverse=True)
    unbudgeted.sort(key=lambda x: x["gastado"], reverse=True)
    _out({
        "ok": True,
        "periodo": mes,
        "totales": {
            "presupuestado": round(total_cap, 2),
            "gastado": round(total_spent, 2),
            "restante": round(total_cap - total_spent, 2),
            "pct": round((total_spent / total_cap * 100.0), 1) if total_cap > 0 else 0.0,
        },
        "presupuestos": budgeted,
        "sin_presupuesto_con_gasto": unbudgeted,
    })


def cmd_fijar_presupuesto(args):
    cats, _ = cargar_catalogos(solo_activos=True)
    cat_id, cat_name = _resolve_catalog_item(cats, args.categoria, "Categoría")
    guardar_presupuesto(cat_id, max(0.0, float(args.monto)))
    _out({
        "ok": True,
        "categoria": cat_name,
        "monto_mensual": round(max(0.0, float(args.monto)), 2),
    })


def cmd_recurrentes(args):
    mtime = db_mtime()
    planes = cargar_planes(mtime)
    cuotas = cargar_cuotas(mtime)

    def _completed(r) -> bool:
        if str(r.get("tipo", "")) == TIPO_RECURRENTE:
            return False
        tc = int(r.get("num_cuotas") or 0)
        return tc > 0 and int(r.get("cuotas_pagadas") or 0) >= tc

    activos = planes[(planes["activo"] == 1) & (~planes.apply(_completed, axis=1))] if not planes.empty else planes
    egresos = activos[activos["clasificacion"] != "Ingreso Recurrente"] if not activos.empty else activos
    compromiso = round(float(egresos["monto_cuota"].sum()), 2) if not egresos.empty else 0.0

    planes_list = [
        {
            "id": int(p["id"]),
            "nombre": str(p["nombre"]),
            "tipo": str(p["tipo"]),
            "monto_cuota": round(float(p["monto_cuota"]), 2),
            "clasificacion": str(p["clasificacion"]),
            "categoria": str(p["categoria"]) if pd.notna(p["categoria"]) else None,
            "metodo_pago": str(p["metodo_pago"]) if pd.notna(p["metodo_pago"]) else None,
            "quien": str(p["quien"]) if pd.notna(p["quien"]) else "",
            "auto_pago": bool(int(p["auto_pago"])),
            "cuotas_pagadas": int(p["cuotas_pagadas"]),
            "num_cuotas": int(p["num_cuotas"]),
            "proxima_cuota": str(p["proxima_cuota"])[:10] if pd.notna(p["proxima_cuota"]) and p["proxima_cuota"] else None,
        }
        for p in activos.to_dict("records")
    ]

    cuotas_list = [
        {
            "cuota_id": int(c["id"]),
            "plan_id": int(c["plan_id"]),
            "plan_nombre": str(c["plan_nombre"]),
            "tipo": str(c["tipo"]),
            "num_cuota": int(c["num_cuota"]),
            "num_cuotas": int(c["num_cuotas"]),
            "fecha_programada": str(c["fecha_programada"])[:10],
            "monto_cuota": round(float(c["monto_cuota"]), 2),
            "metodo_pago": str(c["metodo_pago"]) if pd.notna(c["metodo_pago"]) else None,
        }
        for c in cuotas.head(args.limite_cuotas).to_dict("records")
    ]
    _out({
        "ok": True,
        "compromiso_mensual": compromiso,
        "planes_activos": len(planes_list),
        "por_vencer_mes": contar_cuotas_mes_o_vencidas(cuotas),
        "planes": planes_list,
        "proximas_cuotas": cuotas_list,
    })


def cmd_pagar_cuota(args):
    cuotas = cargar_cuotas()
    if cuotas.empty:
        _err("No hay cuotas pendientes.")

    if args.cuota_id is not None:
        match = cuotas[cuotas["id"] == args.cuota_id]
        if match.empty:
            _err(f"Cuota #{args.cuota_id} no encontrada o ya pagada.")
        r = match.iloc[0]
    elif args.plan:
        q = args.plan.strip().lower()
        exact = cuotas[cuotas["plan_nombre"].str.lower() == q]
        match = exact if not exact.empty else cuotas[cuotas["plan_nombre"].str.lower().str.contains(q, regex=False, na=False)]
        if match.empty:
            _err(
                f"No se encontró cuota pendiente para el plan '{args.plan}'.",
                planes_pendientes=sorted(cuotas["plan_nombre"].unique().tolist()),
            )
        r = match.iloc[0]  # earliest scheduled unpaid cuota
    else:
        _err("Indica --cuota-id o --plan.")

    fecha_pago = args.fecha or date.today().isoformat()
    try:
        date.fromisoformat(fecha_pago)
    except ValueError:
        _err(f"Fecha inválida '{fecha_pago}'. Usa formato YYYY-MM-DD.")

    monto = abs(float(args.monto)) if args.monto is not None else abs(float(r["monto_cuota"]))
    cat_id = int(r["categoria_id"]) if pd.notna(r["categoria_id"]) else None
    abono_id = int(r["tipo_abono_id"]) if pd.notna(r["tipo_abono_id"]) else None
    clas = str(r["clasificacion"])
    quien = str(r["quien"]) if pd.notna(r["quien"]) else ""

    marcar_cuota_pagada(
        cuota_id=int(r["id"]),
        plan_id=int(r["plan_id"]),
        plan_nombre=str(r["plan_nombre"]),
        plan_tipo=str(r["tipo"]),
        num_cuota=int(r["num_cuota"]),
        num_cuotas=int(r["num_cuotas"]),
        monto_cuota=monto,
        fecha_pago=fecha_pago,
        fecha_programada=str(r["fecha_programada"]),
        categoria_id=cat_id,
        tipo_abono_id=abono_id,
        clasificacion=clas,
        quien=quien,
        crear_transaccion=not args.ya_agregado,
    )
    if args.permanente and not args.ya_agregado:
        actualizar_plan_campos(int(r["plan_id"]), monto, abono_id, cat_id, clas, quien)

    _out({
        "ok": True,
        "cuota_id": int(r["id"]),
        "plan": str(r["plan_nombre"]),
        "fecha_pago": fecha_pago,
        "monto": round(monto, 2),
        "transaccion_creada": not args.ya_agregado,
    })


def cmd_ahorros(args):
    _, ahorros = cargar_datos()
    if ahorros.empty:
        _out({"ok": True, "total": 0.0, "cuentas": []})
    ahorros = ahorros.sort_values("saldo", ascending=False)
    cuentas = [
        {
            "id": int(r["id"]),
            "nombre": str(r["nombre"]),
            "banco": str(r["banco"]) if pd.notna(r["banco"]) else "",
            "tipo_cuenta": str(r["tipo_cuenta"]) if pd.notna(r["tipo_cuenta"]) else "",
            "saldo": round(float(r["saldo"]), 2),
            "fecha_actualizacion": str(r["fecha_actualizacion"])[:10] if pd.notna(r["fecha_actualizacion"]) else None,
        }
        for r in ahorros.to_dict("records")
    ]
    _out({
        "ok": True,
        "total": round(float(ahorros["saldo"].sum()), 2),
        "cuentas": cuentas,
    })


def cmd_actualizar_ahorro(args):
    _, ahorros = cargar_datos()
    if ahorros.empty:
        _err("No hay cuentas de ahorro registradas.")

    if args.id is not None:
        match = ahorros[ahorros["id"] == args.id]
    elif args.cuenta:
        q = args.cuenta.strip().lower()
        exact = ahorros[ahorros["nombre"].str.lower() == q]
        match = exact if not exact.empty else ahorros[ahorros["nombre"].str.lower().str.contains(q, regex=False, na=False)]
    else:
        _err("Indica --id o --cuenta.")

    if match.empty or len(match) > 1:
        _err("Cuenta no encontrada o ambigua.", cuentas=ahorros["nombre"].tolist())

    row = match.iloc[0]
    fecha_str = args.fecha or date.today().isoformat()
    actualizar_ahorro(
        int(row["id"]),
        str(row["nombre"]),
        str(row["banco"]) if pd.notna(row["banco"]) else "",
        str(row["tipo_cuenta"]) if pd.notna(row["tipo_cuenta"]) else "Ahorro",
        float(args.saldo),
        fecha_str,
    )
    _out({
        "ok": True,
        "id": int(row["id"]),
        "cuenta": str(row["nombre"]),
        "saldo": round(float(args.saldo), 2),
        "fecha_actualizacion": fecha_str,
    })


# ── Argument parser ──────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="cli.py",
        description="CLI JSON para OpenClaw Finanzas (usa data.py directamente).",
    )
    sub = p.add_subparsers(dest="command", required=True)

    sp = sub.add_parser("catalogos", help="Listar categorías, métodos de pago, clasificaciones y personas")
    sp.add_argument("--todos", action="store_true", help="Incluir archivados (activo=0)")
    sp.set_defaults(func=cmd_catalogos)

    sp = sub.add_parser("resumen", help="KPIs del mes, tasa de ahorro y top categorías")
    sp.add_argument("--mes", help="Periodo YYYY-MM (default: mes actual)")
    sp.add_argument("--quien", default="Todos", help="Filtrar por persona")
    sp.add_argument("--tipo", default="Todos", choices=TIPO_OPCIONES, help="Filtrar por tipo")
    sp.set_defaults(func=cmd_resumen)

    sp = sub.add_parser("listar", help="Listar y buscar transacciones")
    sp.add_argument("--mes", help="Periodo YYYY-MM")
    sp.add_argument("--buscar", help="Texto libre (descripción, categoría, método, persona)")
    sp.add_argument("--categoria", help="Filtrar por categoría exacta")
    sp.add_argument("--metodo", help="Filtrar por método de pago exacto")
    sp.add_argument("--quien", default="Todos", help="Filtrar por persona")
    sp.add_argument("--tipo", default="Todos", choices=TIPO_OPCIONES)
    sp.add_argument("--por-revisar", action="store_true", help="Solo transacciones por revisar")
    sp.add_argument("--limite", type=int, default=50, help="Máximo de filas (default: 50)")
    sp.set_defaults(func=cmd_listar)

    sp = sub.add_parser("por-revisar", help="Listar transacciones pendientes de revisión")
    sp.add_argument("--limite", type=int, default=50)
    sp.set_defaults(func=cmd_por_revisar)

    sp = sub.add_parser("agregar", help="Registrar una nueva transacción")
    sp.add_argument("--monto", type=float, required=True, help="Monto en positivo (signo automático)")
    sp.add_argument("--desc", required=True, help="Descripción")
    sp.add_argument("--categoria", required=True, help="Nombre de categoría")
    sp.add_argument("--metodo", required=True, help="Nombre del método de pago")
    sp.add_argument("--clasificacion", default="Gasto", help="Gasto, Ingreso, Gasto Recurrente, etc.")
    sp.add_argument("--fecha", help="Fecha YYYY-MM-DD (default: hoy)")
    sp.add_argument("--quien", default="", help="Persona")
    sp.add_argument("--sin-revisar", action="store_true", help="Marcar revisado=0 (útil para scripts)")
    sp.set_defaults(func=cmd_agregar)

    sp = sub.add_parser("editar", help="Editar campos de una transacción existente")
    sp.add_argument("--id", type=int, required=True, help="ID de la transacción")
    sp.add_argument("--monto", type=float, help="Nuevo monto en positivo")
    sp.add_argument("--desc", help="Nueva descripción")
    sp.add_argument("--categoria", help="Nueva categoría")
    sp.add_argument("--metodo", help="Nuevo método de pago")
    sp.add_argument("--clasificacion", help="Nueva clasificación")
    sp.add_argument("--fecha", help="Nueva fecha YYYY-MM-DD")
    sp.add_argument("--quien", help="Nueva persona")
    sp.set_defaults(func=cmd_editar)

    sp = sub.add_parser("recategorizar", help="Cambiar categoría de una o varias transacciones y marcarlas revisadas")
    sp.add_argument("--id", type=int, help="ID de una transacción")
    sp.add_argument("--ids", type=int, nargs="+", help="Varios IDs a la vez")
    sp.add_argument("--categoria", required=True)
    sp.set_defaults(func=cmd_recategorizar)

    sp = sub.add_parser("tecnologia", help="Gasto en Tecnología & IA (IA, APIs, hosting, voz, TTS) por mes y proveedor")
    sp.add_argument("--mes", help="Periodo YYYY-MM (default: mes actual)")
    sp.add_argument("--quien", default="Todos", help="Filtrar por persona")
    sp.add_argument("--meses", type=int, default=6, help="Meses de tendencia (default: 6)")
    sp.set_defaults(func=cmd_tecnologia)

    sp = sub.add_parser(
        "sugerencias-tech",
        help="Listar (o aplicar con --aplicar) pagos de proveedores tech que están en otra categoría",
    )
    sp.add_argument("--aplicar", action="store_true", help="Aplicar las sugerencias (todas, o solo --ids)")
    sp.add_argument("--ids", type=int, nargs="+", help="Con --aplicar: solo estos IDs")
    sp.add_argument("--limite", type=int, default=50, help="Máximo a listar (default: 50; 0 = todas)")
    sp.set_defaults(func=cmd_sugerencias_tech)

    sp = sub.add_parser("grupo-categoria", help='Asignar el grupo de una categoría (--grupo "" lo quita)')
    sp.add_argument("--categoria", required=True, help="Nombre de la categoría")
    sp.add_argument("--grupo", required=True, help='Ej. "Tecnología & IA"; "" para quitar el grupo')
    sp.set_defaults(func=cmd_grupo_categoria)

    sp = sub.add_parser("aprobar", help="Marcar transacciones como revisadas")
    sp.add_argument("--ids", type=int, nargs="+", help="IDs a aprobar")
    sp.add_argument("--todos", action="store_true", help="Aprobar todas las pendientes")
    sp.set_defaults(func=cmd_aprobar)

    sp = sub.add_parser("eliminar", help="Eliminar transacciones por ID")
    sp.add_argument("--ids", type=int, nargs="+", required=True)
    sp.set_defaults(func=cmd_eliminar)

    sp = sub.add_parser("presupuestos", help="Ver avance de presupuestos mensuales por categoría")
    sp.add_argument("--mes", help="Periodo YYYY-MM (default: mes actual)")
    sp.add_argument("--quien", default="Todos")
    sp.set_defaults(func=cmd_presupuestos)

    sp = sub.add_parser("fijar-presupuesto", help="Establecer tope mensual para una categoría (0 = quitar)")
    sp.add_argument("--categoria", required=True)
    sp.add_argument("--monto", type=float, required=True)
    sp.set_defaults(func=cmd_fijar_presupuesto)

    sp = sub.add_parser("recurrentes", help="Listar planes activos y próximas cuotas")
    sp.add_argument("--limite-cuotas", type=int, default=20)
    sp.set_defaults(func=cmd_recurrentes)

    sp = sub.add_parser("pagar-cuota", help="Registrar el pago de una cuota pendiente")
    sp.add_argument("--cuota-id", type=int, help="ID exacto de cuota")
    sp.add_argument("--plan", help="Nombre del plan (toma la cuota más próxima)")
    sp.add_argument("--fecha", help="Fecha de pago YYYY-MM-DD (default: hoy)")
    sp.add_argument("--monto", type=float, help="Sobrescribir monto de esta cuota")
    sp.add_argument("--ya-agregado", action="store_true", help="No crear transacción (solo avanzar cuota)")
    sp.add_argument("--permanente", action="store_true", help="Guardar el nuevo monto para futuros pagos")
    sp.set_defaults(func=cmd_pagar_cuota)

    sp = sub.add_parser("ahorros", help="Ver saldos de cuentas de ahorro")
    sp.set_defaults(func=cmd_ahorros)

    sp = sub.add_parser("actualizar-ahorro", help="Actualizar el saldo de una cuenta de ahorro")
    sp.add_argument("--id", type=int, help="ID de la cuenta")
    sp.add_argument("--cuenta", help="Nombre de la cuenta")
    sp.add_argument("--saldo", type=float, required=True, help="Nuevo saldo")
    sp.add_argument("--fecha", help="Fecha YYYY-MM-DD (default: hoy)")
    sp.set_defaults(func=cmd_actualizar_ahorro)

    return p


def main():
    parser = build_parser()
    args = parser.parse_args()
    if not DB_PATH.exists():
        _err(f"Base de datos no encontrada: {DB_PATH}")
    init_planes_tables()
    args.func(args)


if __name__ == "__main__":
    main()
