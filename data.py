import calendar
import os
import sqlite3
import subprocess
import threading
from contextlib import contextmanager
from datetime import date
from functools import lru_cache
from pathlib import Path

import pandas as pd

from config import (
    DB_PATH,
    CLASIFICACION_INGRESO,
    CLASIFICACION_EGRESO,
    CLASIFICACION_AJUSTE,
    METODOS_EFECTIVO,
    TIPO_RECURRENTE,
    TIPO_PLAZO_FIJO,
)
from tecnologia import TECH_CATEGORIAS, TECH_GRUPO

_CACHE_LOCK = threading.Lock()
_CACHE: dict[str, tuple[float, object]] = {}


def _add_months(d, n, day=None):
    """Add n months to date d, clamping day to end of month when needed.

    Without clamping, adding 1 month to Jan 31 would produce Feb 31 — invalid.
    calendar.monthrange returns (weekday_of_1st, days_in_month), so [1] gives the cap.
    Pass `day` to anchor to a fixed billing day instead of d.day — needed when d was
    itself clamped (e.g. Feb 28 for a plan that bills on the 31st).
    """
    month = d.month + n
    year = d.year + (month - 1) // 12
    month = ((month - 1) % 12) + 1
    day = min(day or d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def lookup_id(df: pd.DataFrame, nombre: str) -> int:
    """Return the integer ID for the row where df['nombre'] == nombre."""
    matches = df.loc[df["nombre"] == nombre, "id"]
    if matches.empty:
        raise ValueError(f"Registro no encontrado en catálogo: {nombre}")
    return int(matches.iloc[0])


def _next_dia_date(base, dia_cobro):
    """First dia_cobro-anchored date strictly after `base`.

    Used to compute the next pending cuota of a recurrente plan. Anchoring to the
    plan's billing day (not to base.day) avoids drift, and taking max(fecha_pago,
    fecha_programada) as base handles both early payments (don't re-create a cuota
    in the same month) and stale catch-up (a cuota stuck months behind jumps to the
    current/upcoming period instead of advancing one stale month at a time).
    """
    cand = _add_months(base, 0, day=dia_cobro)
    if cand <= base:
        cand = _add_months(base, 1, day=dia_cobro)
    return cand


def db_mtime():
    """Latest mtime across the SQLite DB and its WAL/SHM sidecar files.

    Used as the cache key and external-change detector so queries refresh after any
    write from external processes (cli.py, sync_correos.py, auto-pago cron) even
    before SQLite checkpoints the WAL file back into the main DB file.
    """
    mtimes = [os.path.getmtime(DB_PATH)]
    for suffix in ("-wal", "-shm"):
        sidecar = Path(f"{DB_PATH}{suffix}")
        try:
            mtimes.append(os.path.getmtime(sidecar))
        except OSError:
            pass
    return max(mtimes)


def limpiar_cache():
    """Evict all cached query results so the next read queries SQLite fresh."""
    with _CACHE_LOCK:
        _CACHE.clear()


def _cached_by_mtime(key: str, mtime: float, loader):
    """Return a cached value when the DB file mtime matches, otherwise reload."""
    with _CACHE_LOCK:
        entry = _CACHE.get(key)
        if entry is not None and entry[0] == mtime:
            return entry[1]
    result = loader()
    with _CACHE_LOCK:
        _CACHE[key] = (mtime, result)
    return result


@lru_cache(maxsize=1)
def ultima_edicion_codigo():
    """Date of the last git commit to the app's code, shown in the sidebar so it's
    easy to tell which version is currently deployed."""
    try:
        salida = subprocess.check_output(
            ["git", "log", "-1", "--format=%cd", "--date=format:%d/%m/%Y %H:%M"],
            cwd=Path(__file__).resolve().parent,
            stderr=subprocess.DEVNULL,
        )
        return salida.decode().strip() or None
    except (subprocess.CalledProcessError, OSError):
        return None


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), timeout=15.0)
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def _db():
    """Open a DB connection, commit on success, always close, then clear cache.

    The cache clear lives OUTSIDE try/finally intentionally: if an exception is raised
    inside the `with _db()` block the commit is skipped (DB unchanged), so there is
    nothing stale to evict.  The close() in `finally` ensures no connection leak even
    when the caller's code raises.
    """
    conn = _connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()
    limpiar_cache()


@contextmanager
def _db_read():
    conn = _connect()
    try:
        yield conn
    finally:
        conn.close()


_INITIALIZED_DBS: set[tuple[str, int, int]] = set()


def _db_identity() -> tuple[str, int, int] | None:
    try:
        st = os.stat(DB_PATH)
        return (str(DB_PATH), st.st_dev, st.st_ino)
    except OSError:
        return None


def init_planes_tables():
    """Create app tables if they don't exist, and run idempotent one-time migrations.

    Called on every app start (cheap: skipped once applied for the current DB file).
    Migrations use a try/except instead of IF NOT EXISTS because ALTER TABLE and
    DROP COLUMN have no conditional syntax in SQLite — the OperationalError signals
    that the migration was already applied in a prior run, so we silently skip it.
    """
    ident = _db_identity()
    if ident is not None and ident in _INITIALIZED_DBS:
        return
    conn = _connect()
    try:
        try:
            conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.OperationalError:
            pass
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS planes_pago (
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
            activo        INTEGER NOT NULL DEFAULT 1,
            FOREIGN KEY(tipo_abono_id) REFERENCES tipos_abono(id),
            FOREIGN KEY(categoria_id)  REFERENCES categorias(id)
        );
        CREATE TABLE IF NOT EXISTS cuotas_pago (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            plan_id          INTEGER NOT NULL,
            num_cuota        INTEGER NOT NULL,
            fecha_programada TEXT    NOT NULL,
            fecha_pago       TEXT,
            transaccion_id   INTEGER,
            FOREIGN KEY(plan_id)        REFERENCES planes_pago(id),
            FOREIGN KEY(transaccion_id) REFERENCES transacciones(id)
        );
        CREATE TABLE IF NOT EXISTS presupuestos (
            categoria_id  INTEGER PRIMARY KEY,
            monto_mensual REAL    NOT NULL DEFAULT 0,
            FOREIGN KEY(categoria_id) REFERENCES categorias(id)
        );
        """)
        for sql in [
            "ALTER TABLE planes_pago ADD COLUMN tipo TEXT DEFAULT 'plazo_fijo'",
            "ALTER TABLE planes_pago ADD COLUMN auto_pago INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE transacciones DROP COLUMN periodo",
        ]:
            try:
                conn.execute(sql)
                conn.commit()
            except sqlite3.OperationalError:
                pass  # already applied

        # One-time migration for review queue: existing categorized transactions start
        # reviewed (1), while future rows inserted by external scripts (e.g. sync_correos.py)
        # automatically default to 0 ("Por revisar").
        try:
            conn.execute("ALTER TABLE transacciones ADD COLUMN revisado INTEGER NOT NULL DEFAULT 0")
            conn.execute("UPDATE transacciones SET revisado = 1 WHERE categoria_id IS NOT NULL")
            conn.commit()
        except sqlite3.OperationalError:
            pass  # already applied

        # One-time migration: category groups (e.g. "Tecnología & IA"). The seed only runs
        # the first time the column is created, so categories the user later renames or
        # archives are never re-created behind their back.
        try:
            conn.execute("ALTER TABLE categorias ADD COLUMN grupo TEXT")
            _seed_categorias_tech(conn)
            conn.commit()
        except sqlite3.OperationalError:
            pass  # already applied
    finally:
        conn.close()
    ident = _db_identity()
    if ident is not None:
        _INITIALIZED_DBS.add(ident)


def _seed_categorias_tech(conn: sqlite3.Connection):
    """Create the Tecnología & IA categories (or tag existing ones with the same name)."""
    for nombre in TECH_CATEGORIAS:
        row = conn.execute(
            "SELECT id FROM categorias WHERE LOWER(nombre) = LOWER(?)", (nombre,)
        ).fetchone()
        if row:
            conn.execute("UPDATE categorias SET grupo=? WHERE id=?", (TECH_GRUPO, row[0]))
            continue
        try:
            conn.execute(
                "INSERT INTO categorias (nombre, activo, grupo) VALUES (?, 1, ?)", (nombre, TECH_GRUPO)
            )
        except sqlite3.OperationalError:
            # Older DBs without the `activo` column
            conn.execute("INSERT INTO categorias (nombre, grupo) VALUES (?, ?)", (nombre, TECH_GRUPO))


# ── Plans & Cuotas ────────────────────────────────────────────────────────────

def crear_plan(nombre, monto_total, num_cuotas, monto_cuota,
               fecha_inicio, tipo_abono_id, categoria_id, clasificacion, quien,
               tipo=TIPO_PLAZO_FIJO, auto_pago=False):
    """Insert plan + generate all cuotas. Recurrente plans get only the first payment.

    For plazo_fijo plans, all N cuotas are inserted up-front via executemany (one round-trip).
    For recurrente plans, only the first cuota is inserted — each subsequent one is created
    in marcar_cuota_pagada() when the previous payment is registered, so the plan stays
    perpetual without pre-generating an unbounded future row list.
    """
    if isinstance(fecha_inicio, str):
        fecha_inicio = date.fromisoformat(fecha_inicio[:10])
    with _db() as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO planes_pago
                (nombre, monto_total, num_cuotas, monto_cuota, dia_cobro,
                 fecha_inicio, tipo_abono_id, categoria_id, clasificacion, quien, tipo, auto_pago)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        """, (nombre, monto_total, num_cuotas, monto_cuota, fecha_inicio.day,
              str(fecha_inicio), tipo_abono_id, categoria_id, clasificacion, quien, tipo,
              1 if auto_pago else 0))
        plan_id = cur.lastrowid
        if tipo == TIPO_RECURRENTE:
            cur.execute(
                "INSERT INTO cuotas_pago (plan_id, num_cuota, fecha_programada) VALUES (?,?,?)",
                (plan_id, 1, str(fecha_inicio)),
            )
        else:
            rows = [(plan_id, i + 1, str(_add_months(fecha_inicio, i)))
                    for i in range(num_cuotas)]
            cur.executemany(
                "INSERT INTO cuotas_pago (plan_id, num_cuota, fecha_programada) VALUES (?,?,?)",
                rows,
            )


def cargar_planes(mtime=None):
    """Load all plans with payment progress, cached by DB mtime."""
    if mtime is None:
        mtime = db_mtime()

    def _load():
        with _db_read() as conn:
            return pd.read_sql("""
                SELECT p.*,
                       ta.nombre AS metodo_pago,
                       c.nombre  AS categoria,
                       COUNT(CASE WHEN cu.fecha_pago IS NOT NULL THEN 1 END) AS cuotas_pagadas,
                       MIN(CASE WHEN cu.fecha_pago IS NULL THEN cu.fecha_programada END) AS proxima_cuota
                FROM planes_pago p
                LEFT JOIN tipos_abono  ta ON p.tipo_abono_id = ta.id
                LEFT JOIN categorias    c ON p.categoria_id  = c.id
                LEFT JOIN cuotas_pago  cu ON cu.plan_id      = p.id
                GROUP BY p.id
                ORDER BY p.activo DESC, p.fecha_inicio
            """, conn)

    return _cached_by_mtime("planes", mtime, _load).copy()


def cargar_cuotas(mtime=None):
    """Return all unpaid cuotas from active plans, enriched with plan fields."""
    if mtime is None:
        mtime = db_mtime()

    def _load():
        with _db_read() as conn:
            return pd.read_sql("""
                SELECT cu.id, cu.plan_id, cu.num_cuota, cu.fecha_programada,
                       p.nombre AS plan_nombre, p.monto_cuota, p.num_cuotas,
                       p.categoria_id, p.tipo_abono_id, p.clasificacion, p.quien,
                       p.tipo,
                       ta.nombre AS metodo_pago,
                       c.nombre  AS categoria
                FROM cuotas_pago cu
                JOIN  planes_pago  p  ON cu.plan_id       = p.id
                LEFT JOIN tipos_abono ta ON p.tipo_abono_id = ta.id
                LEFT JOIN categorias   c ON p.categoria_id  = c.id
                WHERE cu.fecha_pago IS NULL AND p.activo = 1
                ORDER BY cu.fecha_programada
            """, conn)

    return _cached_by_mtime("cuotas", mtime, _load).copy()


def contar_cuotas_mes_o_vencidas(cuotas: pd.DataFrame, ref_date: date | None = None) -> int:
    """Count unpaid cuotas due on or before the end of the current month."""
    if cuotas.empty:
        return 0
    today = ref_date or date.today()
    last_day = calendar.monthrange(today.year, today.month)[1]
    cutoff = date(today.year, today.month, last_day).isoformat()
    fechas = cuotas["fecha_programada"].astype(str).str.slice(0, 10)
    return int((fechas <= cutoff).sum())


def marcar_cuota_pagada(cuota_id, plan_id, plan_nombre, plan_tipo,
                         num_cuota, num_cuotas, monto_cuota,
                         fecha_pago, fecha_programada,
                         categoria_id, tipo_abono_id, clasificacion, quien,
                         crear_transaccion=True, transaccion_id=None):
    """Mark the cuota as paid and, by default, create its transaction.

    Signs the monto based on clasificacion: income plans (e.g. "Ingreso Recurrente")
    record a positive amount; expense plans record negative.  The cuota row is then
    stamped with the actual payment date and the transaction's ID so we can trace
    back from the plan to the exact transaction that paid it.

    crear_transaccion=False skips the INSERT — for payments already logged manually,
    via an external script, or detected by match_recurrentes.py. Pass transaccion_id
    to link the cuota to that existing transaction (None leaves the cuota unlinked).

    For recurrente plans, after marking the cuota paid the next month's cuota is
    inserted here — keeping exactly one pending row alive per active recurrente plan.
    """
    if plan_tipo == TIPO_RECURRENTE:
        descripcion = f"{plan_nombre} · {str(fecha_pago)[:7]}"
    else:
        descripcion = f"{plan_nombre} · Pago {num_cuota}/{num_cuotas}"
    monto = abs(monto_cuota) if clasificacion in CLASIFICACION_INGRESO else -abs(monto_cuota)
    with _db() as conn:
        cur = conn.cursor()
        if crear_transaccion:
            cur.execute("""
                INSERT INTO transacciones
                    (fecha, monto, clasificacion, descripcion, quien, categoria_id, tipo_abono_id, revisado)
                VALUES (?,?,?,?,?,?,?,1)
            """, (str(fecha_pago), monto, clasificacion,
                  descripcion, quien or "", categoria_id, tipo_abono_id))
            transaccion_id = cur.lastrowid
        cur.execute(
            "UPDATE cuotas_pago SET fecha_pago=?, transaccion_id=? WHERE id=?",
            (str(fecha_pago), transaccion_id, cuota_id),
        )
        if plan_tipo == TIPO_RECURRENTE:
            # Next cuota: first dia_cobro-anchored date strictly after
            # max(fecha_pago, fecha_programada). The max() avoids re-creating a cuota
            # in the same month when paying early, and lets a stale plan catch up to
            # the current period instead of advancing one stale month at a time.
            dia_cobro = cur.execute(
                "SELECT dia_cobro FROM planes_pago WHERE id=?", (plan_id,)
            ).fetchone()[0]
            base = max(date.fromisoformat(str(fecha_pago)[:10]),
                       date.fromisoformat(str(fecha_programada)[:10]))
            next_fecha = _next_dia_date(base, dia_cobro)
            cur.execute(
                "INSERT INTO cuotas_pago (plan_id, num_cuota, fecha_programada) VALUES (?,?,?)",
                (plan_id, num_cuota + 1, str(next_fecha)),
            )


def cancelar_plan(plan_id):
    with _db() as conn:
        conn.execute("UPDATE planes_pago SET activo=0 WHERE id=?", (plan_id,))


def reactivar_plan(plan_id):
    with _db() as conn:
        conn.execute("UPDATE planes_pago SET activo=1 WHERE id=?", (plan_id,))


def toggle_plan_auto_pago(plan_id: int, auto_pago: bool):
    with _db() as conn:
        conn.execute(
            "UPDATE planes_pago SET auto_pago=? WHERE id=?",
            (1 if auto_pago else 0, plan_id),
        )


def actualizar_plan_campos(plan_id, monto_cuota, tipo_abono_id, categoria_id, clasificacion, quien):
    """Persist field changes to the plan (affects all future payments)."""
    with _db() as conn:
        conn.execute("""
            UPDATE planes_pago
            SET monto_cuota=?, tipo_abono_id=?, categoria_id=?, clasificacion=?, quien=?
            WHERE id=?
        """, (monto_cuota, tipo_abono_id, categoria_id, clasificacion, quien or "", plan_id))


def actualizar_plan_completo(
    plan_id: int,
    nombre: str,
    monto_cuota: float,
    tipo_abono_id: int,
    categoria_id: int,
    clasificacion: str,
    quien: str,
    auto_pago: bool,
):
    """Edit plan metadata directly from the Recurrentes view."""
    with _db() as conn:
        conn.execute("""
            UPDATE planes_pago
            SET nombre=?, monto_cuota=?, tipo_abono_id=?, categoria_id=?,
                clasificacion=?, quien=?, auto_pago=?
            WHERE id=?
        """, (
            nombre, monto_cuota, tipo_abono_id, categoria_id,
            clasificacion, quien or "", 1 if auto_pago else 0, plan_id,
        ))


# ── Core Transactions & Savings ───────────────────────────────────────────────

def cargar_datos(mtime=None):
    """Load transactions and savings accounts, cached by DB mtime."""
    if mtime is None:
        mtime = db_mtime()

    def _load():
        query = """
            SELECT
                t.id, t.fecha, t.monto, t.clasificacion,
                t.descripcion, t.quien,
                COALESCE(t.revisado, 0) AS revisado,
                t.categoria_id,
                t.tipo_abono_id,
                c.nombre  AS categoria,
                {grupo}   AS grupo_categoria,
                ta.nombre AS metodo_pago,
                ta.tipo   AS tipo_pago
            FROM transacciones t
            LEFT JOIN categorias  c  ON t.categoria_id  = c.id
            LEFT JOIN tipos_abono ta ON t.tipo_abono_id = ta.id
        """
        with _db_read() as conn:
            try:
                transacciones = pd.read_sql(query.format(grupo="c.grupo"), conn)
            except Exception:
                # DB not migrated yet (grupo column missing) — keep the app usable.
                transacciones = pd.read_sql(query.format(grupo="NULL"), conn)
            ahorros = pd.read_sql("SELECT * FROM ahorros", conn)

        transacciones["fecha"] = pd.to_datetime(transacciones["fecha"], errors="coerce")
        # where() blanks rows whose fecha failed to parse — otherwise astype(str) turns NaT
        # into the literal string "NaT", which would appear as a bogus year/month filter option.
        transacciones["mes_año"] = (
            transacciones["fecha"].dt.to_period("M").astype(str)
            .where(transacciones["fecha"].notna())
        )
        return transacciones, ahorros

    tx, ah = _cached_by_mtime("datos", mtime, _load)
    return tx.copy(), ah.copy()


def contar_por_revisar(df: pd.DataFrame) -> int:
    """Count transactions that are either unreviewed (revisado == 0) or uncategorized."""
    if df.empty:
        return 0
    unreviewed = df["revisado"].fillna(0).astype(int) == 0 if "revisado" in df.columns else False
    uncat = df["categoria"].isna() | (df["categoria"].astype(str).str.strip() == "")
    return int((unreviewed | uncat).sum())


def _read_first_ok(conn: sqlite3.Connection, queries: tuple[str, ...]) -> pd.DataFrame:
    """Run fallback SELECT queries in order until one succeeds (handles unmigrated legacy schemas)."""
    last_exc: Exception | None = None
    for sql in queries:
        try:
            return pd.read_sql(sql, conn)
        except Exception as exc:
            last_exc = exc
    raise last_exc  # type: ignore[misc]


def cargar_catalogos(mtime=None, solo_activos: bool = True):
    """Load categories and payment methods lookup tables.

    When solo_activos=True (default for forms), only rows with activo=1 are returned.
    """
    if mtime is None:
        mtime = db_mtime()

    def _load():
        with _db_read() as conn:
            categorias = _read_first_ok(
                conn,
                (
                    "SELECT id, nombre, COALESCE(activo, 1) AS activo, COALESCE(grupo, '') AS grupo "
                    "FROM categorias ORDER BY nombre",
                    "SELECT id, nombre, COALESCE(activo, 1) AS activo, '' AS grupo "
                    "FROM categorias ORDER BY nombre",
                    "SELECT id, nombre, 1 AS activo, '' AS grupo FROM categorias ORDER BY nombre",
                ),
            )
            tipos_abono = _read_first_ok(
                conn,
                (
                    "SELECT id, nombre, COALESCE(tipo, '') AS tipo, COALESCE(alias, '') AS alias, "
                    "COALESCE(activo, 1) AS activo FROM tipos_abono ORDER BY nombre",
                    "SELECT id, nombre, '' AS tipo, '' AS alias, 1 AS activo FROM tipos_abono ORDER BY nombre",
                ),
            )
        return categorias, tipos_abono

    cats, abonos = _cached_by_mtime("catalogos", mtime, _load)
    if solo_activos:
        return (
            cats[cats["activo"] == 1].reset_index(drop=True),
            abonos[abonos["activo"] == 1].reset_index(drop=True),
        )
    return cats.copy(), abonos.copy()


def agregar_transaccion(
    fecha, descripcion, monto, clasificacion, categoria_id, tipo_abono_id, quien, revisado: int = 1
):
    with _db() as conn:
        conn.execute("""
            INSERT INTO transacciones
                (fecha, monto, clasificacion, descripcion, quien, categoria_id, tipo_abono_id, revisado)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (fecha, monto, clasificacion, descripcion, quien, categoria_id, tipo_abono_id, revisado))


def actualizar_transaccion(
    id, fecha, descripcion, monto, clasificacion, categoria_id, tipo_abono_id, quien, revisado: int = 1
):
    with _db() as conn:
        conn.execute("""
            UPDATE transacciones
            SET fecha=?, monto=?, clasificacion=?, descripcion=?, quien=?,
                categoria_id=?, tipo_abono_id=?, revisado=?
            WHERE id=?
        """, (fecha, monto, clasificacion, descripcion, quien, categoria_id, tipo_abono_id, revisado, id))


def actualizar_categoria_transaccion(tx_id: int, categoria_id: int, marcar_revisado: bool = True):
    """Quick 1-click recategorization for a transaction."""
    actualizar_categoria_transacciones([tx_id], categoria_id, marcar_revisado=marcar_revisado)


def actualizar_categoria_transacciones(ids: list[int], categoria_id: int, marcar_revisado: bool = True):
    """Assign the same category to many transactions at once (bulk recategorization)."""
    if not ids:
        return
    placeholders = ",".join(["?"] * len(ids))
    set_clause = "categoria_id=?, revisado=1" if marcar_revisado else "categoria_id=?"
    with _db() as conn:
        conn.execute(
            f"UPDATE transacciones SET {set_clause} WHERE id IN ({placeholders})",
            [categoria_id, *ids],
        )


def actualizar_categorias_lote(asignaciones: list[tuple[int, int]], marcar_revisado: bool = True):
    """Apply a different category per transaction in one transaction: [(tx_id, categoria_id), ...]."""
    if not asignaciones:
        return
    set_clause = "categoria_id=?, revisado=1" if marcar_revisado else "categoria_id=?"
    with _db() as conn:
        conn.executemany(
            f"UPDATE transacciones SET {set_clause} WHERE id=?",
            [(cat_id, tx_id) for tx_id, cat_id in asignaciones],
        )


def marcar_transacciones_revisadas(ids: list[int], revisado: int = 1):
    if not ids:
        return
    with _db() as conn:
        conn.execute(
            f"UPDATE transacciones SET revisado=? WHERE id IN ({','.join(['?'] * len(ids))})",
            [revisado, *ids],
        )


def eliminar_transacciones(ids):
    if not ids:
        return
    with _db() as conn:
        conn.execute(
            f"DELETE FROM transacciones WHERE id IN ({','.join(['?']*len(ids))})", ids
        )


# ── Savings (Ahorros) CRUD ────────────────────────────────────────────────────

def agregar_ahorro(nombre: str, banco: str, tipo_cuenta: str, saldo: float, fecha_actualizacion: str):
    with _db() as conn:
        conn.execute("""
            INSERT INTO ahorros (nombre, banco, tipo_cuenta, saldo, fecha_actualizacion)
            VALUES (?, ?, ?, ?, ?)
        """, (nombre, banco, tipo_cuenta, saldo, fecha_actualizacion))


def actualizar_ahorro(
    ahorro_id: int, nombre: str, banco: str, tipo_cuenta: str, saldo: float, fecha_actualizacion: str
):
    with _db() as conn:
        conn.execute("""
            UPDATE ahorros
            SET nombre=?, banco=?, tipo_cuenta=?, saldo=?, fecha_actualizacion=?
            WHERE id=?
        """, (nombre, banco, tipo_cuenta, saldo, fecha_actualizacion, ahorro_id))


def eliminar_ahorro(ahorro_id: int):
    with _db() as conn:
        conn.execute("DELETE FROM ahorros WHERE id=?", (ahorro_id,))


# ── Budgets (Presupuestos) ────────────────────────────────────────────────────

def cargar_presupuestos(mtime=None) -> pd.DataFrame:
    """Return all active categories paired with their monthly budget target (0 if unset)."""
    if mtime is None:
        mtime = db_mtime()

    def _load():
        with _db_read() as conn:
            return pd.read_sql("""
                SELECT c.id AS categoria_id,
                       c.nombre AS categoria,
                       COALESCE(pr.monto_mensual, 0.0) AS monto_mensual
                FROM categorias c
                LEFT JOIN presupuestos pr ON pr.categoria_id = c.id
                WHERE COALESCE(c.activo, 1) = 1
                ORDER BY c.nombre
            """, conn)

    return _cached_by_mtime("presupuestos", mtime, _load).copy()


def guardar_presupuesto(categoria_id: int, monto_mensual: float):
    with _db() as conn:
        if monto_mensual <= 0:
            conn.execute("DELETE FROM presupuestos WHERE categoria_id=?", (categoria_id,))
        else:
            conn.execute("""
                INSERT INTO presupuestos (categoria_id, monto_mensual)
                VALUES (?, ?)
                ON CONFLICT(categoria_id) DO UPDATE SET monto_mensual = excluded.monto_mensual
            """, (categoria_id, float(monto_mensual)))


def guardar_presupuestos_lote(items: list[tuple[int, float]]):
    """Save multiple (categoria_id, monto_mensual) entries in a single transaction."""
    with _db() as conn:
        for cat_id, monto in items:
            if monto <= 0:
                conn.execute("DELETE FROM presupuestos WHERE categoria_id=?", (cat_id,))
            else:
                conn.execute("""
                    INSERT INTO presupuestos (categoria_id, monto_mensual)
                    VALUES (?, ?)
                    ON CONFLICT(categoria_id) DO UPDATE SET monto_mensual = excluded.monto_mensual
                """, (cat_id, float(monto)))


# ── Catalogs (Categorías & Tipos de Abono) CRUD ──────────────────────────────

def agregar_categoria(nombre: str, grupo: str | None = None):
    with _db() as conn:
        conn.execute(
            "INSERT INTO categorias (nombre, activo, grupo) VALUES (?, 1, ?)",
            (nombre, (grupo or "").strip() or None),
        )


def actualizar_categoria(cat_id: int, nombre: str, grupo: str | None = None):
    with _db() as conn:
        conn.execute(
            "UPDATE categorias SET nombre=?, grupo=? WHERE id=?",
            (nombre, (grupo or "").strip() or None, cat_id),
        )


def toggle_categoria_activo(cat_id: int, activo: bool):
    with _db() as conn:
        conn.execute("UPDATE categorias SET activo=? WHERE id=?", (1 if activo else 0, cat_id))


def agregar_tipo_abono(nombre: str, tipo: str, alias: str):
    with _db() as conn:
        conn.execute(
            "INSERT INTO tipos_abono (nombre, tipo, alias, activo) VALUES (?, ?, ?, 1)",
            (nombre, tipo, alias or None),
        )


def actualizar_tipo_abono(abono_id: int, nombre: str, tipo: str, alias: str):
    with _db() as conn:
        conn.execute(
            "UPDATE tipos_abono SET nombre=?, tipo=?, alias=? WHERE id=?",
            (nombre, tipo, alias or None, abono_id),
        )


def toggle_tipo_abono_activo(abono_id: int, activo: bool):
    with _db() as conn:
        conn.execute("UPDATE tipos_abono SET activo=? WHERE id=?", (1 if activo else 0, abono_id))


# ── Filters & KPIs ────────────────────────────────────────────────────────────

def aplicar_filtros(df, periodos, quien, tipo):
    if periodos:
        df = df[df["mes_año"].isin(periodos)]
    if quien != "Todos":
        df = df[df["quien"] == quien]
    if tipo == "Ingresos":
        df = df[df["clasificacion"].isin(CLASIFICACION_INGRESO)]
    elif tipo == "Gastos":
        df = df[df["clasificacion"].isin(CLASIFICACION_EGRESO)]
    elif tipo == "Ajuste":
        df = df[df["clasificacion"].isin(CLASIFICACION_AJUSTE)]
    return df


def calcular_kpis(df, df_todas=None, quien="Todos", tipo="Todos") -> dict:
    """Compute cash/card KPIs, savings rate, and vs-prior-month deltas for a single selected month."""
    df_cash = df[df["metodo_pago"].isin(METODOS_EFECTIVO)]
    df_card = df[~df["metodo_pago"].isin(METODOS_EFECTIVO)]

    total_ingresos = float(df_cash[df_cash["monto"] > 0]["monto"].sum())
    total_egresos = float(abs(df_cash[df_cash["monto"] < 0]["monto"].sum()))
    balance = float(df_cash["monto"].sum())
    card_balance = float(df_card["monto"].sum())

    # Overall savings rate using total income vs total outflows across all payment methods
    all_ingresos = float(df[df["clasificacion"].isin(CLASIFICACION_INGRESO)]["monto"].sum())
    all_egresos = float(abs(df[(df["clasificacion"].isin(CLASIFICACION_EGRESO)) & (df["monto"] < 0)]["monto"].sum()))
    tasa_ahorro = ((all_ingresos - all_egresos) / all_ingresos * 100.0) if all_ingresos > 0 else None

    # Deltas are only meaningful against a single reference month; when the user has
    # multiple months selected there is no clear "prior period" to compare against.
    delta_ingresos = delta_egresos = delta_balance = delta_card = None
    delta_tasa_ahorro = None
    periodo_prev = None
    if df_todas is not None and not df.empty:
        periodos_sel = sorted(df["mes_año"].dropna().unique())
        if len(periodos_sel) == 1:
            periodo_actual = periodos_sel[0]
            all_periodos = sorted(df_todas["mes_año"].dropna().unique())
            idx = all_periodos.index(periodo_actual) if periodo_actual in all_periodos else -1
            if idx > 0:
                periodo_prev = all_periodos[idx - 1]
                # Apply the same persona/tipo filters as the current period so the
                # delta compares like against like (df is already filtered by them).
                df_prev = aplicar_filtros(df_todas, [periodo_prev], quien, tipo)
                df_prev_cash = df_prev[df_prev["metodo_pago"].isin(METODOS_EFECTIVO)]
                df_prev_card = df_prev[~df_prev["metodo_pago"].isin(METODOS_EFECTIVO)]
                delta_ingresos = total_ingresos - float(df_prev_cash[df_prev_cash["monto"] > 0]["monto"].sum())
                delta_egresos = total_egresos - float(abs(df_prev_cash[df_prev_cash["monto"] < 0]["monto"].sum()))
                delta_balance = balance - float(df_prev_cash["monto"].sum())
                delta_card = card_balance - float(df_prev_card["monto"].sum())

                prev_all_ing = float(df_prev[df_prev["clasificacion"].isin(CLASIFICACION_INGRESO)]["monto"].sum())
                prev_all_egr = float(
                    abs(df_prev[(df_prev["clasificacion"].isin(CLASIFICACION_EGRESO)) & (df_prev["monto"] < 0)]["monto"].sum())
                )
                if tasa_ahorro is not None and prev_all_ing > 0:
                    prev_rate = (prev_all_ing - prev_all_egr) / prev_all_ing * 100.0
                    delta_tasa_ahorro = round(tasa_ahorro - prev_rate, 1)

    return {
        "total_ingresos": total_ingresos,
        "total_egresos": total_egresos,
        "balance": balance,
        "card_balance": card_balance,
        "all_ingresos": all_ingresos,
        "all_egresos": all_egresos,
        "tasa_ahorro": round(tasa_ahorro, 1) if tasa_ahorro is not None else None,
        "delta_tasa_ahorro": delta_tasa_ahorro,
        "delta_ingresos": round(delta_ingresos, 2) if delta_ingresos is not None else None,
        "delta_egresos": round(delta_egresos, 2) if delta_egresos is not None else None,
        "delta_balance": round(delta_balance, 2) if delta_balance is not None else None,
        "delta_card": round(delta_card, 2) if delta_card is not None else None,
        "periodo_prev": periodo_prev,
    }


# ── Tecnología & IA ───────────────────────────────────────────────────────────

def gastos_tech(df: pd.DataFrame) -> pd.DataFrame:
    """Outflows whose category belongs to the Tecnología & IA group, with `gasto` and `proveedor`.

    Same expense definition as the rest of the dashboard: an egreso clasificación AND
    monto < 0 (positive "Ajuste de Gastos" reversals are not counted as spend).
    """
    from tecnologia import nombre_proveedor

    if df.empty or "grupo_categoria" not in df.columns:
        return df.iloc[0:0].assign(gasto=pd.Series(dtype=float), proveedor=pd.Series(dtype=str))
    sub = df[
        (df["grupo_categoria"] == TECH_GRUPO)
        & (df["clasificacion"].isin(CLASIFICACION_EGRESO))
        & (df["monto"] < 0)
    ].copy()
    sub["gasto"] = sub["monto"].abs()
    sub["proveedor"] = sub["descripcion"].apply(nombre_proveedor)
    return sub


def sugerencias_tech(df: pd.DataFrame, categorias: pd.DataFrame) -> pd.DataFrame:
    """Expenses outside the tech group whose description matches a known tech provider.

    Returns one row per transaction with the suggested category name/id, so the user can
    reclassify history in bulk. Suggestions pointing to inactive/missing categories are skipped.
    """
    from tecnologia import detectar_proveedor

    cols = ["id", "fecha", "descripcion", "categoria", "monto", "proveedor", "sugerida", "sugerida_id"]
    if df.empty or categorias.empty:
        return pd.DataFrame(columns=cols)
    grupo = df["grupo_categoria"] if "grupo_categoria" in df.columns else pd.Series(None, index=df.index)
    cand = df[(grupo != TECH_GRUPO) & (df["clasificacion"].isin(CLASIFICACION_EGRESO))].copy()
    if cand.empty:
        return pd.DataFrame(columns=cols)

    detect = cand["descripcion"].apply(detectar_proveedor)
    cand = cand[detect.notna()].copy()
    if cand.empty:
        return pd.DataFrame(columns=cols)
    cand["proveedor"] = detect[detect.notna()].apply(lambda d: d[0])
    cand["sugerida"] = detect[detect.notna()].apply(lambda d: d[1])

    id_por_nombre = dict(zip(categorias["nombre"], categorias["id"]))
    cand["sugerida_id"] = cand["sugerida"].map(id_por_nombre)
    cand = cand[cand["sugerida_id"].notna()]
    cand["sugerida_id"] = cand["sugerida_id"].astype(int)
    return cand.sort_values(["fecha", "id"], ascending=[False, False])[cols]
