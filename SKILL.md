---
name: finanzas
description: Query and update personal finances (transactions, monthly KPIs, budgets, recurring bills, review queue, and savings) safely via cli.py instead of raw SQL.
---

# OpenClaw Finanzas Skill

Use the repository's JSON CLI (`/home/hermes/finanzas/cli.py`) instead of running raw `sqlite3` writes against `finanzas.db`. The CLI enforces sign conventions, foreign keys, `revisado` status, recurring `dia_cobro` date anchoring, and WAL-safe locking so the NiceGUI dashboard stays in sync automatically.

## Command Invocation

Run commands from `/home/hermes/finanzas` using the isolated `uv` environment:

```bash
cd /home/hermes/finanzas && .venv/bin/python cli.py <subcommand> [options]
```

Every command prints JSON (`{"ok": true, ...}` on success, `{"ok": false, "error": "..."}` with exit code 1 on error).

## Golden Rules

1. **Never pass negative numbers to `--monto`**: Always pass a positive amount. The CLI signs expenses negative and income positive automatically based on `--clasificacion`.
2. **Check valid names first**: If unsure about an exact category, payment method, or person name, run `catalogos` first. Name matching is case-insensitive and supports unique partial matches.
3. **Never delete without user confirmation**: Confirm transaction IDs and descriptions with the user before calling `eliminar`.

## Common Workflows

### 1. Monthly overview & spending check
```bash
.venv/bin/python cli.py resumen --mes 2026-11
.venv/bin/python cli.py presupuestos --mes 2026-11
```

### 2. Log a new expense or income
```bash
# Expense (default --clasificacion is "Gasto", default --fecha is today)
.venv/bin/python cli.py agregar --monto 185.50 --desc "Costco despensa" --categoria Supermercado --metodo "Visa Oro" --quien Josue

# Income
.venv/bin/python cli.py agregar --monto 4500 --desc "Nómina quincenal" --categoria Nómina --metodo Efectivo --clasificacion "Ingreso Recurrente" --quien Josue
```

### 3. Review newly email-synced transactions (`Por revisar`)
```bash
.venv/bin/python cli.py por-revisar
.venv/bin/python cli.py recategorizar --id 412 --categoria Restaurantes
# Several at once
.venv/bin/python cli.py recategorizar --ids 415 416 417 --categoria "IA - API"
.venv/bin/python cli.py aprobar --ids 413 414
```

### 4. Search, edit, or delete transactions
```bash
.venv/bin/python cli.py listar --mes 2026-11 --buscar "Starbucks"
.venv/bin/python cli.py editar --id 412 --monto 65.00 --desc "Starbucks aeropuerto"
.venv/bin/python cli.py eliminar --ids 412
```

### 5. Recurring bills & installments
```bash
.venv/bin/python cli.py recurrentes
# Register payment & auto-create transaction (advances recurring plan to next month)
.venv/bin/python cli.py pagar-cuota --plan "Netflix"
# If transaction was already imported by sync_correos.py, advance cuota without duplicating
.venv/bin/python cli.py pagar-cuota --plan "Netflix" --ya-agregado
```

### 6. Budgets & savings
```bash
.venv/bin/python cli.py fijar-presupuesto --categoria Supermercado --monto 600
.venv/bin/python cli.py ahorros
.venv/bin/python cli.py actualizar-ahorro --cuenta "Fondo de Emergencia" --saldo 13200
```

### 7. Tecnología & IA spend (AI subscriptions, APIs, hosting, voice, TTS)
```bash
# Total, per category, per provider, 6-month trend and the month's transactions
.venv/bin/python cli.py tecnologia --mes 2026-11
.venv/bin/python cli.py tecnologia --mes 2026-11 --meses 12
```

Reclassify history: payments from known tech providers (OpenAI, Anthropic, ElevenLabs, Twilio, Hetzner…) that still sit in other categories:
```bash
# List pending suggestions (default 50; --limite 0 = all). Show them to the user before applying.
.venv/bin/python cli.py sugerencias-tech
# Apply only the ones the user confirmed, or all of them
.venv/bin/python cli.py sugerencias-tech --aplicar --ids 267 270
.venv/bin/python cli.py sugerencias-tech --aplicar
```

Move a category into (or out of) the Tecnología & IA group so it shows up in that dashboard tab:
```bash
.venv/bin/python cli.py grupo-categoria --categoria "Dominios" --grupo "Tecnología & IA"
.venv/bin/python cli.py grupo-categoria --categoria "Dominios" --grupo ""
```

Every transaction returned by `listar`, `por-revisar`, `agregar` and `editar` includes `grupo` (`"Tecnología & IA"` or `null`).

Tech categories: `IA - Suscripciones` (monthly plans: ChatGPT Plus, Claude Pro…), `IA - API` (pay-per-use: OpenAI/Anthropic API, OpenRouter…), `Hosting & Infraestructura`, `Voz & Telefonía` (Twilio, Vapi, Deepgram…), `TTS & Audio IA` (ElevenLabs, Cartesia…), `Software & Herramientas`. Use them when logging these payments.

### 8. Inspect catalogs
```bash
.venv/bin/python cli.py catalogos
```
