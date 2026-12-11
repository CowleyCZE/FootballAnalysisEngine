import uuid
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import List, Dict, Any, Optional

import yaml

from app.research.models import ResearchTask, ResearchStatus, ClaimStatus
from app.research.reason_codes import ResearchReason, reason_retriable
from app.research.research_result import ResearchResult, ResearchMetrics
from app.research.query_builder import QueryBuilder
from app.research.source_registry import SourceRegistry
from app.research.source_policy import SourcePolicy
from app.research.source_selector import SourceSelector
from app.research.search_adapter import SearchAdapter
from app.search.models import SearchResult
from app.search.searxng_client import SearXNGResponseError
from app.research.document_processor import DocumentProcessor
from app.research.evidence_extractor import EvidenceExtractor
from app.research.team_mention import filter_by_team_mention
from app.research.claim_builder import ClaimBuilder
from app.research.claim_validator import ClaimValidator
from app.research.rivalry_guard import rivalry_rejection_reason
from app.research.conflict_detector import ConflictDetector
from app.database.research_repository import ResearchRepository


# Jazyk SearXNG dotazu podle soutěže (běh 8. 12. 2026: language=all vedl u Bing
# k mezinárodnímu šumu a 0 výsledků i pro jednoduché dotazy; docs/cli_report_2026-12-08c.md).
_SEARCH_LANGUAGE_CONFIG = None


def _load_search_language_config() -> Dict[str, Any]:
    global _SEARCH_LANGUAGE_CONFIG
    if _SEARCH_LANGUAGE_CONFIG is None:
        try:
            with open("config/search_language.yaml", "r", encoding="utf-8") as f:
                _SEARCH_LANGUAGE_CONFIG = yaml.safe_load(f) or {}
        except Exception:
            _SEARCH_LANGUAGE_CONFIG = {}
    return _SEARCH_LANGUAGE_CONFIG


class _InjectedSearchAdapter:
    """Compatibility adapter for explicitly injected legacy search clients."""

    def __init__(self, client):
        self.client = client

    def search(self, query, **kwargs) -> List[SearchResult]:
        raw_results = self.client.search(query)
        if raw_results is None:
            return []
        if not isinstance(raw_results, list):
            raw_results = list(raw_results)

        normalized = []
        for item in raw_results:
            if isinstance(item, SearchResult):
                normalized.append(item)
                continue
            if not isinstance(item, dict):
                continue
            normalized.append(
                SearchResult(
                    title=str(item.get("title", "")),
                    url=str(item.get("url", "")),
                    content=str(item.get("content", item.get("text", ""))),
                    engine=item.get("engine"),
                    category=item.get("category"),
                    published_at=item.get("published_at"),
                    score=float(item.get("score", 0.0) or 0.0),
                    relevance=int(item.get("relevance", 0) or 0),
                    source_type=str(item.get("source_type", "search")),
                    retrieved_at=item.get("retrieved_at"),
                )
            )
        return normalized


# Doporučení pro obsluhu, když selže SearXNG (blokace enginů, revertovaná konfigurace).
_SEARXNG_CONFIG_HINT = (
    "zkontrolujte konfiguraci SearXNG (scripts/configure_searxng.py, "
    "očekáváno bing + wikipedia, duckduckgo/yahoo zakázané) a restartujte SearXNG kontejner"
)


class ResearchEngine:
    def __init__(
        self,
        search_client=None,
        crawler=None,
        repository: Optional[ResearchRepository] = None,
        search_adapter: Optional[SearchAdapter] = None,
    ):
        self.search_client = search_client
        self.crawler = crawler
        self.repository = repository or ResearchRepository()
        self.query_builder = QueryBuilder()
        self.source_registry = SourceRegistry()
        self.source_policy = SourcePolicy()
        self.source_selector = SourceSelector(self.source_registry)
        if search_adapter is not None:
            self.search_adapter = search_adapter
        elif search_client is not None:
            self.search_adapter = _InjectedSearchAdapter(search_client)
        else:
            self.search_adapter = SearchAdapter()
        self.document_processor = DocumentProcessor()
        self.evidence_extractor = EvidenceExtractor()
        self.claim_builder = ClaimBuilder()
        self.claim_validator = ClaimValidator()
        self.conflict_detector = ConflictDetector()

    def _crawl_parallel(self, urls: List[str]) -> List[Dict[str, Any]]:
        """Stáhne URL paralelně (`FAE_CRAWL_WORKERS`, výchozí 4), výsledky ve stejném pořadí.
        Chyba jedné URL nikdy nesmí shodit celý research – vrátí se `{"status": "error"}`."""
        def one(url: str) -> Dict[str, Any]:
            try:
                res = self.crawler.crawl(url)
                return res if isinstance(res, dict) else {"status": "error", "url": url, "error": "invalid crawler result"}
            except Exception as exc:
                return {"status": "error", "url": url, "error": str(exc)}

        try:
            workers = max(1, int(os.getenv("FAE_CRAWL_WORKERS", "4") or 4))
        except ValueError:
            workers = 4
        if workers == 1 or len(urls) <= 1:
            return [one(url) for url in urls]
        with ThreadPoolExecutor(max_workers=min(workers, len(urls))) as pool:
            return list(pool.map(one, urls))

    @staticmethod
    def _search_language(task: ResearchTask) -> str:
        """Jazyk SearXNG dotazu podle soutěže (config/search_language.yaml).
        Env FAE_SEARCH_LANGUAGE přepíše; 'all' znamená bez jazykové restrikce.
        Očekávané chování (case-insensitive substring na názvu soutěže):
          - česká soutěž: task.competition="Chance Liga" -> "cs-CZ" (pravidlo
            match: ["chance liga", ...] v config/search_language.yaml);
          - mezinárodní soutěž: task.competition="Premier League" -> "all";
          - env FAE_SEARCH_LANGUAGE=en -> vždy "en" (debugging, přepíše config)."""
        override = (os.getenv("FAE_SEARCH_LANGUAGE") or "").strip()
        if override:
            return override
        config = _load_search_language_config()
        competition = (str(getattr(task, "competition", "") or "")).strip().lower()
        for rule in config.get("rules") or []:
            for pattern in rule.get("match") or []:
                if str(pattern).strip().lower() in competition:
                    return str(rule.get("language") or "").strip() or str(config.get("default") or "all")
        return str(config.get("default") or "all")

    def _search_one(self, task: ResearchTask, q: Dict[str, Any]):
        """Jeden dotaz -> (výsledky, chyba, diagnostika). Diagnostika se čte hned ve stejném vlákně
        (`last_diagnostics` je vláknově lokální). Chyba se nevyhazuje, vrací se volajícímu."""
        team_name = self.subject_team_name(task)
        h2h_query = task.domain == "HEAD_TO_HEAD"
        try:
            res = self.search_adapter.search(
                q["query"],
                team="" if h2h_query else team_name,
                domain=task.domain,
                priority=task.priority,
                language=self._search_language(task),
                reason=q.get("type", ""),
                data_cutoff_at=task.data_cutoff_at,
                home_team=task.home_team if h2h_query else None,
                away_team=task.away_team if h2h_query else None,
                competition=task.competition if h2h_query else None,
            )
        except Exception as exc:
            return [], exc, None
        res = res if res is not None else []
        diag = getattr(res, "diagnostics", None) or getattr(self.search_adapter, "last_diagnostics", None)
        if not team_name and not h2h_query:
            # Zápasová doména bez týmového subjektu (GENERAL, EXPECTED_LINEUPS, RIVALRY, ...): SearchEngine zde identitu
            # neověřuje, proto se před stahováním vyžaduje zmínka domácího nebo hostujícího týmu (běh M976_e7ab).
            try:
                res = filter_by_team_mention(res, task.domain, task.home_team, task.away_team)
            except Exception:
                logging.getLogger(__name__).exception("Předfiltr zmínky týmu selhal (doména %s)", task.domain)
        return res, None, diag

    @staticmethod
    def _aggregate_search_diagnostics(diags) -> Dict[str, Any]:
        """Součty strukturované diagnostiky přes všechny dotazy (TODO bod 2).
        `diags` obsahuje None pro dotazy s chybou nebo legacy adapterem bez diagnostiky."""
        totals = {
            "raw_results": 0,
            "unique_urls": 0,
            "sport_filtered": 0,
            "cutoff_filtered": 0,
            "identity_passed": 0,
            "queries_with_diagnostics": 0,
            "diagnostics_available": False,
            "drop_reasons": [],
            "identity_dropped_samples": [],
        }
        for diag in diags:
            if diag is None:
                continue
            totals["queries_with_diagnostics"] += 1
            totals["diagnostics_available"] = True
            totals["raw_results"] += getattr(diag, "raw_count", 0) or 0
            totals["unique_urls"] += getattr(diag, "dedup_count", 0) or 0
            totals["sport_filtered"] += getattr(diag, "sport_filtered_count", 0) or 0
            totals["cutoff_filtered"] += getattr(diag, "cutoff_filtered_count", 0) or 0
            totals["identity_passed"] += getattr(diag, "final_count", 0) or 0
            reasons = getattr(diag, "drop_reasons", None) or []
            totals["drop_reasons"].extend(reasons)
            samples = getattr(diag, "identity_dropped_samples", None) or []
            totals["identity_dropped_samples"].extend(samples)
        totals["drop_reasons"] = totals["drop_reasons"][:10]
        totals["identity_dropped_samples"] = totals["identity_dropped_samples"][:3]
        return totals

    def _build_diagnostics(self, metrics: ResearchMetrics, search_diag: Dict[str, Any],
                           crawl_error_samples: List[str]) -> Dict[str, Any]:
        return {
            "search": {
                "queries_planned": metrics.queries_count,
                "queries_failed": metrics.queries_failed,
                **search_diag,
            },
            "sources": {
                "selected": metrics.sources_selected,
                "crawled": metrics.sources_crawled,
                "crawl_failed": metrics.crawl_failed_count,
                "crawl_error_samples": crawl_error_samples[:3],
                "documents_parsed": metrics.documents_parsed,
            },
            "claims": {
                "extracted": metrics.claims_count,
                "valid": metrics.valid_claims_count,
                "conflicts": metrics.conflicts_count,
            },
        }

    @staticmethod
    def _derive_no_result_reason(task: ResearchTask, metrics: ResearchMetrics,
                                 search_diag: Dict[str, Any]) -> tuple:
        """TODO bod 8: strojově čitelný důvod obsahového/technického prázdného výsledku.
        Vrací (ResearchReason, retriable) podle toho, KDE pipeline skončila naprázdno."""
        from app.orchestrator.policies import ResearchPolicy

        if metrics.sources_crawled == 0 and metrics.crawl_failed_count > 0:
            return ResearchReason.SOURCE_FETCH_ERROR, True
        if metrics.sources_selected > 0 and metrics.sources_crawled == 0:
            return ResearchReason.SOURCE_FETCH_ERROR, True
        if metrics.sources_crawled > 0 and metrics.documents_parsed == 0:
            return ResearchReason.PARSE_ERROR, False
        if metrics.documents_parsed > 0 and metrics.valid_claims_count == 0:
            if task.domain in ResearchPolicy.NO_RESULT_ACCEPTED_DOMAINS:
                return ResearchReason.LEGITIMATE_NOT_FOUND, False
            return ResearchReason.INSUFFICIENT_EVIDENCE, False
        if search_diag.get("diagnostics_available"):
            if search_diag.get("raw_results", 0) == 0:
                return ResearchReason.EMPTY_SEARCH, True
            return ResearchReason.FILTERED_OUT, False
        return ResearchReason.EMPTY_SEARCH, True

    def _search_parallel(self, task: ResearchTask, planned: List[Dict[str, Any]]) -> List[tuple]:
        """Spustí dotazy souběžně (`FAE_SEARCH_WORKERS`, výchozí 3; 1 = sekvenčně). Výsledky jsou ve
        stejném pořadí jako dotazy; DB zápisy a vyhazování chyb dělá volající v jednom vlákně.
        Odstup startů požadavků na SearXNG nadále hlídají `SEARXNG_MIN_INTERVAL_SECONDS` a host-zámek."""
        try:
            workers = max(1, int(os.getenv("FAE_SEARCH_WORKERS", "3") or 3))
        except ValueError:
            workers = 3
        if workers == 1 or len(planned) <= 1:
            return [self._search_one(task, q) for q in planned]
        with ThreadPoolExecutor(max_workers=min(workers, len(planned))) as pool:
            return list(pool.map(lambda q: self._search_one(task, q), planned))

    @staticmethod
    def subject_team_name(task: ResearchTask) -> str:
        """Subjekt claimů podle domény (TODO 3.3): *_HOME -> domácí, *_AWAY -> hosté,
        ostatní (GENERAL, HEAD_TO_HEAD, REFEREE, RIVALRY, ...) = zápasová doména
        bez týmu (prázdný řetězec), nikdy ne „hosté jinak“."""
        domain = task.domain or ""
        if domain == "TEAM_PROFILE":
            return task.home_team
        if domain.endswith("_HOME"):
            return task.home_team
        if domain.endswith("_AWAY"):
            return task.away_team
        return ""

    def execute(self, task: ResearchTask) -> ResearchResult:
        start_time = time.time()
        exec_uuid = f"EXEC-{uuid.uuid4().hex[:8]}"
        session_uuid = f"RS-{uuid.uuid4().hex[:8]}"
        metrics = ResearchMetrics()

        self.repository.mark_task_running(task.task_id, task.attempt_number)
        exec_id = self.repository.create_execution(exec_uuid, task.task_id, task.attempt_number)
        search_diag: Dict[str, Any] = self._aggregate_search_diagnostics([])
        first_search_error: Optional[Exception] = None
        failed_queries = 0

        try:
            session_id = self.repository.create_session(
                session_uuid, task.run_id, task.task_id, task.domain
            )
            queries = self.query_builder.build_queries(task)
            metrics.queries_count = len(queries)
            planned_queries = queries[: self.source_policy.get_strategy(task.domain).get("max_queries", len(queries))]
            search_results = []
            diag_warnings: List[str] = []

            failed_queries = 0
            query_diags = []
            unresponsive_notes: List[str] = []

            for q, (res, search_err, diag) in zip(planned_queries, self._search_parallel(task, planned_queries)):
                query_diags.append(diag)
                if diag and hasattr(diag, "drop_reasons") and diag.drop_reasons:
                    diag_warnings.extend(diag.drop_reasons)
                for note in (getattr(diag, "engine_errors", None) or []) if diag else []:
                    note_text = str(note).split("?", 1)[0][:180]
                    if note_text and note_text not in unresponsive_notes:
                        unresponsive_notes.append(note_text)

                try:
                    self.repository.save_query(session_id, q["query"], q["type"], q["hash"], len(res) if res else 0)
                except Exception as q_err:
                    pass

                if search_err is not None:
                    # Jeden vypršelý dotaz nesmí shodit celou doménu (běh M976: ReadTimeout → 8× FAILED).
                    failed_queries += 1
                    first_search_error = first_search_error or search_err
                    diag_warnings.append(f"Dotaz selhal ({type(search_err).__name__}): {q['query'][:80]}")
                    continue

                search_results.extend(res)

            metrics.queries_failed = failed_queries
            search_diag = self._aggregate_search_diagnostics(query_diags)
            metrics.raw_results_count = search_diag["raw_results"]
            metrics.unique_url_count = search_diag["unique_urls"]
            metrics.sport_filtered_count = search_diag["sport_filtered"]
            metrics.cutoff_filtered_count = search_diag["cutoff_filtered"]
            metrics.identity_filtered_count = search_diag["identity_passed"]

            # Druhá šance při EMPTY_SEARCH (běh 18. kola 7. 12. 2026): když plánované dotazy
            # nevedly na žádné raw výsledky (0 výsledků nebo výjimka), zkusí se ještě
            # maximálně jednoduché fallback dotazy "{tým} fotbal" / "{tým} football".
            # Běh 20261208_000746: fallback se dříve nespustil, když už některý dotaz
            # selhal výjimkou, a neukládal se do research_queries – oboí opraveno.
            if not search_results:
                fallback_queries = self.query_builder.build_fallback_queries(task)
                if fallback_queries:
                    logging.getLogger(__name__).info(
                        "Fallback: task %s (domain %s) - vsechny planovane dotazy prazdne, zkousim %d fallback dotazu",
                        task.task_id, task.domain, len(fallback_queries),
                    )
                    fallback_errors: List[Exception] = []
                    fallback_raw = 0
                    fallback_dropped = 0
                    for q, (res, search_err, diag) in zip(fallback_queries, self._search_parallel(task, fallback_queries)):
                        if diag is not None:
                            query_diags.append(diag)
                            for note in getattr(diag, "engine_errors", None) or []:
                                note_text = str(note).split("?", 1)[0][:180]
                                if note_text and note_text not in unresponsive_notes:
                                    unresponsive_notes.append(note_text)
                        try:
                            self.repository.save_query(session_id, q["query"], q["type"], q["hash"], len(res) if res else 0)
                        except Exception:
                            pass
                        if search_err is not None:
                            fallback_errors.append(search_err)
                            continue
                        if diag is not None:
                            fallback_raw += getattr(diag, "raw_count", 0) or 0
                        # len(res) zahrnuje i prefilter zmínky týmu v _search_one,
                        # který se v diag.final_count neodráží.
                        fallback_dropped += (getattr(diag, "raw_count", 0) or 0) - (len(res) if res else 0)
                        search_results.extend(res)
                    metrics.queries_count += len(fallback_queries)
                    metrics.queries_failed += len(fallback_errors)
                    search_diag = self._aggregate_search_diagnostics(query_diags)
                    metrics.raw_results_count = search_diag["raw_results"]
                    metrics.unique_url_count = search_diag["unique_urls"]
                    metrics.sport_filtered_count = search_diag["sport_filtered"]
                    metrics.cutoff_filtered_count = search_diag["cutoff_filtered"]
                    metrics.identity_filtered_count = search_diag["identity_passed"]
                    if not search_results and fallback_errors and len(fallback_errors) == len(fallback_queries):
                        first_search_error = first_search_error or fallback_errors[0]
                    logging.getLogger(__name__).info(
                        "Fallback: task %s - raw=%d, vyrazeno filtry=%d, pouzito=%d, chybne dotazy=%d",
                        task.task_id, fallback_raw, fallback_dropped, len(search_results), len(fallback_errors),
                    )

            if first_search_error is not None and not search_results:
                # všechny dotazy selhaly (SearXNG nedostupný) → skutečné FAILED se jménem výjimky
                raise first_search_error

            metrics.search_results_count = len(search_results)
            if not search_results:
                self.repository.complete_execution(exec_id, "NO_RESULT")
                metrics.duration_ms = int((time.time() - start_time) * 1000)
                final_warnings = diag_warnings if diag_warnings else [
                    f"Vyhledávání nevrátilo žádné použitelné výsledky pro doménu '{task.domain}' (raw_count=0 nebo vše vyřazeno filtrem)."
                ]
                reason, retriable = self._derive_no_result_reason(task, metrics, search_diag)
                return ResearchResult(
                    task_id=task.task_id,
                    execution_id=exec_uuid,
                    status=ResearchStatus.NO_RESULT,
                    warnings=final_warnings,
                    metrics=metrics,
                    diagnostics=self._build_diagnostics(metrics, search_diag, []),
                    reason_code=reason.value,
                    retriable=retriable,
                )

            selector_results = [
                {
                    "title": result.title,
                    "url": result.url,
                    "content": result.content,
                    "score": getattr(result, "relevance", result.score),
                    "relevance": getattr(result, "relevance", 0),
                    "source_type": result.source_type,
                    "published_at": result.published_at,
                }
                for result in search_results
            ]
            strategy = self.source_policy.get_strategy(task.domain)

            # Search may return the same URL multiple times across query variants.
            # Source policy counts unique source documents, so deduplicate by the
            # normalized selector URL before checking minimum source thresholds.
            unique_selector_results = {}
            for result in selector_results:
                url = self.source_selector.normalize_url(result.get("url", ""))
                if not url:
                    continue
                existing = unique_selector_results.get(url)
                if existing is None or result.get("relevance", 0) > existing.get("relevance", 0):
                    unique_selector_results[url] = result

            candidates = self.source_selector.select_candidates(
                list(unique_selector_results.values()), avoid_publishers=task.avoid_sources)
            metrics.sources_selected = len(candidates)
            publisher_ids = {c.get("publisher_id") for c in candidates if c.get("publisher_id")}
            min_sources = int(strategy.get("min_sources", 1))
            min_independent = int(strategy.get("min_independent_sources", 1))
            if len(candidates) < min_sources or len(publisher_ids) < min_independent:
                self.repository.complete_execution(exec_id, "NO_RESULT")
                metrics.duration_ms = int((time.time() - start_time) * 1000)
                return ResearchResult(
                    task_id=task.task_id,
                    execution_id=exec_uuid,
                    status=ResearchStatus.NO_RESULT,
                    warnings=[
                        f"Source policy not satisfied: {len(candidates)}/{min_sources} sources, "
                        f"{len(publisher_ids)}/{min_independent} independent publishers"
                    ],
                    sources_count=len(candidates),
                    metrics=metrics,
                    diagnostics=self._build_diagnostics(metrics, search_diag, []),
                    reason_code=ResearchReason.SOURCE_POLICY.value,
                    retriable=False,
                )
            crawled_docs = []
            for cand in candidates:
                self.repository.save_source_candidate(session_id, cand["url"], cand["domain"], cand["source_type"], cand["score"], True)
            # Stahování probíhá paralelně (sítť + Playwright jsou nejpomalejší část); DB zápisy,
            # zpracování dokumentů a metriky zůstávají v jednom vlákně a v původním pořadí kandidátů.
            crawl_results = self._crawl_parallel([cand["url"] for cand in candidates])
            crawl_error_samples: List[str] = []
            for cand, crawl_res in zip(candidates, crawl_results):
                if crawl_res.get("status") == "success":
                    metrics.sources_crawled += 1
                    doc = self.document_processor.process(crawl_res)
                    if doc["quality"] == "VALID":
                        crawled_docs.append(doc)
                        metrics.documents_parsed += 1
                else:
                    metrics.crawl_failed_count += 1
                    error = str(crawl_res.get("error") or crawl_res.get("status_code") or "neznámá chyba")[:120]
                    crawl_error_samples.append(f"{(cand.get('url') or '')[:80]} ({error})")

            all_evidence = []
            subject_team = self.subject_team_name(task)
            entities = [subject_team] if subject_team else [task.home_team, task.away_team]
            for doc in crawled_docs:
                try:
                    extracted = self.evidence_extractor.extract_evidence(
                        doc, task.domain, entities=entities, competition=task.competition)
                except TypeError:  # vstřiknutý/legacy extraktor bez parametru `competition`
                    extracted = self.evidence_extractor.extract_evidence(doc, task.domain, entities=entities)
                all_evidence.extend(extracted)

            team_name = self.subject_team_name(task)
            claims = self.claim_builder.build_claims_from_evidence(all_evidence, team_name)
            metrics.claims_count = len(claims)
            claims = self.claim_validator.validate_claims(claims, task.data_cutoff_at)
            # TODO 12.3: tvrzení o derby/rivalitě musí v kontextu zmiňovat OBA soupeře z úkolu (jinak zamítnuto).
            for claim in claims:
                if claim.predicate == "rivalry_context" and claim.status == ClaimStatus.VALID:
                    reason = rivalry_rejection_reason(str(claim.object_value), task.home_team, task.away_team)
                    if reason:
                        claim.status = ClaimStatus.REJECTED
                        claim.reject_reason = reason
            if hasattr(self.claim_validator, "apply_source_weights"):
                claims = self.claim_validator.apply_source_weights(claims, self.source_registry)
            claims = self.conflict_detector.detect_and_resolve(claims)
            valid_claims = [c for c in claims if c.status == ClaimStatus.VALID]
            conflicted_claims = [c for c in claims if c.status == ClaimStatus.CONFLICTED]
            metrics.valid_claims_count = len(valid_claims)
            metrics.conflicts_count = len(conflicted_claims)

            claims_data = []
            for c in claims:
                claims_data.append({
                    "match_id": task.match_id,
                    "subject": c.subject,
                    "predicate": c.predicate,
                    "object": c.object_value,
                    "normalized_value": c.normalized_value,
                    "source_date": c.source_date.isoformat() if c.source_date else None,
                    "date_source": getattr(c, "date_source", None),
                    "confidence": c.confidence,
                    "status": c.status.value,
                    "evidence_list": [
                        {"document_id": ev.document_id, "source_url": ev.source_url, "text_fragment": ev.text_fragment, "published_at": ev.published_at.isoformat() if ev.published_at else None}
                        for ev in c.evidence_list
                    ],
                })
            self.repository.save_claims_and_evidence(task.run_id, task.task_id, claims_data)

            status = ResearchStatus.SUCCESS
            if conflicted_claims:
                status = ResearchStatus.CONFLICTED
            elif not valid_claims:
                status = ResearchStatus.NO_RESULT
            metrics.duration_ms = int((time.time() - start_time) * 1000)
            self.repository.complete_execution(exec_id, status.value)
            reason = retriable = None
            if status == ResearchStatus.NO_RESULT:
                reason, retriable = self._derive_no_result_reason(task, metrics, search_diag)
            return ResearchResult(task_id=task.task_id, execution_id=exec_uuid, status=status, claims=claims, sources_count=metrics.sources_selected, documents_count=metrics.documents_parsed, evidence_count=len(all_evidence), conflicts_count=len(conflicted_claims), metrics=metrics, diagnostics=self._build_diagnostics(metrics, search_diag, crawl_error_samples), reason_code=reason.value if reason else None, retriable=retriable)

        except Exception as e:
            # Běh M976: 8× FAILED s prázdnou chybou (výjimka s prázdným `str(e)`, nic v logu) → vždy typ výjimky + traceback.
            logging.getLogger(__name__).exception("Research %s (task %s) selhal", task.domain, task.task_id)
            detail = f"{type(e).__name__}: {e}".rstrip(": ")
            hint_parts: List[str] = []
            if unresponsive_notes:
                hint_parts.append("neodpovídající enginy: " + ", ".join(unresponsive_notes[:4]))
            if isinstance(e, SearXNGResponseError) or unresponsive_notes:
                hint_parts.append(_SEARXNG_CONFIG_HINT)
            if hint_parts:
                detail = f"{detail}; {'; '.join(hint_parts)}"
            self.repository.complete_execution(exec_id, "FAILED", detail)
            metrics.duration_ms = int((time.time() - start_time) * 1000)
            reason = ResearchReason.ENGINE_OUTAGE if (first_search_error is not None or failed_queries) else None
            return ResearchResult(task_id=task.task_id, execution_id=exec_uuid, status=ResearchStatus.FAILED, warnings=[detail], metrics=metrics, diagnostics=self._build_diagnostics(metrics, search_diag, []), reason_code=reason.value if reason else None, retriable=reason_retriable(reason) if reason else None)
