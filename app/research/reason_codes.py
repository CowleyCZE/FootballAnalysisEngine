"""TODO bod 8 – strojově čitelné kategorie důvodů research výsledku a jejich retryability.

Kategorie rozlišují technickou chybu (vyhledávání, stažení) od obsahového
`NO_RESULT` (filtr, nedostatek důkazů, legitimní nenalezení). Mapování do
`research_tasks`/job statusů zůstává kompatibilní: mění se jen doplňková
metadata (`reason_code`, `retriable`), ne samotné task statusy.
"""
from enum import Enum


class ResearchReason(str, Enum):
    EMPTY_SEARCH = "EMPTY_SEARCH"                    # SearXNG nevrátil žádné raw výsledky
    ENGINE_OUTAGE = "ENGINE_OUTAGE"                  # všechny dotazy selhaly / enginy neodpověděly
    FILTERED_OUT = "FILTERED_OUT"                    # raw výsledky existovaly, filtr vše vyřadil
    SOURCE_POLICY = "SOURCE_POLICY"                  # málo zdrojů nebo nezávislých vydavatelů
    SOURCE_FETCH_ERROR = "SOURCE_FETCH_ERROR"        # stažení selhalo (403, timeout, …)
    PARSE_ERROR = "PARSE_ERROR"                      # staženo, ale žádný dokument neprošel parsováním
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"  # parsováno, ale žádný ověřený claim
    LEGITIMATE_NOT_FOUND = "LEGITIMATE_NOT_FOUND"    # legitimní nenalezení informace (např. absence)


# Dočasné technické chyby se vyplatí opakovat (omezený backoff přes job retry);
# obsahové důvody retry se stejným dotazem nemají smysl.
RETRIABLE_REASONS = frozenset({
    ResearchReason.EMPTY_SEARCH.value,
    ResearchReason.ENGINE_OUTAGE.value,
    ResearchReason.SOURCE_FETCH_ERROR.value,
})


def reason_retriable(reason) -> bool:
    """True, pokud důvod dává smysl opakovat (technická/výpadková chyba)."""
    if reason is None:
        return False
    return str(getattr(reason, "value", reason)) in RETRIABLE_REASONS
