# openclaw-finanzas

A personal finance dashboard built on **NiceGUI + SQLite**, designed to run alongside an [OpenClaw](https://openclaw.dev) instance on the same server. Track income, expenses, installment plans, recurring subscriptions, and savings — all from a clean, Lunch Money-inspired, password-protected web UI with light and dark modes.

![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![NiceGUI](https://img.shields.io/badge/nicegui-3.3%2B-44958C)
![SQLite](https://img.shields.io/badge/database-sqlite-lightgrey)

---

## Features

| View | What you get |
|---|---|
| 📊 **Resumen** | Monthly KPIs (income, expenses, cash balance, card balance) with vs-prior-month deltas, savings rate (*Tasa de Ahorro*), budget snapshot, Tecnología & IA snapshot, and 6 interactive charts |
| 📋 **Transacciones** | Add / edit / delete entries, 1-click category pills, review queue (*Por revisar* for email-synced entries), live filtered totals bar, bulk approve/recategorize/delete, CSV export, full-text search & advanced filters (kept after every edit) |
| 🧠 **Tecnología & IA** | AI subscriptions vs API usage, hosting/infra, voice & TTS providers: KPIs, 12-month stacked trend, spend per provider, provider × month table, and 1-click reclassification suggestions for history |
| 🥧 **Presupuestos** | Monthly spending caps per category with color-coded progress bars (teal / amber / red) and batch editor |
| 📅 **Calendario** | Monthly cash-flow calendar showing daily income/expenses, scheduled recurring bills, and per-day drilldown |
| 🔄 **Recurrentes** | Perpetual subscriptions with inline *Auto-pago* toggle, installment plans (`plazo_fijo`) with progress bars, plan editing, and completed/cancelled history |
| 🏦 **Ahorros** | Full CRUD for savings/investment accounts, 1-click balance updates, bar & donut charts, and sortable table |
| 🏷️ **Catálogos** | Add, rename, group (e.g. *Tecnología & IA*), and archive/reactivate categories and payment methods (`tipos_abono`) |

**Also:**
- Light mode by default (inspired by Lunch Money's clean teal & gold aesthetic) with a **Dark Mode** toggle persisted per user
- Global **+ Transacción** quick-add button in the top bar
- Auto-refresh every 30s when external scripts (`sync_correos.py`, cron) modify `finanzas.db`
- Cash vs card split across all KPIs and sign-aware amounts
- Auth failure logging compatible with fail2ban

---

## Requirements

- [uv](https://docs.astral.sh/uv/) (manages Python & an isolated `.venv` — nothing is installed into system Python)
- Python 3.10+ (installed automatically by `uv` if needed)

---

## Deployment

### 1. Install `uv` (if not already installed)

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

### 2. Clone and create the isolated virtual environment

```bash
git clone https://github.com/josue2es/openclaw-finanzas.git /home/hermes/finanzas
cd /home/hermes/finanzas
uv sync
```

`uv sync` creates `/home/hermes/finanzas/.venv` using [pyproject.toml](pyproject.toml) and [uv.lock](uv.lock) without touching system Python.

### 3. Database

By default [config.py](config.py) points to `/home/hermes/finanzas/finanzas.db` (overridable via `FINANZAS_DB_PATH` in `.env`).

The `planes_pago` and `cuotas_pago` tables are created automatically on first dashboard launch.

### 4. Configure environment variables (`.env`)

Copy `.env.example` to `.env` and set your password (and optionally the DB path / port):

```bash
cp .env.example .env
cat > .env << 'EOF'
FINANZAS_PASSWORD=your-password-here
FINANZAS_DB_PATH=/home/hermes/finanzas/finanzas.db
FINANZAS_PORT=8501
FINANZAS_STORAGE_SECRET=replace-with-a-long-random-string
EOF
chmod 600 .env
```

### 5. Run

```bash
cd /home/hermes/finanzas
uv run python app.py
```

Dashboard available at `http://your-server:8501` (or the port set in `FINANZAS_PORT`).

---

## Auto-start with systemd (recommended)

Run `uv sync` once inside `/home/hermes/finanzas` so `.venv` exists, then create `/etc/systemd/system/finanzas.service` pointing directly to the isolated `.venv/bin/python`:

```ini
[Unit]
Description=Finanzas Dashboard (NiceGUI)
After=network.target

[Service]
User=hermes
WorkingDirectory=/home/hermes/finanzas
EnvironmentFile=/home/hermes/finanzas/.env
ExecStart=/home/hermes/finanzas/.venv/bin/python /home/hermes/finanzas/app.py
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now finanzas
sudo systemctl status finanzas
```

> **Updating later:** see [Updating](#updating) below.

---

## Updating

### 1. Back up the database

Schema migrations run automatically on startup, so take a copy first. This uses SQLite's online backup API, which is safe while the dashboard or a cron job is writing (a plain `cp` can miss data still in the `-wal` file):

```bash
cd /home/hermes/finanzas
.venv/bin/python -c "import sqlite3,datetime; src=sqlite3.connect('finanzas.db'); dst=sqlite3.connect(f'finanzas.backup-{datetime.date.today()}.db'); src.backup(dst); dst.close()"
```

### 2. Pull, sync dependencies, restart

```bash
cd /home/hermes/finanzas
git pull
uv sync
sudo systemctl restart finanzas
```

`uv sync` is a no-op when [uv.lock](uv.lock) didn't change, so it's safe to always run it.

### 3. Check that it came back up

```bash
sudo systemctl status finanzas
sudo journalctl -u finanzas -n 50 --no-pager
```

### What happens on startup

- **Migrations are automatic and idempotent.** `init_planes_tables()` in [data.py](data.py) creates missing tables/columns and runs one-time data migrations. It runs on every dashboard start and every `cli.py` call; already-applied steps are skipped.
- **Scripts need no restart.** `sync_correos.py`, `match_recurrentes.py` and `cli.py` load the new code on their next run.
- **Open browser tabs** reconnect automatically after the restart; reload if the UI looks stale.

### Rolling back

```bash
cd /home/hermes/finanzas
git log --oneline -5                 # find the previous commit
git checkout <previous-commit>
uv sync
sudo systemctl stop finanzas
cp finanzas.backup-YYYY-MM-DD.db finanzas.db && rm -f finanzas.db-wal finanzas.db-shm
sudo systemctl start finanzas
```

Restoring the backup is only needed if a migration changed data you want back. New columns and categories are harmless to older code. To return to the latest version afterwards, run `git checkout main && git pull`.

### Release notes (manual steps after updating)

Most updates need nothing beyond the steps above. The ones that do are listed here, newest first:

| Date | Change | After updating |
|---|---|---|
| 2026-12 | **Tecnología & IA** tab, bulk recategorize, persistent transaction filters ([#9](https://github.com/josue2es/openclaw-finanzas/pull/9)) | The first start adds `categorias.grupo` and creates six tech categories. Existing AI/hosting/voice/TTS payments are **not** moved automatically: open **Tecnología & IA → Sugerencias de reclasificación** and click **Aplicar todas** (or apply selected rows). From the terminal: `.venv/bin/python cli.py sugerencias-tech` to review, then `sugerencias-tech --aplicar`. |

When a future change needs a manual step, add a row at the top of this table in the same PR.

---

## Brute-force protection with fail2ban

The app writes failed login attempts to `/var/log/finanzas-auth.log`.

**Create the log file:**
```bash
sudo touch /var/log/finanzas-auth.log
sudo chown YOUR_USER:YOUR_USER /var/log/finanzas-auth.log
```

**Create `/etc/fail2ban/filter.d/finanzas.conf`:**
```ini
[Definition]
failregex = ^Authentication failure from <HOST>$
ignoreregex =
datepattern = %%Y-%%m-%%d %%H:%%M:%%S
```

**Add to `/etc/fail2ban/jail.local`:**
```ini
[finanzas]
enabled  = true
port     = 8501
filter   = finanzas
logpath  = /var/log/finanzas-auth.log
maxretry = 3
bantime  = 86400
```

```bash
sudo systemctl restart fail2ban
fail2ban-client status finanzas
```

> **IP resolution note:** If running behind a local/private reverse proxy (e.g. nginx on `127.0.0.1`), pass `X-Forwarded-For` or `X-Real-Ip` so fail2ban receives the real client IP. Proxy headers from direct public connections are ignored, and non-IP values are rejected to prevent log injection.

---

## Recurring payments & auto-pay (cron)

In the **Recurrentes** view you can create two types of plans:

- **Plazo fijo** — a purchase split over N months (e.g. a 12-month appliance installment)
- **Recurrente** — a perpetual subscription that auto-renews each month when paid

Checking **Auto-pago** on a recurrente plan lets a cron job register the payment silently each month without needing to open the dashboard.

Set up the cron job to call your OpenClaw auto-payment script daily — it reads all active `recurrente` plans with `auto_pago = 1` and marks the current month's cuota as paid when the due date arrives.

---

## Agent CLI & Skill (`cli.py` + `SKILL.md`)

For AI agents (OpenClaw / Hermes) or scripts running on the same server, use [cli.py](cli.py) instead of raw SQLite writes. It wraps [data.py](data.py) directly, enforces sign conventions and recurring-plan rules, outputs structured JSON, and works safely alongside the live dashboard via SQLite WAL mode:

```bash
cd /home/hermes/finanzas
.venv/bin/python cli.py resumen --mes 2026-11
.venv/bin/python cli.py agregar --monto 150 --desc "Costco" --categoria Supermercado --metodo "Visa Oro"
.venv/bin/python cli.py por-revisar
.venv/bin/python cli.py pagar-cuota --plan "Netflix"
.venv/bin/python cli.py tecnologia --mes 2026-11
.venv/bin/python cli.py sugerencias-tech --aplicar
```

See [SKILL.md](SKILL.md) for the complete command reference formatted as an Agent Skill (you can point your agent directly to `/home/hermes/finanzas/SKILL.md` or symlink it into your skills directory).

---

## Directory structure

```
/home/hermes/finanzas/
├── app.py                  # Entry point — NiceGUI shell, sidebar, filters, routing
├── cli.py                  # Agent-friendly JSON CLI wrapper over data.py
├── tecnologia.py           # Tecnología & IA categories, palette & provider detection rules
├── SKILL.md                # Agent Skill guide for cli.py workflows
├── config.py               # Env config, DB path, constants, Lunch Money theme & CSS
├── auth.py                 # Password check (.env), session auth, fail2ban logging, login UI
├── data.py                 # SQLite reads/writes (WAL mode), mtime cache, KPI & filter logic
├── charts.py               # Eight theme-aware Plotly chart functions
├── ui_components.py        # Reusable KPI cards, chart cards, category pills, empty states
├── views/
│   ├── resumen.py          # Overview KPIs, savings rate, budget snapshot & 6 charts
│   ├── transacciones.py    # Interactive table, review queue, 1-click & bulk recategorize, totals & CSV
│   ├── tecnologia.py       # AI / hosting / voice / TTS spend by month & provider, reclassify suggestions
│   ├── presupuestos.py     # Monthly category budgets with progress bars & batch config
│   ├── calendario.py       # Monthly cash-flow & scheduled bills calendar
│   ├── recurrentes.py      # Subscriptions, inline auto-pago, installments, edit & history
│   ├── ahorros.py          # Savings CRUD, quick balance update, charts & table
│   └── catalogos.py        # Categories & payment methods manager
├── pyproject.toml          # Project metadata & dependencies (managed by uv)
├── uv.lock                 # Locked dependency versions
├── .env.example            # Environment variable template (.env is gitignored)
└── finanzas.db             # SQLite database (gitignored)
```

---

## Data model reference

### `transacciones`

The core table. Each row is one financial entry.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK | — |
| `fecha` | TEXT | ISO date string (`YYYY-MM-DD`) |
| `monto` | REAL | **Negative = expense, Positive = income** |
| `clasificacion` | TEXT | See classification values below |
| `descripcion` | TEXT | Free text |
| `quien` | TEXT | Person (e.g. "Josue", "Daniela") |
| `tipo_abono_id` | INTEGER FK | → `tipos_abono.id` |
| `categoria_id` | INTEGER FK | → `categorias.id` |
| `sheet_ref` | TEXT | Optional reference to the source spreadsheet row |
| `revisado` | INTEGER | `1` = reviewed, `0` = pending review (auto-added on launch; newly synced external rows default to `0`) |

`cargar_datos()` resolves FKs via JOIN and adds a computed column `mes_año` (`YYYY-MM`) derived from `fecha`.

### Classification values

| Value | Sign |
|---|---|
| `Gasto` | negative |
| `Gasto Recurrente` | negative |
| `Ajuste de Gastos` | negative |
| `Ingreso` | positive |
| `Ingreso Recurrente` | positive |
| `Ajuste de Ingresos` | positive |

### `tipos_abono`

Lookup table for payment methods.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK | — |
| `nombre` | TEXT | Display name (e.g. "Efectivo", "Visa Débito") |
| `tipo` | TEXT | Broad category (e.g. `"efectivo"`, `"tarjeta"`) |
| `alias` | TEXT | Short unique alias |
| `activo` | INTEGER | `1` = visible in forms; `0` = hidden |

### `categorias`

Lookup table for expense/income categories.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK | — |
| `nombre` | TEXT | Category name |
| `activo` | INTEGER | `1` = visible in forms; `0` = hidden |
| `grupo` | TEXT | Optional group. Categories in `Tecnología & IA` feed the Tecnología & IA tab |

On first start after upgrading, the app adds `grupo` and creates six categories in the
`Tecnología & IA` group: *IA - Suscripciones*, *IA - API*, *Hosting & Infraestructura*,
*Voz & Telefonía*, *TTS & Audio IA* and *Software & Herramientas* (existing categories with
the same name are reused). `sync_correos.py` auto-assigns them using the provider rules in
[tecnologia.py](tecnologia.py) (OpenAI, Anthropic, ElevenLabs, Twilio, Hetzner, …); add a
rule there to teach it a new provider.

### `planes_pago`

One row per installment plan or recurring subscription.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK | — |
| `nombre` | TEXT | Plan name |
| `monto_total` | REAL | Total amount (used for `plazo_fijo`; `0` for `recurrente`) |
| `num_cuotas` | INTEGER | Number of payments (`0` for `recurrente`) |
| `monto_cuota` | REAL | Amount per payment |
| `dia_cobro` | INTEGER | Day-of-month the payment is due |
| `fecha_inicio` | TEXT | ISO date of first payment |
| `tipo_abono_id` | INTEGER FK | → `tipos_abono.id` |
| `categoria_id` | INTEGER FK | → `categorias.id` |
| `clasificacion` | TEXT | See classification values above |
| `quien` | TEXT | Person this plan belongs to |
| `tipo` | TEXT | `'plazo_fijo'` or `'recurrente'` |
| `auto_pago` | INTEGER | `1` = cron registers payment automatically; `0` = manual |
| `activo` | INTEGER | `0` = cancelled (rows are never deleted) |

### `cuotas_pago`

One row per scheduled payment per plan.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK | — |
| `plan_id` | INTEGER FK | → `planes_pago.id` |
| `num_cuota` | INTEGER | Payment number within the plan |
| `fecha_programada` | TEXT | ISO date the payment is scheduled for |
| `fecha_pago` | TEXT | ISO date the payment was made (`NULL` if unpaid) |
| `transaccion_id` | INTEGER FK | → `transacciones.id` (set when paid) |

For `recurrente` plans: only one pending row exists at a time — when paid, the next month's row is auto-generated.

### `ahorros`

Manually maintained savings account balances.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK | — |
| `nombre` | TEXT | Account name |
| `banco` | TEXT | Bank name |
| `tipo_cuenta` | TEXT | Account type (e.g. "Ahorro", "Corriente") |
| `saldo` | REAL | Current balance |
| `fecha_actualizacion` | TEXT | ISO date of last manual update |

### `presupuestos`

Monthly spending caps per category (auto-created on launch).

| Column | Type | Notes |
|---|---|---|
| `categoria_id` | INTEGER PK, FK | → `categorias.id` |
| `monto_mensual` | REAL | Monthly spending cap in primary currency |

