"""Golden JSON tests for every read subcommand of cli.py against the deterministic seed DB."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
GOLDEN_DIR = Path(__file__).resolve().parent / "golden"

READ_COMMANDS: list[tuple[str, list[str]]] = [
    ("catalogos", ["catalogos"]),
    ("catalogos_todos", ["catalogos", "--todos"]),
    ("resumen_2026_11", ["resumen", "--mes", "2026-11"]),
    ("resumen_2026_11_josue", ["resumen", "--mes", "2026-11", "--quien", "Josue"]),
    ("resumen_2026_11_gastos", ["resumen", "--mes", "2026-11", "--tipo", "Gastos"]),
    ("listar_2026_11", ["listar", "--mes", "2026-11"]),
    ("listar_buscar_openai", ["listar", "--buscar", "OpenAI"]),
    ("listar_categoria_super", ["listar", "--categoria", "Supermercado", "--limite", "20"]),
    ("listar_metodo_efectivo", ["listar", "--metodo", "Efectivo", "--mes", "2026-11"]),
    ("por_revisar", ["por-revisar"]),
    ("tecnologia_2026_11", ["tecnologia", "--mes", "2026-11"]),
    ("tecnologia_2026_11_12m_josue", ["tecnologia", "--mes", "2026-11", "--meses", "12", "--quien", "Josue"]),
    ("sugerencias_tech", ["sugerencias-tech", "--limite", "0"]),
    ("presupuestos_2026_11", ["presupuestos", "--mes", "2026-11"]),
    ("presupuestos_2026_11_daniela", ["presupuestos", "--mes", "2026-11", "--quien", "Daniela"]),
    ("recurrentes", ["recurrentes"]),
    ("ahorros", ["ahorros"]),
]


def _run_cli(db_path: Path, args: list[str]) -> str:
    env = os.environ.copy()
    env["FINANZAS_DB_PATH"] = str(db_path)
    proc = subprocess.run(
        [sys.executable, str(ROOT_DIR / "cli.py"), *args],
        cwd=str(ROOT_DIR),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout


@pytest.mark.parametrize("name,args", READ_COMMANDS, ids=[c[0] for c in READ_COMMANDS])
def test_cli_read_command_matches_golden(seed_db_path, name, args):
    actual_raw = _run_cli(seed_db_path, args)
    actual = json.loads(actual_raw)
    assert actual.get("ok") is True

    golden_file = GOLDEN_DIR / f"{name}.json"
    if os.environ.get("UPDATE_GOLDENS") == "1":
        GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
        golden_file.write_text(actual_raw, encoding="utf-8")
        return

    assert golden_file.exists(), f"Missing golden file {golden_file}; run with UPDATE_GOLDENS=1"
    expected_raw = golden_file.read_text(encoding="utf-8")
    assert actual == json.loads(expected_raw)
    assert actual_raw == expected_raw


def test_cli_listar_buscar_literal_regex_chars(seed_db_path):
    # Metacharacters like '(' or '*' must be searched literally, never compiled as regex.
    for query in ("(", "[abc", "OPENAI *"):
        out = json.loads(_run_cli(seed_db_path, ["listar", "--buscar", query]))
        assert out["ok"] is True
