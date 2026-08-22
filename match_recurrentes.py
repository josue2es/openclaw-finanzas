#!/usr/bin/env python3
"""
match_recurrentes.py — Vincula transacciones reales con cuotas pendientes de planes de pago.

Recorre las transacciones recientes y, para cada cuota pendiente de un plan activo
(recurrente o plazo_fijo), decide si alguna transacción es el pago real de esa cuota.
Si la evidencia es fuerte y unívoca, marca la cuota como pagada (fecha_pago +
transaccion_id, SIN crear una transacción nueva) y genera la siguiente cuota del plan.

Tiers de evidencia (auto-match solo si la relación tx↔cuota es 1:1):
  A: monto exacto (±0.02) + misma tarjeta/cuenta + ventana de fecha
  B: keyword del comercio + misma tarjeta + monto dentro de [0.3x, 3x] del plan + ventana
  C: monto exacto + keyword (tarjeta difiere — se reporta la discrepancia)

Todo lo demás que tenga señal parcial se reporta como REVISAR-MATCH sin escribir nada.

Uso:
    python3 match_recurrentes.py                # escanea últimos 2 días
    python3 match_recurrentes.py --days 30      # ventana más amplia (p. ej. catch-up)
    python3 match_recurrentes.py --dry-run      # solo reporta

NOTA: la lógica de "siguiente cuota" replica data.marcar_cuota_pagada()
(_next_dia_date sobre max(fecha_pago, fecha_programada)). Mantener en sync con data.py.
Se duplica aquí a propósito: este script corre con el python del sistema (sin streamlit).
"""

import argparse
import sqlite3
import sys
import unicodedata
from datetime import date, datetime, timedelta

DB_PATH = "/home/hermes/finanzas/finanzas.db"

AMOUNT_TOL = 0.02        # tolerancia para "monto exacto"
RATIO_MIN, RATIO_MAX = 0.3, 3.0   # rango de monto aceptable para matches por keyword
WIN_BACK, WIN_FWD = 15, 20        # ventana auto: [programada-15d, programada+20d]
REVIEW_BACK, REVIEW_FWD = 30, 30  # ventana de sugerencias REVISAR

# Keywords de comercio por plan (substring del nombre del plan → keywords en la
# descripción normalizada de la transacción). Mantener específicas:
# "anda," lleva coma para no confundir con "Panda Express"; "linea movil"/"linea fija"
# distinguen el teléfono del internet residencial dentro de los cargos Claro.
PLAN_KEYWORDS = [
    ("claude",     ["anthropic", "claude"]),
    ("spotify",    ["spotify"]),
    ("hbo",        ["hbo"]),
    ("disney",     ["disney"]),
    ("capcut",     ["capcut"]),
    ("apple",      ["apple"]),
    ("lifemiles",  ["lifemiles"]),
    ("netflix",    ["netflix"]),
    ("anda",       ["anda,"]),
    ("clesa",      ["clesa"]),
    ("telefono",   ["linea movil"]),
    ("internet",   ["linea fija", "claro hogar"]),
    ("gimnasio",   ["vip fitness", "villatoro"]),
    ("asesuisa",   ["asesuisa"]),
    ("acsa",       ["acsa"]),
    ("invisalign", ["invisalign"]),
    ("natacion",   ["indes"]),
]


def norm(s):
    """minúsculas, sin acentos, espacios colapsados."""
    s = unicodedata.normalize("NFD", (s or "").lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return " ".join(s.split())


def keywords_for(plan_nombre):
    n = norm(plan_nombre)
    for sub, kws in PLAN_KEYWORDS:
        if sub in n:
            return kws
    return []


def next_dia_date(base, dia_cobro):
    """Primera fecha anclada a dia_cobro estrictamente posterior a `base`.
    Réplica de data._next_dia_date — mantener en sync."""
    import calendar
    y, m = base.year, base.month
    cand = date(y, m, min(dia_cobro, calendar.monthrange(y, m)[1]))
    if cand <= base:
        m2 = m + 1
        y += (m2 - 1) // 12
        m2 = ((m2 - 1) % 12) + 1
        cand = date(y, m2, min(dia_cobro, calendar.monthrange(y, m2)[1]))
    return cand


def parse_fecha(s):
    try:
        return datetime.strptime(str(s)[:10], "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None


def cargar_cuotas_pendientes(conn):
    """La cuota pendiente MÁS ANTIGUA de cada plan activo (los pagos son secuenciales)."""
    rows = conn.execute("""
        SELECT cu.id, cu.plan_id, cu.num_cuota, cu.fecha_programada,
               p.nombre, p.monto_cuota, p.dia_cobro, p.tipo_abono_id,
               p.clasificacion, p.tipo
        FROM cuotas_pago cu
        JOIN planes_pago p ON p.id = cu.plan_id
        WHERE cu.fecha_pago IS NULL AND p.activo = 1
          AND cu.id = (SELECT MIN(c2.id) FROM cuotas_pago c2
                       WHERE c2.plan_id = cu.plan_id AND c2.fecha_pago IS NULL)
        ORDER BY cu.fecha_programada
    """).fetchall()
    cuotas = []
    for (cid, pid, ncuota, fprog, nombre, monto, dia, tabono, clasif, tipo) in rows:
        fp = parse_fecha(fprog)
        if not fp:
            continue
        cuotas.append({
            "id": cid, "plan_id": pid, "num_cuota": ncuota, "programada": fp,
            "nombre": nombre, "monto": monto, "dia_cobro": dia,
            "tipo_abono_id": tabono, "clasificacion": clasif, "tipo": tipo,
            "es_ingreso": "ingreso" in (clasif or "").lower(),
            "keywords": keywords_for(nombre),
        })
    return cuotas


def cargar_transacciones(conn, desde):
    rows = conn.execute("""
        SELECT t.id, t.fecha, t.monto, t.descripcion, t.tipo_abono_id, t.clasificacion
        FROM transacciones t
        WHERE t.fecha >= ?
          AND t.id NOT IN (SELECT transaccion_id FROM cuotas_pago
                           WHERE transaccion_id IS NOT NULL)
        ORDER BY t.fecha, t.id
    """, (str(desde),)).fetchall()
    txs = []
    for (tid, fecha, monto, desc, tabono, clasif) in rows:
        f = parse_fecha(fecha)
        if not f or not monto:
            continue
        if (clasif or "").lower().startswith("ajuste"):
            continue
        txs.append({"id": tid, "fecha": f, "monto": monto,
                    "desc": desc or "", "ndesc": norm(desc),
                    "tipo_abono_id": tabono})
    return txs


MIN_AUTO_SIN_KW = 50.0   # debajo de esto, monto+tarjeta solos NO bastan: se exige keyword


def evaluar_par(tx, cu):
    """Devuelve (tier, warnings) si el par tx↔cuota califica para auto-match, else None.

    Regla anti-falsos-positivos: montos < MIN_AUTO_SIN_KW exigen keyword del comercio
    (o el nombre del plan en la descripción). Un "$25 Efectivo" aislado es demasiado
    ambiguo — caso real: 'Transfer365 · apoyo perritas' $25 casi se liga a Natación.
    """
    if cu["es_ingreso"] != (tx["monto"] > 0):
        return None
    if not (cu["programada"] - timedelta(days=WIN_BACK)
            <= tx["fecha"] <=
            cu["programada"] + timedelta(days=WIN_FWD)):
        return None
    amt = abs(tx["monto"])
    amt_exact = abs(amt - cu["monto"]) <= AMOUNT_TOL
    card_ok = cu["tipo_abono_id"] is None or cu["tipo_abono_id"] == tx["tipo_abono_id"]
    kw_ok = (norm(cu["nombre"]) in tx["ndesc"]
             or (cu["keywords"] and any(k in tx["ndesc"] for k in cu["keywords"])))
    ratio_ok = cu["monto"] > 0 and RATIO_MIN <= amt / cu["monto"] <= RATIO_MAX
    if amt_exact and card_ok and (amt >= MIN_AUTO_SIN_KW or kw_ok):
        return ("A", [])
    if kw_ok and card_ok and ratio_ok:
        w = [] if amt_exact else [f"monto difiere (plan ${cu['monto']:.2f})"]
        return ("B", w)
    if amt_exact and kw_ok and not card_ok:
        return ("C", [f"tarjeta difiere (plan tipo_abono={cu['tipo_abono_id']}, tx={tx['tipo_abono_id']})"])
    return None


def senal_parcial(tx, cu):
    """True si el par tiene señal suficiente para sugerirlo como REVISAR-MATCH.

    Dos clases de sugerencia: (a) keyword con monto en rango — p. ej. servicio de
    monto variable cargado a otra tarjeta; (b) monto exacto + tarjeta + monto alto,
    pero fuera de la ventana automática.
    """
    if cu["es_ingreso"] != (tx["monto"] > 0):
        return False
    if not (cu["programada"] - timedelta(days=REVIEW_BACK)
            <= tx["fecha"] <=
            cu["programada"] + timedelta(days=REVIEW_FWD)):
        return False
    amt = abs(tx["monto"])
    amt_exact = abs(amt - cu["monto"]) <= AMOUNT_TOL
    card_ok = cu["tipo_abono_id"] is None or cu["tipo_abono_id"] == tx["tipo_abono_id"]
    kw_ok = (norm(cu["nombre"]) in tx["ndesc"]
             or (cu["keywords"] and any(k in tx["ndesc"] for k in cu["keywords"])))
    ratio_ok = cu["monto"] > 0 and RATIO_MIN <= amt / cu["monto"] <= RATIO_MAX
    if kw_ok and ratio_ok:
        return True
    en_ventana_auto = (cu["programada"] - timedelta(days=WIN_BACK)
                       <= tx["fecha"] <=
                       cu["programada"] + timedelta(days=WIN_FWD))
    return amt_exact and card_ok and amt >= MIN_AUTO_SIN_KW and not en_ventana_auto


def run_matching(days=2, dry_run=False, out=None):
    out = out if out is not None else print
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA busy_timeout=5000")
    try:
        desde = date.today() - timedelta(days=days)
        cuotas = cargar_cuotas_pendientes(conn)
        txs = cargar_transacciones(conn, desde)

        pares = []          # (tx_id, cuota_id, tier, warnings)
        for tx in txs:
            for cu in cuotas:
                r = evaluar_par(tx, cu)
                if r:
                    pares.append((tx["id"], cu["id"], r[0], r[1]))

        by_tx, by_cu = {}, {}
        for p in pares:
            by_tx.setdefault(p[0], []).append(p)
            by_cu.setdefault(p[1], []).append(p)

        tx_map = {t["id"]: t for t in txs}
        cu_map = {c["id"]: c for c in cuotas}
        matched_tx, matched_cu = set(), set()
        n_match = 0

        # Ejecutar en orden cronológico para que el catch-up encadene cuotas
        for tx in txs:
            cands = [p for p in by_tx.get(tx["id"], []) if p[1] not in matched_cu]
            uniques = [p for p in cands if len(by_cu.get(p[1], [])) == 1]
            if len(cands) == 1 and uniques:
                _, cid, tier, warns = cands[0]
                cu = cu_map[cid]
                extra = f" [{' · '.join(warns)}]" if warns else ""
                out(f"CUOTA-MATCH {tx['fecha']} ${abs(tx['monto']):.2f} "
                    f"{cu['nombre']} (cuota #{cu['num_cuota']}, prog {cu['programada']}) "
                    f"← tx#{tx['id']} tier {tier}{extra}")
                if not dry_run:
                    conn.execute(
                        "UPDATE cuotas_pago SET fecha_pago=?, transaccion_id=? "
                        "WHERE id=? AND fecha_pago IS NULL",
                        (str(tx["fecha"]), tx["id"], cid))
                if cu["tipo"] == "recurrente":
                    base = max(tx["fecha"], cu["programada"])
                    nxt = next_dia_date(base, cu["dia_cobro"])
                    if dry_run:
                        nueva_id = -(cid)  # id sintético, no existe en DB
                    else:
                        nueva_id = conn.execute(
                            "INSERT INTO cuotas_pago (plan_id, num_cuota, fecha_programada) "
                            "VALUES (?,?,?)",
                            (cu["plan_id"], cu["num_cuota"] + 1, str(nxt))).lastrowid
                    cu_map[nueva_id] = dict(cu, id=nueva_id,
                                            num_cuota=cu["num_cuota"] + 1,
                                            programada=nxt)  # disponible para encadenar
                matched_tx.add(tx["id"])
                matched_cu.add(cid)
                n_match += 1
            elif cands:
                if len(cands) > 1:
                    detalles = "; ".join(
                        f"cuota #{cu_map[p[1]]['num_cuota']} '{cu_map[p[1]]['nombre']}' "
                        f"prog {cu_map[p[1]]['programada']} tier {p[2]}" for p in cands)
                    motivo = f"tx ambigua ({len(cands)} cuotas candidatas): {detalles}"
                else:
                    cu = cu_map[cands[0][1]]
                    n_rival = len(by_cu.get(cands[0][1], []))
                    motivo = (f"cuota #{cu['num_cuota']} '{cu['nombre']}' prog {cu['programada']} "
                              f"tiene {n_rival} transacciones candidatas — no se auto-marca")
                out(f"REVISAR-MATCH tx#{tx['id']} {tx['fecha']} ${abs(tx['monto']):.2f} "
                    f"'{tx['desc'][:45]}' — {motivo}")

        # Sugerencias con señal parcial para lo no matcheado
        cuotas_vivas = [c for c in cu_map.values() if c["id"] not in matched_cu]
        n_revisar = 0
        for tx in txs:
            if tx["id"] in matched_tx or tx["id"] in by_tx:
                continue
            for cu in cuotas_vivas:
                if senal_parcial(tx, cu):
                    razones = []
                    if cu["tipo_abono_id"] is not None and cu["tipo_abono_id"] != tx["tipo_abono_id"]:
                        razones.append(f"tarjeta difiere (plan={cu['tipo_abono_id']}, tx={tx['tipo_abono_id']})")
                    if abs(abs(tx["monto"]) - cu["monto"]) > AMOUNT_TOL:
                        razones.append(f"monto difiere (plan ${cu['monto']:.2f})")
                    if not (cu["programada"] - timedelta(days=WIN_BACK)
                            <= tx["fecha"] <= cu["programada"] + timedelta(days=WIN_FWD)):
                        razones.append(f"fuera de ventana auto (prog {cu['programada']})")
                    out(f"REVISAR-MATCH tx#{tx['id']} {tx['fecha']} ${abs(tx['monto']):.2f} "
                        f"'{tx['desc'][:45]}' ↔ {cu['nombre']} (cuota #{cu['num_cuota']}): "
                        + " · ".join(razones))
                    n_revisar += 1
                    break  # una sugerencia por tx

        if not dry_run and n_match:
            conn.commit()
        out(f"MATCH-RESUMEN matcheadas={n_match} revisar={n_revisar + sum(1 for t in txs if len(by_tx.get(t['id'], [])) > 1)}"
            + (" (dry-run)" if dry_run else ""))
        return n_match
    finally:
        conn.close()


def main():
    ap = argparse.ArgumentParser(description="Vincula transacciones con cuotas de planes recurrentes")
    ap.add_argument("--days", type=int, default=2, help="días hacia atrás a escanear (default 2)")
    ap.add_argument("--dry-run", action="store_true", help="solo reportar, no escribir")
    args = ap.parse_args()
    if args.dry_run:
        print("⚠️  DRY RUN — no se escribirá nada en la DB")
    run_matching(days=args.days, dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
