"""Conexión SQLite compartida y verificación de versiones mínimas (Tarea 1.1 / 1.3).

Versiones mínimas declaradas y documentadas (ver README_FASE1.md):
- Python >= 3.11  (probado con 3.11.4)
- SQLite >= 3.35  (probado con 3.42.0)

Cada conexión creada por `connect()` ejecuta SIEMPRE:
- PRAGMA foreign_keys = ON   (integridad referencial real, no solo de interfaz)
- PRAGMA busy_timeout        (espera ante bloqueos entre hilos/procesos)
- isolation_level = None     (autocommit; las transacciones se controlan
  explícitamente con BEGIN IMMEDIATE desde UnitOfWork)
"""

import sqlite3
import sys
from pathlib import Path

MIN_PYTHON = (3, 11)
MIN_SQLITE = (3, 35)

BUSY_TIMEOUT_MS = 30_000


def check_environment() -> None:
    """Lanza AssertionError si el entorno no cumple las versiones mínimas."""
    assert sys.version_info >= MIN_PYTHON, (
        f"Se requiere Python >= {MIN_PYTHON[0]}.{MIN_PYTHON[1]}, "
        f"hay {sys.version_info.major}.{sys.version_info.minor}"
    )
    assert sqlite3.sqlite_version_info >= MIN_SQLITE, (
        f"Se requiere SQLite >= {MIN_SQLITE[0]}.{MIN_SQLITE[1]}, "
        f"hay {sqlite3.sqlite_version}"
    )


def connect(db_path) -> sqlite3.Connection:
    """Abre una conexión con FK activadas y autocommit explícito."""
    check_environment()
    conn = sqlite3.connect(str(db_path), timeout=BUSY_TIMEOUT_MS / 1000.0,
                           isolation_level=None)  # autocommit; BEGIN lo controla UnitOfWork
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
    return conn


def default_db_path(db_name: str = "softemprende.db") -> Path:
    """Ruta por defecto de la base de datos (misma convención que baseline: app/data)."""
    if getattr(sys, "frozen", False):
        base_dir = Path(sys.executable).parent
    else:
        base_dir = Path(__file__).resolve().parents[1]
    data_dir = base_dir / "data"
    data_dir.mkdir(exist_ok=True)
    return data_dir / db_name
