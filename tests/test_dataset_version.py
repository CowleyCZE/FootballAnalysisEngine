"""FOO-03: verze datasetu xG (otisk obsahu) a strojově čitelný backtest."""
import hashlib
import json
import sqlite3

import pytest

from app.database.schema import initialize_database
from app.statistics.dataset_version import xg_dataset_version
from scripts import backtest


@pytest.fixture
def xg_db(tmp_path):
    path = str(tmp_path / "xg.db")
    initialize_database(path)
    with sqlite3.connect(path) as conn:
        conn.execute(
            "INSERT INTO teams(id, name, normalized_name) VALUES (1,'A','a'),(2,'B','b')")
        conn.execute(
            "INSERT INTO matches(id, competition, home_team_id, away_team_id, scheduled_at) "
            "VALUES (1,'Liga',1,2,'2026-08-01T15:00:00+00:00'),"
            "(2,'Liga',2,1,'2026-08-08T15:00:00+00:00')")
        conn.execute(
            "INSERT INTO match_statistics(match_id, home_goals, away_goals, home_xg, away_xg,"
            " xg_metric_definition) VALUES (1,2,1,1.5,0.8,'zdroj-a'),(2,0,0,0.9,1.1,'zdroj-a')")
    return path


def _digest(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def test_verze_datasetu_je_stabilni_a_meni_se_s_daty(xg_db):
    before = _digest(xg_db)
    first = xg_dataset_version(xg_db)
    assert first["version"].startswith("xg-dataset-v1:")
    assert first["matches_with_xg"] == 2
    assert first["sources"] == ["zdroj-a"]
    assert xg_dataset_version(xg_db)["version"] == first["version"]
    assert _digest(xg_db) == before  # jen čtení

    with sqlite3.connect(xg_db) as conn:
        conn.execute("UPDATE match_statistics SET home_xg=1.6 WHERE match_id=1")
    assert xg_dataset_version(xg_db)["version"] != first["version"]


def test_backtest_json_obsahuje_verzi_datasetu(xg_db, tmp_path, capsys):
    out = tmp_path / "backtest.json"
    code = backtest.main(["--db", xg_db, "--min-history", "1", "--json", str(out)])
    assert code in (0, 1)  # málo zápasů smí skončit 1, JSON ale vznikne vždy
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["dataset"]["version"] == xg_dataset_version(xg_db)["version"]
    assert payload["model_version"]
    assert payload["params"]["min_history"] == 1
    for key in ("exact_score_accuracy", "outcome_1x2_accuracy", "log_loss_1x2"):
        assert key in payload
