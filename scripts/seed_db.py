#!/usr/bin/env python3
"""Generate a deterministic throwaway SQLite database for testing and benchmarking.

Builds the full schema described in README.md with realistic fake household finance
data (~2,400 transactions across 24 months: 2025-01 through 2026-12), savings accounts,
budgets, recurring subscriptions, and fixed-term installment plans.

Usage:
    uv run python scripts/seed_db.py --output /tmp/finanzas_seed.db
    uv run python scripts/seed_db.py --output /tmp/finanzas_seed.db --count 2400
"""

import argparse
import calendar
import os
import random
import sqlite3
import sys
from datetime import date
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tecnologia import (
    CAT_HOSTING,
    CAT_IA_API,
    CAT_IA_SUSCRIPCIONES,
    CAT_SOFTWARE,
    CAT_TTS,
    CAT_VOZ,
    TECH_GRUPO,
)

# Fixed 24-month window ending Dec 2026 so generated data is reproducible.
START_YEAR = 2025
START_MONTH = 1
NUM_MONTHS = 24
END_DAY_LAST_MONTH = 13  # 2026-12-13


def _months_window() -> list[tuple[int, int]]:
    months = []
    y, m = START_YEAR, START_MONTH
    for _ in range(NUM_MONTHS):
        months.append((y, m))
        m += 1
        if m > 12:
            m = 1
            y += 1
    return months


def _add_months(d: date, n: int, day: int | None = None) -> date:
    month = d.month + n
    year = d.year + (month - 1) // 12
    month = ((month - 1) % 12) + 1
    clamped = min(day or d.day, calendar.monthrange(year, month)[1])
    return date(year, month, clamped)


def build_seed_db(db_path: str | Path, target_transactions: int = 2400, seed: int = 42) -> dict:
    """Create a fresh SQLite DB at `db_path` populated with deterministic fake data."""
    out = Path(db_path).resolve()
    if out.name == "finanzas.db":
        raise ValueError("Refusing to write to a file named 'finanzas.db'; use a throwaway filename.")

    out.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-wal", "-shm"):
        p = Path(f"{out}{suffix}")
        if p.exists():
            p.unlink()

    rng = random.Random(seed)
    conn = sqlite3.connect(str(out))
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA foreign_keys = ON")

        # Base tables from README.md (plus tables/columns managed by init_planes_tables)
        conn.executescript(
            """
            CREATE TABLE tipos_abono (
                id     INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre TEXT    NOT NULL,
                tipo   TEXT,
                alias  TEXT,
                activo INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE categorias (
                id     INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre TEXT    NOT NULL,
                activo INTEGER NOT NULL DEFAULT 1,
                grupo  TEXT
            );
            CREATE TABLE transacciones (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                fecha         TEXT    NOT NULL,
                monto         REAL    NOT NULL,
                clasificacion TEXT    NOT NULL,
                descripcion   TEXT,
                quien         TEXT,
                tipo_abono_id INTEGER,
                categoria_id  INTEGER,
                sheet_ref     TEXT,
                revisado      INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY(tipo_abono_id) REFERENCES tipos_abono(id),
                FOREIGN KEY(categoria_id)  REFERENCES categorias(id)
            );
            CREATE TABLE ahorros (
                id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre              TEXT NOT NULL,
                banco               TEXT,
                tipo_cuenta         TEXT,
                saldo               REAL NOT NULL DEFAULT 0,
                fecha_actualizacion TEXT
            );
            CREATE TABLE planes_pago (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre        TEXT    NOT NULL,
                monto_total   REAL    NOT NULL DEFAULT 0,
                num_cuotas    INTEGER NOT NULL DEFAULT 0,
                monto_cuota   REAL    NOT NULL,
                dia_cobro     INTEGER NOT NULL,
                fecha_inicio  TEXT    NOT NULL,
                tipo_abono_id INTEGER,
                categoria_id  INTEGER,
                clasificacion TEXT    NOT NULL DEFAULT 'Gasto Recurrente',
                quien         TEXT,
                tipo          TEXT             DEFAULT 'plazo_fijo',
                auto_pago     INTEGER NOT NULL DEFAULT 0,
                activo        INTEGER NOT NULL DEFAULT 1,
                FOREIGN KEY(tipo_abono_id) REFERENCES tipos_abono(id),
                FOREIGN KEY(categoria_id)  REFERENCES categorias(id)
            );
            CREATE TABLE cuotas_pago (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                plan_id          INTEGER NOT NULL,
                num_cuota        INTEGER NOT NULL,
                fecha_programada TEXT    NOT NULL,
                fecha_pago       TEXT,
                transaccion_id   INTEGER,
                FOREIGN KEY(plan_id)        REFERENCES planes_pago(id),
                FOREIGN KEY(transaccion_id) REFERENCES transacciones(id)
            );
            CREATE TABLE presupuestos (
                categoria_id  INTEGER PRIMARY KEY,
                monto_mensual REAL    NOT NULL DEFAULT 0,
                FOREIGN KEY(categoria_id) REFERENCES categorias(id)
            );
            """
        )

        # ── Payment methods (tipos_abono) ─────────────────────────────────────
        metodos_spec = [
            ("Efectivo", "efectivo", "ef", 1),
            ("Histórico/Efectivo", "efectivo", "hef", 1),
            ("BAC Super", "tarjeta", "bacs", 1),
            ("BAC Black", "tarjeta", "bacb", 1),
            ("Cusca Platinum", "tarjeta", "cuscap", 1),
            ("Agrícola Black", "tarjeta", "agrib", 1),
            ("Promerica Platinum", "tarjeta", "promp", 1),
            ("Visa Vieja", "tarjeta", "vv", 0),
        ]
        conn.executemany(
            "INSERT INTO tipos_abono (nombre, tipo, alias, activo) VALUES (?, ?, ?, ?)",
            metodos_spec,
        )
        abono_id = {
            name: cid for cid, name in conn.execute("SELECT id, nombre FROM tipos_abono").fetchall()
        }

        # ── Categories ────────────────────────────────────────────────────────
        cats_spec = [
            ("Alimentación", 1, None),
            ("Supermercado", 1, None),
            ("Restaurantes", 1, None),
            ("Transporte", 1, None),
            ("Casa", 1, None),
            ("Servicios", 1, None),
            ("Medicina/Salud", 1, None),
            ("Entretenimiento", 1, None),
            ("Personal", 1, None),
            ("Pagos", 1, None),
            ("Mascotas", 1, None),
            ("Nómina", 1, None),
            ("Otros", 1, None),
            ("Viajes Antiguos", 0, None),
            (CAT_IA_SUSCRIPCIONES, 1, TECH_GRUPO),
            (CAT_IA_API, 1, TECH_GRUPO),
            (CAT_HOSTING, 1, TECH_GRUPO),
            (CAT_VOZ, 1, TECH_GRUPO),
            (CAT_TTS, 1, TECH_GRUPO),
            (CAT_SOFTWARE, 1, TECH_GRUPO),
            ("Dominios", 1, TECH_GRUPO),
        ]
        conn.executemany(
            "INSERT INTO categorias (nombre, activo, grupo) VALUES (?, ?, ?)",
            cats_spec,
        )
        cat_id = {
            name: cid for cid, name in conn.execute("SELECT id, nombre FROM categorias").fetchall()
        }

        # ── Transactions across 24 months ─────────────────────────────────────
        months = _months_window()
        tx_rows: list[tuple] = []

        # Merchants per category (category, descriptions, min_amt, max_amt, preferred_methods)
        card_methods = [
            "BAC Super",
            "BAC Black",
            "Cusca Platinum",
            "Agrícola Black",
            "Promerica Platinum",
        ]
        regular_merchants = [
            ("Supermercado", ["Super Selectos", "PriceSmart despensa", "Walmart mercado", "La Despensa"], 22.0, 145.0, card_methods),
            ("Restaurantes", ["Starbucks café", "La Pampa almuerzo", "Pizza Hut", "Pollo Campero", "Casa Fuego cena", "Sushi Itto"], 6.5, 58.0, card_methods + ["Efectivo"]),
            ("Alimentación", ["Panadería San Martín", "Frutas y verduras mercado", "Café local"], 4.0, 28.0, ["Efectivo", "BAC Super"]),
            ("Transporte", ["Gasolinera Texaco", "Gasolinera Uno", "Uber viaje", "Estacionamiento centro"], 3.5, 48.0, card_methods + ["Efectivo"]),
            ("Medicina/Salud", ["Farmavalue medicamentos", "Laboratorio Analiza", "Consulta dental", "Farmacia Económica"], 9.0, 85.0, card_methods),
            ("Entretenimiento", ["Cinépolis boletos", "Steam Store", "Nintendo eShop", "Spotify Family", "Netflix"], 8.99, 45.0, card_methods),
            ("Casa", ["Ferretería Freund", "Vidrí hogar", "Limpieza hogar"], 12.0, 95.0, card_methods + ["Efectivo"]),
            ("Personal", ["VIP Fitness mensual", "Barbería", "Ropa almacén", "Librería"], 14.0, 75.0, card_methods + ["Efectivo"]),
            ("Mascotas", ["Veterinaria Mascota Feliz", "Alimento perro"], 15.0, 55.0, card_methods),
            ("Otros", ["Compra variada", "Envío paquetería", "Regalo cumpleaños"], 8.0, 60.0, card_methods + ["Efectivo"]),
        ]

        tech_entries = [
            (CAT_IA_SUSCRIPCIONES, "ChatGPT Plus subscription", 20.00, "BAC Black"),
            (CAT_IA_SUSCRIPCIONES, "Claude Pro monthly", 20.00, "Agrícola Black"),
            (CAT_IA_SUSCRIPCIONES, "Cursor Pro plan", 20.00, "BAC Black"),
            (CAT_IA_API, "OpenAI API usage", (8.50, 42.00), "BAC Black"),
            (CAT_IA_API, "Anthropic API credits", (10.00, 55.00), "Agrícola Black"),
            (CAT_IA_API, "OpenRouter API top-up", (5.00, 25.00), "Cusca Platinum"),
            (CAT_HOSTING, "Hetzner Cloud VPS", 14.89, "Promerica Platinum"),
            (CAT_HOSTING, "Cloudflare Workers", 5.00, "BAC Black"),
            (CAT_VOZ, "Twilio Voice usage", (4.50, 18.00), "BAC Black"),
            (CAT_TTS, "ElevenLabs Creator", 11.00, "Agrícola Black"),
            (CAT_SOFTWARE, "GitHub Pro", 4.00, "BAC Black"),
            ("Dominios", "Namecheap — renovacion dominio", 12.98, "Promerica Platinum"),
            (CAT_HOSTING, "Mi VPS Local — factura mensual", 9.99, "BAC Super"),
        ]

        # Misclassified tech expenses (placed in Otros / Pagos) so sugerencias_tech is populated
        misclassified_tech = [
            ("OPENAI API BILLING", 18.40, "Otros", "BAC Black"),
            ("HETZNER ONLINE GMBH", 16.20, "Pagos", "Promerica Platinum"),
            ("ELEVENLABS.IO AUDIO", 22.00, "Otros", "Agrícola Black"),
            ("TWILIO INC VOICE", 12.75, "Pagos", "BAC Black"),
            ("PERPLEXITY PRO SUB", 20.00, "Otros", "Cusca Platinum"),
            ("VERCEL PRO HOSTING", 20.00, "Pagos", "BAC Black"),
            ("DEEPGRAM SPEECH API", 9.50, "Otros", "BAC Black"),
            ("SUPABASE PRO PLAN", 25.00, "Pagos", "Agrícola Black"),
        ]

        def add_tx(
            y: int,
            m: int,
            day: int,
            monto: float,
            clasificacion: str,
            descripcion: str,
            quien: str,
            metodo: str,
            categoria: str | None,
            revisado: int = 1,
        ):
            max_day = END_DAY_LAST_MONTH if (y == 2026 and m == 12) else calendar.monthrange(y, m)[1]
            clamped_day = min(max(1, day), max_day)
            fecha = f"{y:04d}-{m:02d}-{clamped_day:02d}"
            cid = cat_id[categoria] if categoria is not None else None
            tx_rows.append(
                (
                    fecha,
                    round(monto, 2),
                    clasificacion,
                    descripcion,
                    quien,
                    abono_id[metodo],
                    cid,
                    None,
                    revisado,
                )
            )

        # Estimate fixed transactions per month so random fill hits ~target_transactions
        # Fixed per month: 4 payroll + 4 utilities/recurring + 8 tech = 16; occasional extras ~2
        per_month_target = max(20, target_transactions // NUM_MONTHS)

        for idx, (y, m) in enumerate(months):
            is_last = idx == NUM_MONTHS - 1

            # Payroll (biweekly) for Josue and Daniela
            add_tx(y, m, 1, 2250.00, "Ingreso Recurrente", "Nómina quincena 1", "Josue", "Efectivo", "Nómina")
            add_tx(y, m, 2, 1650.00, "Ingreso Recurrente", "Nómina quincena 1", "Daniela", "Efectivo", "Nómina")
            if not is_last:
                add_tx(y, m, 15, 2250.00, "Ingreso Recurrente", "Nómina quincena 2", "Josue", "Efectivo", "Nómina")
                add_tx(y, m, 16, 1650.00, "Ingreso Recurrente", "Nómina quincena 2", "Daniela", "Efectivo", "Nómina")

            # Occasional extra cash/freelance income and adjustments
            if idx % 3 == 0:
                add_tx(y, m, 10, round(rng.uniform(120.0, 480.0), 2), "Ingreso", "Consultoría freelance", "Josue", "Histórico/Efectivo", "Otros")
            if idx % 4 == 1:
                add_tx(y, m, 11, round(rng.uniform(15.0, 65.0), 2), "Ajuste de Ingresos", "Reembolso cashback", "Josue", "Efectivo", "Otros")
            if idx % 4 == 2:
                # Positive Ajuste de Gastos reversal (critical edge case in KPIs & charts)
                add_tx(y, m, 12, round(rng.uniform(10.0, 40.0), 2), "Ajuste de Gastos", "Reversión cobro duplicado", "Josue", "BAC Super", "Otros")
            if idx % 4 == 3:
                add_tx(y, m, 12, -round(rng.uniform(8.0, 25.0), 2), "Ajuste de Gastos", "Ajuste comisión bancaria", "Daniela", "Cusca Platinum", "Pagos")

            # Fixed monthly recurring bills
            add_tx(y, m, 5, -650.00, "Gasto Recurrente", "Alquiler vivienda", "Josue", "Efectivo", "Casa")
            add_tx(y, m, 8, -round(rng.uniform(48.0, 72.0), 2), "Gasto Recurrente", "AES CLESA energía eléctrica", "Josue", "BAC Super", "Servicios")
            add_tx(y, m, 9, -45.99, "Gasto Recurrente", "Claro Hogar internet fibra", "Josue", "Cusca Platinum", "Servicios")
            add_tx(y, m, 10, -round(rng.uniform(16.0, 24.0), 2), "Gasto Recurrente", "ANDA agua potable", "Daniela", "Efectivo", "Servicios")
            if not is_last:
                add_tx(y, m, 18, -15.99, "Gasto Recurrente", "Netflix · plan familiar", "Josue", "BAC Black", "Entretenimiento")
                add_tx(y, m, 22, -12.99, "Gasto Recurrente", "Spotify · plan duo", "Daniela", "Promerica Platinum", "Entretenimiento")

            # Card payment pair (double entry: cash out + card credit)
            if not is_last:
                pay_amt = round(rng.uniform(350.0, 750.0), 2)
                add_tx(y, m, 25, -pay_amt, "Gasto", f"Pago a BAC Black · Transfer365 {m:02d}-25", "Josue", "Efectivo", "Pagos")
                add_tx(y, m, 25, pay_amt, "Ingreso", f"Abono BAC Black · Transfer365 {m:02d}-25", "Josue", "BAC Black", "Pagos")

            # Tecnología & IA monthly entries
            for t_idx, (t_cat, t_desc, t_amt, t_met) in enumerate(tech_entries):
                # Keep some items monthly and some periodic so provider × month table has realistic gaps
                if t_idx in (5, 8, 11, 12) and (idx + t_idx) % 2 == 1:
                    continue
                if is_last and t_idx > 7:
                    continue
                amt = round(rng.uniform(*t_amt), 2) if isinstance(t_amt, tuple) else t_amt
                day = 3 + (t_idx * 2) % 24
                if is_last and day > END_DAY_LAST_MONTH:
                    day = (day % END_DAY_LAST_MONTH) + 1
                add_tx(y, m, day, -amt, "Gasto Recurrente" if not isinstance(t_amt, tuple) else "Gasto", t_desc, "Josue", t_met, t_cat)

            # One misclassified tech expense every 3 months
            if idx % 3 == 1:
                m_desc, m_amt, m_cat, m_met = misclassified_tech[(idx // 3) % len(misclassified_tech)]
                add_tx(y, m, 11, -m_amt, "Gasto", m_desc, "Josue", m_met, m_cat)

            # A few historical archived category & payment method rows in 2025
            if y == 2025 and m in (3, 7):
                add_tx(y, m, 14, -185.50, "Gasto", "Hotel playa fin de semana", "Daniela", "Visa Vieja", "Viajes Antiguos")

            # Random everyday transactions to hit target density
            month_budget_rows = (per_month_target // 2) if is_last else per_month_target
            existing_this_month = 22 if not is_last else 14
            extra_needed = max(5, month_budget_rows - existing_this_month)

            for j in range(extra_needed):
                cat_name, descs, lo, hi, mets = rng.choice(regular_merchants)
                desc = rng.choice(descs)
                amt = round(rng.uniform(lo, hi), 2)
                met = rng.choice(mets)
                quien = "Josue" if rng.random() < 0.62 else "Daniela"
                max_d = END_DAY_LAST_MONTH if is_last else calendar.monthrange(y, m)[1]
                day = rng.randint(1, max_d)

                # Make some recent transactions unreviewed (revisado=0) or uncategorized
                revisado = 1
                final_cat: str | None = cat_name
                if (y == 2026 and m == 12 and j < 8) or (y == 2026 and m == 11 and j < 4):
                    revisado = 0
                if y == 2026 and m == 12 and j in (0, 1):
                    final_cat = None

                add_tx(y, m, day, -amt, "Gasto", desc, quien, met, final_cat, revisado=revisado)

        conn.executemany(
            """
            INSERT INTO transacciones
                (fecha, monto, clasificacion, descripcion, quien, tipo_abono_id, categoria_id, sheet_ref, revisado)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            tx_rows,
        )

        # ── Savings accounts (ahorros) ────────────────────────────────────────
        ahorros_spec = [
            ("Fondo de Emergencia", "Banco Agrícola", "Ahorro", 12500.75, "2026-12-01"),
            ("Cuenta Ahorro Principal", "BAC Credomatic", "Ahorro", 8420.50, "2026-12-05"),
            ("Inversión ETF S&P 500", "Interactive Brokers", "Inversión", 18350.00, "2026-12-10"),
            ("Cuenta Corriente Hogar", "Banco Promerica", "Corriente", 2340.25, "2026-12-12"),
            ("Reserva Viajes", "Banco Cuscatlán", "Ahorro", 1950.00, "2026-11-28"),
        ]
        conn.executemany(
            "INSERT INTO ahorros (nombre, banco, tipo_cuenta, saldo, fecha_actualizacion) VALUES (?, ?, ?, ?, ?)",
            ahorros_spec,
        )

        # ── Budgets (presupuestos) ────────────────────────────────────────────
        # Chosen so 2026-11 has a mix of ok (<80%), alerta (80-100%), and excedido (>100%)
        presupuestos_spec = [
            ("Supermercado", 700.00),
            ("Restaurantes", 220.00),
            ("Transporte", 260.00),
            ("Casa", 900.00),
            ("Servicios", 160.00),
            ("Entretenimiento", 150.00),
            ("Medicina/Salud", 250.00),
            (CAT_IA_API, 90.00),
        ]
        conn.executemany(
            "INSERT INTO presupuestos (categoria_id, monto_mensual) VALUES (?, ?)",
            [(cat_id[name], cap) for name, cap in presupuestos_spec],
        )

        # ── Plans & cuotas (planes_pago + cuotas_pago) ────────────────────────
        def insert_plan(
            nombre: str,
            monto_total: float,
            num_cuotas: int,
            monto_cuota: float,
            dia_cobro: int,
            fecha_inicio: str,
            metodo: str,
            categoria: str,
            clasificacion: str,
            quien: str,
            tipo: str,
            auto_pago: int,
            activo: int,
            cuotas: list[tuple[int, str, str | None]],
        ):
            cur = conn.execute(
                """
                INSERT INTO planes_pago
                    (nombre, monto_total, num_cuotas, monto_cuota, dia_cobro, fecha_inicio,
                     tipo_abono_id, categoria_id, clasificacion, quien, tipo, auto_pago, activo)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    nombre,
                    monto_total,
                    num_cuotas,
                    monto_cuota,
                    dia_cobro,
                    fecha_inicio,
                    abono_id[metodo],
                    cat_id[categoria],
                    clasificacion,
                    quien,
                    tipo,
                    auto_pago,
                    activo,
                ),
            )
            pid = cur.lastrowid
            conn.executemany(
                "INSERT INTO cuotas_pago (plan_id, num_cuota, fecha_programada, fecha_pago, transaccion_id) VALUES (?, ?, ?, ?, NULL)",
                [(pid, n, fprog, fpago) for n, fprog, fpago in cuotas],
            )

        # Active recurrente plans (some due in 2026-12, some in 2027-01, one dia_cobro=31)
        insert_plan(
            "Netflix", 0, 0, 15.99, 18, "2026-01-18", "BAC Black", "Entretenimiento",
            "Gasto Recurrente", "Josue", "recurrente", 1, 1,
            [(1, "2026-11-18", "2026-11-18"), (2, "2026-12-18", None)],
        )
        insert_plan(
            "Spotify Duo", 0, 0, 12.99, 22, "2026-01-22", "Promerica Platinum", "Entretenimiento",
            "Gasto Recurrente", "Daniela", "recurrente", 1, 1,
            [(1, "2026-11-22", "2026-11-22"), (2, "2026-12-22", None)],
        )
        insert_plan(
            "Claude Pro", 0, 0, 20.00, 31, "2026-01-31", "Agrícola Black", CAT_IA_SUSCRIPCIONES,
            "Gasto Recurrente", "Josue", "recurrente", 0, 1,
            [(1, "2026-11-30", "2026-11-30"), (2, "2026-12-31", None)],
        )
        insert_plan(
            "Alquiler vivienda", 0, 0, 650.00, 5, "2026-01-05", "Efectivo", "Casa",
            "Gasto Recurrente", "Josue", "recurrente", 0, 1,
            [(1, "2026-12-05", "2026-12-05"), (2, "2027-01-05", None)],
        )
        insert_plan(
            "Nómina Josue", 0, 0, 2250.00, 15, "2026-01-15", "Efectivo", "Nómina",
            "Ingreso Recurrente", "Josue", "recurrente", 0, 1,
            [(1, "2026-12-15", None)],
        )

        # Active plazo_fijo plans (partially paid)
        tv_start = date(2026, 7, 15)
        tv_cuotas = [
            (i + 1, str(_add_months(tv_start, i)), str(_add_months(tv_start, i)) if i < 5 else None)
            for i in range(12)
        ]
        insert_plan(
            "TV Samsung 65", 1200.00, 12, 100.00, 15, "2026-07-15", "Cusca Platinum", "Casa",
            "Gasto Recurrente", "Josue", "plazo_fijo", 0, 1, tv_cuotas,
        )

        laptop_start = date(2026, 10, 10)
        laptop_cuotas = [
            (i + 1, str(_add_months(laptop_start, i)), str(_add_months(laptop_start, i)) if i < 2 else None)
            for i in range(6)
        ]
        insert_plan(
            "Laptop Trabajo", 900.00, 6, 150.00, 10, "2026-10-10", "BAC Super", CAT_SOFTWARE,
            "Gasto Recurrente", "Josue", "plazo_fijo", 0, 1, laptop_cuotas,
        )

        # Completed plazo_fijo plan (all cuotas paid, activo=1)
        done_start = date(2026, 1, 20)
        done_cuotas = [
            (i + 1, str(_add_months(done_start, i)), str(_add_months(done_start, i)))
            for i in range(3)
        ]
        insert_plan(
            "Silla Ergonómica", 300.00, 3, 100.00, 20, "2026-01-20", "BAC Super", "Casa",
            "Gasto Recurrente", "Daniela", "plazo_fijo", 0, 1, done_cuotas,
        )

        # Cancelled recurrente plan (activo=0)
        insert_plan(
            "Gimnasio Anterior", 0, 0, 39.99, 12, "2025-06-12", "BAC Super", "Personal",
            "Gasto Recurrente", "Josue", "recurrente", 0, 0,
            [(1, "2025-07-12", None)],
        )

        conn.commit()

        tx_count = conn.execute("SELECT COUNT(*) FROM transacciones").fetchone()[0]
        return {
            "db_path": str(out),
            "transacciones": tx_count,
            "categorias": len(cats_spec),
            "tipos_abono": len(metodos_spec),
            "ahorros": len(ahorros_spec),
            "presupuestos": len(presupuestos_spec),
            "planes": conn.execute("SELECT COUNT(*) FROM planes_pago").fetchone()[0],
            "cuotas": conn.execute("SELECT COUNT(*) FROM cuotas_pago").fetchone()[0],
        }
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description="Build a deterministic fake SQLite DB for openclaw-finanzas.")
    parser.add_argument(
        "--output",
        default=os.environ.get("FINANZAS_DB_PATH", "/tmp/finanzas_seed.db"),
        help="Path for the throwaway SQLite file (default: $FINANZAS_DB_PATH or /tmp/finanzas_seed.db)",
    )
    parser.add_argument("--count", type=int, default=2400, help="Approximate number of transactions (default: 2400)")
    parser.add_argument("--seed", type=int, default=42, help="Random seed (default: 42)")
    args = parser.parse_args()
    summary = build_seed_db(args.output, target_transactions=args.count, seed=args.seed)
    print(summary)


if __name__ == "__main__":
    main()
