import os
import hashlib
import json
import asyncio
import logging
import threading

try:
    from playwright.async_api import async_playwright
    PLAYWRIGHT_AVAILABLE = True
except ImportError:
    PLAYWRIGHT_AVAILABLE = False

from app.crawler.models import CrawlResult, ParsedDocument
from app.crawler.config import load_crawler_settings
from app.crawler.http_client import HTTPClient
from app.crawler.rate_limiter import DomainRateLimiter
from app.parser.html_parser import HTMLParser

logger = logging.getLogger(__name__)

# Playwright (5–15 s na stránku, Chromium v paměti) má smysl jen u stránek, které obsah dokreslují JavaScriptem.
_JS_APP_MARKERS = (
    'id="root"', "id='root'", 'id="app"', 'id="__next"', "__next_data__", 'id="__nuxt"', "window.__nuxt__",
    "ng-app", "ng-version", "data-reactroot", "data-server-rendered",
    "enable javascript", "requires javascript", "javascript is required", "javascript is disabled",
    "povolte javascript", "zapněte javascript", "vyžaduje javascript",
)
_JS_MIN_SCRIPT_TAGS = 3


def looks_js_rendered(html: str) -> bool:
    """Odhad, zda krátká stránka je prázdná kvůli klientskému renderování (SPA), a ne proto, že je
    skutečně prázdná/chybová/přesměrovací. Jen v prvním případě se vyplatí spustit Playwright."""
    low = (html or "").lower()
    if not low:
        return False
    return low.count("<script") >= _JS_MIN_SCRIPT_TAGS or any(marker in low for marker in _JS_APP_MARKERS)

# Chromium je paměťově náročný: při paralelním crawlu běží najednou nejvýše N prohlížečů.
_PLAYWRIGHT_SLOTS = threading.BoundedSemaphore(max(1, int(os.getenv("FAE_PLAYWRIGHT_CONCURRENCY", "2") or 2)))

class EngineCrawler:
    def __init__(self, user_agent: str | None = None):
        # Hodnoty z config/crawler.yaml (TODO 5.3); explicitní user_agent má přednost.
        self.settings = load_crawler_settings()
        self.http_client = HTTPClient(user_agent=user_agent, settings=self.settings)
        self.rate_limiter = DomainRateLimiter(interval_seconds=self.settings.rate_limit_interval_seconds)
        self.parser = HTMLParser()

    async def fetch_with_playwright(self, url: str) -> CrawlResult:
        if not self.settings.javascript_enabled:
            return CrawlResult(url=url, success=False, error="JavaScript rendering is disabled in config/crawler.yaml")
        if not PLAYWRIGHT_AVAILABLE:
            logger.warning(
                "[CRAWLER] Playwright není nainstalován – JS stránky se nevyrenderují (pip install playwright && playwright install chromium): %s", url)
            return CrawlResult(url=url, success=False, error="Playwright is not installed")
        try:
            # Blokující zámek je v pořádku: každé crawl vlákno má vlastní event loop.
            with _PLAYWRIGHT_SLOTS:
              async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                page = await browser.new_page()
                await page.goto(url, timeout=int(self.settings.javascript_timeout_seconds * 1000), wait_until="networkidle")
                content = await page.content()
                await browser.close()

                return CrawlResult(
                    url=url,
                    final_url=url,
                    status_code=200,
                    content_length=len(content),
                    success=True,
                    html=content,
                    used_playwright=True
                )
        except Exception as e:
            hint = " (chybí prohlížeč? spusť : playwright install chromium)" if "Executable doesn't exist" in str(e) else ""
            logger.warning("[CRAWLER] Playwright fallback selhal pro %s: %s%s", url, e, hint)
            return CrawlResult(url=url, success=False, error=f"Playwright error: {str(e)}")

    async def crawl_and_parse(self, url: str) -> tuple[CrawlResult, ParsedDocument | None]:
        # 0. Doména s nedávným 403 se přeskočí úplně (403 se respektuje, ne obchází) – TODO bod 20.
        if self.rate_limiter.is_forbidden(url):
            logger.info("[CRAWLER] Doména přeskočena po 403 (cooldown): %s", url)
            return CrawlResult(
                url=url,
                response_time_ms=0,
                success=False,
                error="HTTP 403 (doména dočasně přeskočena po předchozím 403)",
            ), None

        # 1. Rate limiting
        self.rate_limiter.wait_for_domain(url)

        # 2. HTTP Fetch
        result = await self.http_client.fetch(url)

        # 2b. 403: doména se na cooldown vyřadí, aby ji crawl znovu neobtěžoval.
        if result.status_code == 403:
            self.rate_limiter.mark_forbidden(url)
            logger.warning("[CRAWLER] HTTP 403 od %s – doména přeskočena na %s s",
                           url, self.rate_limiter.forbidden_cooldown_seconds)

        # 3. Fallback na Playwright, pokud HTTP vrátilo prázdný/JS obsah
        if result.success and result.html:
            doc = self.parser.parse(result.html, result.final_url or url)
            if doc.word_count < 30 and not looks_js_rendered(result.html):
                logger.info(f"[CRAWLER] Nízký počet slov ({doc.word_count}), stránka nevypadá jako JS aplikace – Playwright přeskočen: {url}")
            elif doc.word_count < 30:  # Podezření na JS vyrenderovanou stránku
                logger.info(f"[CRAWLER] Nízký počet slov ({doc.word_count}), zkouším Playwright...")
                pw_result = await self.fetch_with_playwright(url)
                if pw_result.success and pw_result.html:
                    result = pw_result
                    doc = self.parser.parse(result.html, result.final_url or url)

            # Uložení RAW HTML a metadat
            self.save_raw(doc.content_hash, result.html, doc)
            return result, doc

        return result, None

    def save_raw(self, content_hash: str, html: str, doc: ParsedDocument):
        os.makedirs("data/raw", exist_ok=True)
        # Uložení RAW HTML
        with open(f"data/raw/{content_hash}.html", "w", encoding="utf-8") as f:
            f.write(html)
        # Uložení metadat
        meta = {
            "url": doc.url,
            "title": doc.title,
            "retrieved_at": doc.retrieved_at,
            "published_at": doc.published_at,
            "word_count": doc.word_count,
            "quality_score": doc.quality_score
        }
        with open(f"data/raw/{content_hash}.json", "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)