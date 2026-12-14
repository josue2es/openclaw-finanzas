"""Safety-net tests pinning data.py KPIs, totals, filters, migrations, and recurring date logic."""

import sqlite3
from datetime import date

import pandas as pd
import pytest

import data
import match_recurrentes as mr
from config import TIPO_PLAZO_FIJO, TIPO_RECURRENTE

# ── Seed DB read & KPI tests ──────────────────────────────────────────────────

def test_cargar_datos_and_catalogos(use_seed_db):
    df, ahorros = data.cargar_datos()
    assert len(df) == 2409
    assert len(ahorros) == 5
    assert "mes_año" in df.columns
    assert df["mes_año"].nunique() == 24
    assert df["mes_año"].min() == "2025-01"
    assert df["mes_año"].max() == "2026-12"
    assert pytest.approx(float(ahorros["saldo"].sum()), abs=1e-6) == 43561.50

    cats_act, abonos_act = data.cargar_catalogos(solo_activos=True)
    cats_all, abonos_all = data.cargar_catalogos(solo_activos=False)
    assert len(cats_act) == 20
    assert len(cats_all) == 21
    assert "Viajes Antiguos" not in cats_act["nombre"].tolist()
    assert "Viajes Antiguos" in cats_all["nombre"].tolist()
    assert len(abonos_act) == 7
    assert len(abonos_all) == 8
    assert "Visa Vieja" not in abonos_act["nombre"].tolist()
    assert "Visa Vieja" in abonos_all["nombre"].tolist()


def test_lookup_id(use_seed_db):
    cats, _ = data.cargar_catalogos(solo_activos=False)
    cid = data.lookup_id(cats, "Supermercado")
    assert isinstance(cid, int)
    assert cid > 0
    with pytest.raises(ValueError, match="Registro no encontrado"):
        data.lookup_id(cats, "Categoria Inexistente")


def test_aplicar_filtros_combinations(use_seed_db):
    df, _ = data.cargar_datos()

    m11 = data.aplicar_filtros(df, ["2026-11"], "Todos", "Todos")
    assert len(m11) == 103
    assert set(m11["mes_año"].unique()) == {"2026-11"}

    m11_josue = data.aplicar_filtros(df, ["2026-11"], "Josue", "Todos")
    assert set(m11_josue["quien"].unique()) == {"Josue"}
    assert len(m11_josue) < len(m11)

    m11_ing = data.aplicar_filtros(df, ["2026-11"], "Todos", "Ingresos")
    assert set(m11_ing["clasificacion"].unique()) <= {"Ingreso Recurrente", "Ingreso", "Ajuste de Ingresos"}

    m11_gas = data.aplicar_filtros(df, ["2026-11"], "Todos", "Gastos")
    assert set(m11_gas["clasificacion"].unique()) <= {"Gasto Recurrente", "Gasto", "Ajuste de Gastos"}

    all_aj = data.aplicar_filtros(df, [], "Todos", "Ajuste")
    assert set(all_aj["clasificacion"].unique()) == {"Ajuste de Ingresos", "Ajuste de Gastos"}


def test_calcular_kpis_single_month_exact(use_seed_db):
    df_todas, _ = data.cargar_datos()
    df_nov = data.aplicar_filtros(df_todas, ["2026-11"], "Todos", "Todos")
    kpis = data.calcular_kpis(df_nov, df_todas=df_todas, quien="Todos", tipo="Todos")

    assert kpis["periodo_prev"] == "2026-10"
    assert round(kpis["total_ingresos"], 2) == 7800.00
    assert round(kpis["total_egresos"], 2) == 1454.38
    assert round(kpis["balance"], 2) == 6345.62
    assert round(kpis["card_balance"], 2) == -2440.68
    assert round(kpis["all_ingresos"], 2) == 8295.43
    assert round(kpis["all_egresos"], 2) == 4403.51
    assert kpis["tasa_ahorro"] == 46.9
    assert kpis["delta_tasa_ahorro"] == -3.4
    assert kpis["delta_ingresos"] == -449.42
    assert kpis["delta_egresos"] == -165.52
    assert kpis["delta_balance"] == -283.90
    assert kpis["delta_card"] == -271.80


def test_calcular_kpis_edge_cases(use_seed_db):
    df_todas, _ = data.cargar_datos()

    # First month has no prior period -> deltas must be None
    df_first = data.aplicar_filtros(df_todas, ["2025-01"], "Todos", "Todos")
    k_first = data.calcular_kpis(df_first, df_todas=df_todas)
    assert k_first["periodo_prev"] is None
    assert k_first["delta_ingresos"] is None
    assert k_first["delta_tasa_ahorro"] is None

    # Multiple months selected -> deltas must be None
    df_multi = data.aplicar_filtros(df_todas, ["2026-10", "2026-11"], "Todos", "Todos")
    k_multi = data.calcular_kpis(df_multi, df_todas=df_todas)
    assert k_multi["periodo_prev"] is None
    assert k_multi["delta_balance"] is None

    # Positive Ajuste de Gastos must NOT count in all_egresos, and Histórico/Efectivo counts as cash
    synthetic = pd.DataFrame([
        {"mes_año": "2026-11", "monto": 1000.0, "clasificacion": "Ingreso", "metodo_pago": "Histórico/Efectivo", "quien": "Josue"},
        {"mes_año": "2026-11", "monto": -200.0, "clasificacion": "Gasto", "metodo_pago": "Efectivo", "quien": "Josue"},
        {"mes_año": "2026-11", "monto": 50.0, "clasificacion": "Ajuste de Gastos", "metodo_pago": "BAC Super", "quien": "Josue"},
        {"mes_año": "2026-11", "monto": -100.0, "clasificacion": "Gasto", "metodo_pago": "BAC Super", "quien": "Josue"},
    ])
    k_syn = data.calcular_kpis(synthetic)
    assert k_syn["total_ingresos"] == 1000.0
    assert k_syn["total_egresos"] == 200.0
    assert k_syn["balance"] == 800.0
    assert k_syn["card_balance"] == -50.0
    assert k_syn["all_ingresos"] == 1000.0
    assert k_syn["all_egresos"] == 300.0  # positive Ajuste de Gastos excluded
    assert k_syn["tasa_ahorro"] == 70.0


def test_contar_por_revisar(use_seed_db):
    df, _ = data.cargar_datos()
    assert data.contar_por_revisar(df) == 12
    assert data.contar_por_revisar(df.iloc[0:0]) == 0

    custom = pd.DataFrame([
        {"revisado": 1, "categoria": "Casa"},
        {"revisado": 0, "categoria": "Casa"},
        {"revisado": 1, "categoria": None},
        {"revisado": 1, "categoria": "   "},
    ])
    assert data.contar_por_revisar(custom) == 3


def test_contar_cuotas_mes_o_vencidas(use_seed_db):
    cuotas = data.cargar_cuotas()
    assert data.contar_cuotas_mes_o_vencidas(cuotas, ref_date=date(2026, 12, 13)) == 6
    assert data.contar_cuotas_mes_o_vencidas(cuotas, ref_date=date(2026, 11, 15)) == 0
    assert data.contar_cuotas_mes_o_vencidas(cuotas, ref_date=date(2027, 1, 10)) == 9
    assert data.contar_cuotas_mes_o_vencidas(cuotas.iloc[0:0], ref_date=date(2026, 12, 13)) == 0


def test_gastos_tech_and_sugerencias_tech(use_seed_db):
    df, _ = data.cargar_datos()
    cats, _ = data.cargar_catalogos(solo_activos=True)

    tech = data.gastos_tech(df)
    assert not tech.empty
    assert (tech["gasto"] > 0).all()
    assert set(tech["grupo_categoria"].unique()) == {"Tecnología & IA"}
    assert "proveedor" in tech.columns
    assert "OpenAI" in tech["proveedor"].values
    assert "Mi VPS Local" in tech["proveedor"].values  # fallback provider name

    sug = data.sugerencias_tech(df, cats)
    assert len(sug) == 8
    assert list(sug.columns) == [
        "id", "fecha", "descripcion", "categoria", "monto", "proveedor", "sugerida", "sugerida_id"
    ]
    # Sorted descending by fecha, id
    assert sug["fecha"].is_monotonic_decreasing


def test_cargar_planes_and_presupuestos(use_seed_db):
    planes = data.cargar_planes()
    assert len(planes) == 9
    assert set(planes["tipo"].unique()) == {TIPO_RECURRENTE, TIPO_PLAZO_FIJO}

    pres = data.cargar_presupuestos()
    assert len(pres) == 20  # active categories
    assert int((pres["monto_mensual"] > 0).sum()) == 8


# ── Recurring & installment date logic tests ──────────────────────────────────

@pytest.mark.parametrize(
    "base,n,day,expected",
    [
        (date(2026, 1, 15), 1, None, date(2026, 2, 15)),
        (date(2026, 1, 31), 1, None, date(2026, 2, 28)),
        (date(2024, 1, 31), 1, None, date(2024, 2, 29)),  # leap year
        (date(2026, 2, 28), 1, 31, date(2026, 3, 31)),    # anchor preserved
        (date(2026, 12, 15), 1, None, date(2027, 1, 15)), # year rollover
        (date(2026, 11, 30), 2, 31, date(2027, 1, 31)),
        (date(2026, 2, 10), 0, 31, date(2026, 2, 28)),
    ],
)
def test_add_months(base, n, day, expected):
    assert data._add_months(base, n, day=day) == expected


@pytest.mark.parametrize(
    "base,dia_cobro,expected",
    [
        (date(2026, 3, 10), 15, date(2026, 3, 15)),  # before billing day -> same month
        (date(2026, 3, 15), 15, date(2026, 4, 15)),  # on billing day -> next month
        (date(2026, 3, 20), 15, date(2026, 4, 15)),  # after billing day -> next month
        (date(2026, 1, 31), 31, date(2026, 2, 28)),  # month-end clamp non-leap
        (date(2026, 2, 28), 31, date(2026, 3, 31)),  # restore to 31st
        (date(2024, 1, 31), 31, date(2024, 2, 29)),  # leap year Feb 29
        (date(2026, 12, 20), 10, date(2027, 1, 10)), # year rollover
    ],
)
def test_next_dia_date_and_match_recurrentes_parity(base, dia_cobro, expected):
    assert data._next_dia_date(base, dia_cobro) == expected
    assert mr.next_dia_date(base, dia_cobro) == expected


def test_crear_plan_and_marcar_cuota_pagada_plazo_fijo(writable_seed_db):
    cats, abonos = data.cargar_catalogos(solo_activos=True)
    cat_id = data.lookup_id(cats, "Casa")
    abono_id = data.lookup_id(abonos, "Cusca Platinum")

    data.crear_plan(
        nombre="Sofá Nuevo",
        monto_total=300.0,
        num_cuotas=3,
        monto_cuota=100.0,
        fecha_inicio=date(2026, 1, 31),
        tipo_abono_id=abono_id,
        categoria_id=cat_id,
        clasificacion="Gasto Recurrente",
        quien="Josue",
        tipo=TIPO_PLAZO_FIJO,
        auto_pago=False,
    )

    cuotas = data.cargar_cuotas()
    sofa = cuotas[cuotas["plan_nombre"] == "Sofá Nuevo"].sort_values("num_cuota")
    assert sofa["fecha_programada"].tolist() == ["2026-01-31", "2026-02-28", "2026-03-31"]

    first = sofa.iloc[0]
    data.marcar_cuota_pagada(
        cuota_id=int(first["id"]),
        plan_id=int(first["plan_id"]),
        plan_nombre=str(first["plan_nombre"]),
        plan_tipo=TIPO_PLAZO_FIJO,
        num_cuota=1,
        num_cuotas=3,
        monto_cuota=100.0,
        fecha_pago="2026-01-31",
        fecha_programada="2026-01-31",
        categoria_id=cat_id,
        tipo_abono_id=abono_id,
        clasificacion="Gasto Recurrente",
        quien="Josue",
    )

    df_tx, _ = data.cargar_datos()
    created = df_tx[df_tx["descripcion"] == "Sofá Nuevo · Pago 1/3"]
    assert len(created) == 1
    assert float(created.iloc[0]["monto"]) == -100.0
    assert int(created.iloc[0]["revisado"]) == 1

    remaining = data.cargar_cuotas()
    assert len(remaining[remaining["plan_nombre"] == "Sofá Nuevo"]) == 2


def test_crear_plan_and_marcar_cuota_pagada_recurrente_dates(writable_seed_db):
    cats, abonos = data.cargar_catalogos(solo_activos=True)
    cat_id = data.lookup_id(cats, "Entretenimiento")
    abono_id = data.lookup_id(abonos, "BAC Black")

    data.crear_plan(
        nombre="TestSub31",
        monto_total=0.0,
        num_cuotas=0,
        monto_cuota=19.99,
        fecha_inicio=date(2026, 1, 31),
        tipo_abono_id=abono_id,
        categoria_id=cat_id,
        clasificacion="Gasto Recurrente",
        quien="Josue",
        tipo=TIPO_RECURRENTE,
        auto_pago=True,
    )

    # 1. Early payment (Jan 25 for Jan 31 cuota) -> next cuota must be Feb 28 (NOT Jan 31 again!)
    cu1 = data.cargar_cuotas().query("plan_nombre == 'TestSub31'").iloc[0]
    data.marcar_cuota_pagada(
        cuota_id=int(cu1["id"]),
        plan_id=int(cu1["plan_id"]),
        plan_nombre="TestSub31",
        plan_tipo=TIPO_RECURRENTE,
        num_cuota=int(cu1["num_cuota"]),
        num_cuotas=0,
        monto_cuota=19.99,
        fecha_pago="2026-01-25",
        fecha_programada=str(cu1["fecha_programada"]),
        categoria_id=cat_id,
        tipo_abono_id=abono_id,
        clasificacion="Gasto Recurrente",
        quien="Josue",
    )
    cu2 = data.cargar_cuotas().query("plan_nombre == 'TestSub31'").iloc[0]
    assert cu2["fecha_programada"] == "2026-02-28"
    assert int(cu2["num_cuota"]) == 2

    # 2. Stale catch-up payment (paid May 10 for Feb 28 cuota) -> jumps to May 31, not Mar 31
    data.marcar_cuota_pagada(
        cuota_id=int(cu2["id"]),
        plan_id=int(cu2["plan_id"]),
        plan_nombre="TestSub31",
        plan_tipo=TIPO_RECURRENTE,
        num_cuota=int(cu2["num_cuota"]),
        num_cuotas=0,
        monto_cuota=19.99,
        fecha_pago="2026-05-10",
        fecha_programada=str(cu2["fecha_programada"]),
        categoria_id=cat_id,
        tipo_abono_id=abono_id,
        clasificacion="Gasto Recurrente",
        quien="Josue",
        crear_transaccion=False,
    )
    cu3 = data.cargar_cuotas().query("plan_nombre == 'TestSub31'").iloc[0]
    assert cu3["fecha_programada"] == "2026-05-31"
    assert int(cu3["num_cuota"]) == 3


def test_init_planes_tables_migrates_legacy_db(tmp_path, monkeypatch):
    import config

    legacy_db = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(legacy_db))
    conn.executescript(
        """
        CREATE TABLE tipos_abono (id INTEGER PRIMARY KEY, nombre TEXT, tipo TEXT, alias TEXT, activo INTEGER DEFAULT 1);
        CREATE TABLE categorias (id INTEGER PRIMARY KEY, nombre TEXT, activo INTEGER DEFAULT 1);
        CREATE TABLE transacciones (
            id INTEGER PRIMARY KEY, fecha TEXT, monto REAL, clasificacion TEXT,
            descripcion TEXT, quien TEXT, tipo_abono_id INTEGER, categoria_id INTEGER, periodo TEXT
        );
        CREATE TABLE ahorros (id INTEGER PRIMARY KEY, nombre TEXT, banco TEXT, tipo_cuenta TEXT, saldo REAL, fecha_actualizacion TEXT);
        INSERT INTO categorias (id, nombre, activo) VALUES (1, 'Supermercado', 1);
        INSERT INTO tipos_abono (id, nombre, tipo, alias, activo) VALUES (1, 'Efectivo', 'efectivo', 'ef', 1);
        INSERT INTO transacciones (id, fecha, monto, clasificacion, descripcion, quien, tipo_abono_id, categoria_id, periodo)
            VALUES (1, '2026-11-01', -50.0, 'Gasto', 'Compra', 'Josue', 1, 1, '2026-11');
        """
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(config, "DB_PATH", legacy_db)
    monkeypatch.setattr(data, "DB_PATH", legacy_db)
    data.limpiar_cache()

    data.init_planes_tables()
    # Second call must be idempotent
    data.init_planes_tables()

    conn = sqlite3.connect(str(legacy_db))
    tx_cols = {r[1] for r in conn.execute("PRAGMA table_info(transacciones)").fetchall()}
    cat_cols = {r[1] for r in conn.execute("PRAGMA table_info(categorias)").fetchall()}
    assert "periodo" not in tx_cols
    assert "revisado" in tx_cols
    assert "grupo" in cat_cols
    # Pre-existing categorized row must have been backfilled to revisado=1
    assert conn.execute("SELECT revisado FROM transacciones WHERE id=1").fetchone()[0] == 1
    # 6 tech categories seeded
    tech_count = conn.execute("SELECT COUNT(*) FROM categorias WHERE grupo='Tecnología & IA'").fetchone()[0]
    assert tech_count == 6
    conn.close()


# ── match_recurrentes pure matching tests ─────────────────────────────────────

def test_match_recurrentes_evaluar_par_and_senal_parcial():
    cu = {
        "id": 1,
        "plan_id": 10,
        "num_cuota": 2,
        "programada": date(2026, 11, 18),
        "nombre": "Netflix",
        "monto": 15.99,
        "dia_cobro": 18,
        "tipo_abono_id": 3,
        "clasificacion": "Gasto Recurrente",
        "tipo": "recurrente",
        "es_ingreso": False,
        "keywords": mr.keywords_for("Netflix"),
    }

    # Tier A: exact amount + same card + keyword (required when < 50)
    tx_a = {"id": 101, "fecha": date(2026, 11, 19), "monto": -15.99, "desc": "NETFLIX.COM", "ndesc": "netflix.com", "tipo_abono_id": 3}
    assert mr.evaluar_par(tx_a, cu) == ("A", [])

    # Below MIN_AUTO_SIN_KW without keyword -> rejected to avoid false positives
    tx_no_kw = {"id": 102, "fecha": date(2026, 11, 19), "monto": -15.99, "desc": "TIENDA RANDOM", "ndesc": "tienda random", "tipo_abono_id": 3}
    assert mr.evaluar_par(tx_no_kw, cu) is None

    # Tier B: keyword + same card + amount within ratio
    tx_b = {"id": 103, "fecha": date(2026, 11, 19), "monto": -18.50, "desc": "NETFLIX.COM", "ndesc": "netflix.com", "tipo_abono_id": 3}
    tier, warns = mr.evaluar_par(tx_b, cu)
    assert tier == "B"
    assert warns

    # Tier C: exact amount + keyword + different card
    tx_c = {"id": 104, "fecha": date(2026, 11, 19), "monto": -15.99, "desc": "NETFLIX.COM", "ndesc": "netflix.com", "tipo_abono_id": 5}
    tier, warns = mr.evaluar_par(tx_c, cu)
    assert tier == "C"
    assert "tarjeta difiere" in warns[0]

    # Partial signal: keyword + different card + different amount (not auto-match, but flagged)
    tx_partial = {"id": 105, "fecha": date(2026, 11, 19), "monto": -19.00, "desc": "NETFLIX.COM", "ndesc": "netflix.com", "tipo_abono_id": 5}
    assert mr.evaluar_par(tx_partial, cu) is None
    assert mr.senal_parcial(tx_partial, cu) is True


def test_match_recurrentes_rival_tx_revisar_count(tmp_path, monkeypatch):
    # Two rival transactions matching the same pending cuota must both be logged
    # as REVISAR-MATCH and counted in MATCH-RESUMEN revisar=2 (not 0).
    db_file = tmp_path / "match_test.db"
    today = date.today().isoformat()
    conn = sqlite3.connect(str(db_file))
    conn.executescript(
        f"""
        CREATE TABLE planes_pago (
            id INTEGER PRIMARY KEY, nombre TEXT, monto_cuota REAL, dia_cobro INTEGER,
            tipo_abono_id INTEGER, clasificacion TEXT, tipo TEXT, activo INTEGER
        );
        CREATE TABLE cuotas_pago (
            id INTEGER PRIMARY KEY, plan_id INTEGER, num_cuota INTEGER,
            fecha_programada TEXT, fecha_pago TEXT, transaccion_id INTEGER
        );
        CREATE TABLE transacciones (
            id INTEGER PRIMARY KEY, fecha TEXT, monto REAL, descripcion TEXT,
            tipo_abono_id INTEGER, clasificacion TEXT
        );
        INSERT INTO planes_pago VALUES (1, 'Netflix', 15.99, 15, 3, 'Gasto Recurrente', 'recurrente', 1);
        INSERT INTO cuotas_pago VALUES (10, 1, 1, '{today}', NULL, NULL);
        INSERT INTO transacciones VALUES (101, '{today}', -15.99, 'NETFLIX.COM', 3, 'Gasto Recurrente');
        INSERT INTO transacciones VALUES (102, '{today}', -15.99, 'NETFLIX.COM', 3, 'Gasto Recurrente');
        """
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(mr, "DB_PATH", str(db_file))
    lines = []
    matched = mr.run_matching(days=2, dry_run=True, out=lines.append)
    assert matched == 0
    revisar_lines = [line for line in lines if line.startswith("REVISAR-MATCH")]
    assert len(revisar_lines) == 2
    assert any("MATCH-RESUMEN matcheadas=0 revisar=2 (dry-run)" in line for line in lines)
