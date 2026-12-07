"""Centraln\u00ed konfigurace cesty k datab\u00e1zi (TODO audit bod 22).

Jedin\u00e9 m\u00edsto, kde se definuje `DB_PATH`; podporuje p\u0159epis prost\u0159ed\u00edm
`FOOTBALL_DB_PATH`, v\u00fdchoz\u00ed cesta je v\u017edy absolutn\u00ed v\u016fzhledem ke ko\u0159eni projektu,
tak\u017ee n\u00e1stroje (`menu.py`, API, workery) funguj\u00ed i ze jin\u00e9ho pracovn\u00edho adres\u00e1\u0159e.
"""
import os

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_DB_PATH = os.path.join(PROJECT_ROOT, "database", "football.db")


def get_db_path() -> str:
    """Vr\u00e1t\u00ed cestu k datab\u00e1zi: prom\u011bnn\u00e1 prost\u0159ed\u00ed `FOOTBALL_DB_PATH` m\u00e1 p\u0159ednost."""
    return os.environ.get("FOOTBALL_DB_PATH") or DEFAULT_DB_PATH


DB_PATH = get_db_path()
