"""Verze datasetu xG pro reprodukovatelné běhy modelu a backtestu (FOO-03).

Dataset nemá vlastní číslování verzí; verze se proto odvozuje otiskem
(fingerprint) obsahu: SHA-256 nad seřazenými řádky xG pozorování
(zápas, datum, domácí/hostující xG a npxg, zdroj/metrika) plus počty
a zdroje. Stejná data = stejná verze, jakákoli změna xG = jiná verze,
takže běhy backtestu nad různými daty jdou spolehlivě odlišit a porovnat.

Čtení je výhradně read-only (SQLite ``mode=ro``) a tolerantní k chybějícím
sloupcům/tabulkám ve starších DB – chybějící část se do otisku zapíše jako
prázdná a uvede v ``missing``.
"""
from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path
from typing import Any, Dict, List

DATASET_VERSION_FORMAT = "xg-dataset-v1"

_XG_COLUMNS = (
    "home_xg", "away_xg", "home_npxg", "away_npxg",
    "home_gs_adj_xg", "away_gs_adj_xg", "xg_metric_definition",
)


def _columns(conn: sqlite3.Connection, table: str) -> set:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _fmt(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.6f}"
    return str(value)


def xg_dataset_version(db_path: str) -> Dict[str, Any]:
    """Vrátí verzi/otisk xG datasetu v DB; DB nemění.

    Výsledek: ``version`` (``xg-dataset-v1:<12 hex>``), ``fingerprint``
    (plný SHA-256), počty zápasů s xG, zdroje metrik, rozsah dat
    a ``schema_version`` z ``system_info`` (pokud existuje).
    """
    path = Path(db_path)
    if not path.exists():
        raise FileNotFoundError(f"Databáze '{db_path}' neexistuje.")
    conn = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)
    try:
        missing: List[str] = []
        stat_cols = _columns(conn, "match_statistics")
        match_cols = _columns(conn, "matches")
        if not stat_cols or not match_cols:
            missing.append("match_statistics/matches")
            rows: List[tuple] = []
            present = []
        else:
            present = [c for c in _XG_COLUMNS if c in stat_cols]
            missing.extend(c for c in _XG_COLUMNS if c not in stat_cols)
            select = ["ms.match_id", "m.scheduled_at"] + [f"ms.{c}" for c in present]
            where = " OR ".join(f"ms.{c} IS NOT NULL" for c in present if c != "xg_metric_definition")
            sql = (
                f"SELECT {', '.join(select)} FROM match_statistics ms "
                "JOIN matches m ON m.id = ms.match_id"
                + (f" WHERE {where}" if where else "")
                + " ORDER BY m.scheduled_at, ms.match_id"
            )
            rows = conn.execute(sql).fetchall()

        digest = hashlib.sha256()
        digest.update(DATASET_VERSION_FORMAT.encode())
        for row in rows:
            digest.update(("|".join(_fmt(v) for v in row) + "\n").encode())
        fingerprint = digest.hexdigest()

        sources: List[str] = []
        if "xg_metric_definition" in present:
            idx = 2 + present.index("xg_metric_definition")
            sources = sorted({str(r[idx]) for r in rows if r[idx]})
        dates = [str(r[1]) for r in rows if r[1]]

        schema_version = None
        if _columns(conn, "system_info"):
            found = conn.execute(
                "SELECT value FROM system_info WHERE key='schema_version'").fetchone()
            schema_version = found[0] if found else None

        return {
            "version": f"{DATASET_VERSION_FORMAT}:{fingerprint[:12]}",
            "fingerprint": fingerprint,
            "matches_with_xg": len(rows),
            "sources": sources,
            "date_from": min(dates) if dates else None,
            "date_to": max(dates) if dates else None,
            "schema_version": schema_version,
            "missing_columns": missing,
        }
    finally:
        conn.close()
