import re
import hashlib
import yaml
from typing import List, Dict, Any
from app.research.models import ResearchTask

class QueryBuilder:
    # TODO bod 5: pořadí skupin dotazů pro prokládání. Čeština (discovery_cs) jde
    # první, aby limit `max_queries` nikdy nevynechal české ověřovací dotazy pro
    # Chance Ligu; následují anglické discovery, verifikace a primární zdroje.
    TYPE_ORDER = ("discovery_cs", "discovery", "verification", "primary")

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
            "home_team": task.home_team or "",
            "away_team": task.away_team or "",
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
