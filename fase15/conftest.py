"""Conftest para pruebas adversariales de Fase 1.5 sobre fase1/ (implementación original).

Configura sys.path para importar desde fase1/app/core (implementación original con defectos).
Cada prueba usa una BD temporal independiente.
"""
import os
import sys

# Asegurar que fase1/ esté en el path para importar su implementación original
FASE1_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fase1")
if FASE1_DIR not in sys.path:
    sys.path.insert(0, FASE1_DIR)

import pytest  # noqa: E402

from app.core.migrations import migrate_db  # noqa: E402
from app.core.unit_of_work import UnitOfWork  # noqa: E402


@pytest.fixture
def db_path(tmp_path):
    """Base de datos de fase1/ ya migrada (V1+V2, sin datos legacy)."""
    path = tmp_path / "test.db"
    migrate_db(path, backup=False)
    return path


@pytest.fixture
def uow(db_path):
    u = UnitOfWork(db_path)
    yield u
    u.close()