import re
import hashlib
from functools import lru_cache
from pathlib import Path

import yaml
from typing import List, Dict, Any
from app.research.models import ResearchTask
from app.statistics.history_autofill import ALIASES_FILE, canonical_team_key, resolve_team_key

class QueryBuilder:
    # TODO bod 5: pořadí skupin dotazů pro prokládání. Čeština (discovery_cs) jde
    # první, aby limit `max_queries` nikdy nevynechal české ověřovací dotazy pro
    # Chance Ligu; následují anglické discovery, verifikace a primární zdroje.
    TYPE_ORDER = ("discovery_cs", "discovery", "verification", "primary")

    # Bod 5 (diagnostika NO_RESULT 17./18. kola): dvou- i tri-pismenne klubove
    # prefixy (FC/SK/FK/AC/MFK...) vracely v SearXNG cizi weby (FC Barcelona,
    # SK Beveren, Coolblue...), takze identitni filtr vyradil vse. Dotazy proto
    # pouzivaji kratke aliasy bez prefixu + "fotbal"/{competition} v ceskych sablonach.
    _CLUB_TOKENS = {
        "fc", "fk", "sk", "ac", "as", "sc", "afc", "sfc", "ssc", "mfk",
        "bk", "ks", "cf", "tj", "ifk", "bfc", "skfc",
    }

    def __init__(self, config_path: str = "config/research_queries.yaml"):
        self.config = self._load_config(config_path)

    def _load_config(self, path: str) -> Dict[str, Any]:
        try:
            with open(path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        except Exception:
            return {}

    def build_queries(self, task: ResearchTask) -> List[Dict[str, str]]:
        domain_templates = self.config.get(task.domain, {})
        queries = []

        context = {
            "home_team": self._search_team_name(task.home_team or ""),
            "away_team": self._search_team_name(task.away_team or ""),
            "competition": task.competition or "",
            "match_date": task.scheduled_at.strftime("%Y-%m-%d") if task.scheduled_at else "",
            "venue": task.venue or ""
        }

        for q_type, templates in domain_templates.items():
            for tpl in templates:
                try:
                    formatted = tpl.format(**context)
                    sanitized = self._sanitize_query(formatted)
                    if sanitized:
                        queries.append({
                            "query": sanitized,
                            "type": q_type.upper(),
                            "hash": self._hash_query(sanitized)
                        })
                except KeyError:
                    continue

        queries = self._deduplicate_queries(self._interleave_by_type(queries, domain_templates))
        # TODO bod 7: opravný pokus (attempt_number > 1) rotuje pořadí dotazů, aby
        # truncation na `max_queries` vybral jinou variantu než předchozí běh.
        variant = max(1, int(getattr(task, "attempt_number", 1) or 1))
        if variant > 1 and len(queries) > 1:
            offset = (variant - 1) % len(queries)
            queries = queries[offset:] + queries[:offset]
        return queries

    def build_fallback_queries(self, task: ResearchTask) -> List[Dict[str, str]]:
        """Druhá šance při prázdném hledání (EMPTY_SEARCH, běh 18. kola 7. 12. 2026):
        maximálně jednoduché dotazy "{tým} fotbal" / "{tým} football", které bing
        nevrátí s 0 výsledky ani při špatné kombinaci klíčových slov. Volá je
        ResearchEngine jen tehdy, když všechny plánované dotazy vrátily 0 raw výsledků.
        Očekávaná výstup pro týmy "Sigma Olomouc" / "FK Teplice": 4 dotazy
        typu FALLBACK — "Sigma Olomouc fotbal", "Sigma Olomouc football",
        "FK Teplice fotbal", "FK Teplice football" (bez duplicit týmů, každý
        dotaz sanitizován přes _sanitize_query)."""
        queries: List[Dict[str, str]] = []
        for team in dict.fromkeys([task.home_team or "", task.away_team or ""]):
            base = self._search_team_name(team)
            if not base:
                continue
            for tpl in ("{t} fotbal", "{t} football"):
                sanitized = self._sanitize_query(tpl.format(t=base))
                if sanitized:
                    queries.append({
                        "query": sanitized,
                        "type": "FALLBACK",
                        "hash": self._hash_query(sanitized),
                    })
        return self._deduplicate_queries(queries)[:4]

    def _interleave_by_type(self, queries: List[Dict[str, str]], domain_templates: Dict[str, Any]) -> List[Dict[str, str]]:
        """Prokládá skupiny dotazů (round-robin) v pořadí TYPE_ORDER.

        YAMP soubor i tak uvádí `discovery` první, takže dosud truncation na
        `max_queries` odřízla české a verifikační dotazy úplně. Prokládání
        zajistí, že v prvních `max_queries` dotazech je vždy zastoupena čeština
        i verifikace. Skupiny neuvedené v TYPE_ORDER zůstávají na konci v
        původním pořadí."""
        groups: Dict[str, List[Dict[str, str]]] = {}
        for q in queries:
            groups.setdefault(q["type"].lower(), []).append(q)

        if not any(t in groups for t in self.TYPE_ORDER[1:]) and len(groups) <= 1:
            return queries

        ordered_types = [t for t in self.TYPE_ORDER if t in groups]
        ordered_types += [t for t in groups if t not in self.TYPE_ORDER]

        interleaved = []
        idx = 0
        while len(interleaved) < len(queries):
            progressed = False
            for t in ordered_types:
                if idx < len(groups[t]):
                    interleaved.append(groups[t][idx])
                    progressed = True
            if not progressed:
                break
            idx += 1
        return interleaved

    @staticmethod
    @lru_cache(maxsize=8)
    def _canonical_display_names(path: str) -> Dict[str, str]:
        file = Path(path)
        if yaml is None or not file.exists():
            return {}
        try:
            data = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
        except Exception:
            return {}
        return {canonical_team_key(str(k)): str(k) for k in (data.get("aliases") or {})}

    @classmethod
    def _search_team_name(cls, name: str) -> str:
        if not name:
            return ""
        display = cls._canonical_display_names(str(ALIASES_FILE))
        resolved = resolve_team_key(name)
        if resolved in display:
            return display[resolved]
        return cls._strip_club_prefix(name) or name

    @classmethod
    def _strip_club_prefix(cls, name: str) -> str:
        tokens = name.split()
        while tokens:
            first = re.sub(r"\W", "", tokens[0], flags=re.UNICODE).lower()
            if first.isdigit() or first in cls._CLUB_TOKENS:
                tokens = tokens[1:]
            else:
                break
        return " ".join(tokens)

    def _sanitize_query(self, query: str) -> str:
        q = re.sub(r'\b(None|null|{}|\{\})\b', '', query, flags=re.IGNORECASE)
        q = re.sub(r'[^\w\s-]', ' ', q)
        q = ' '.join(q.split())
        return q if len(q) >= 3 else ""

    def _hash_query(self, query: str) -> str:
        return hashlib.sha256(query.lower().encode('utf-8')).hexdigest()

    def _deduplicate_queries(self, queries: List[Dict[str, str]]) -> List[Dict[str, str]]:
        seen = set()
        unique = []
        for q in queries:
            if q["hash"] not in seen:
                seen.add(q["hash"])
                unique.append(q)
        return unique
