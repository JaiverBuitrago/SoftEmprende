"""Tarea 1.1: versiones mínimas declaradas y verificables."""

import sqlite3
import sys

from app.core.db import MIN_PYTHON, MIN_SQLITE, check_environment, connect


def test_min_python_version():
    assert sys.version_info >= MIN_PYTHON >= (3, 11)


def test_min_sqlite_version():
    assert sqlite3.sqlite_version_info >= MIN_SQLITE >= (3, 35)


def test_check_environment_no_lanza():
    check_environment()


def test_every_connection_enables_foreign_keys(db_path):
    # Tarea 1.3: PRAGMA foreign_keys=ON en CADA conexión creada por connect()
    conn = connect(db_path)
    try:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    finally:
        conn.close()
