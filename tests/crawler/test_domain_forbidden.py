# -*- coding: utf-8 -*-
"""TODO bod 20 - 403 zdroj se respektuje: domena se na cooldown preskoci.

Zadny dalsi pozadavek na domenu s 403 nevede; pocty pozadavku/403 se meri.
"""
import asyncio

from app.crawler.crawler import EngineCrawler
from app.crawler.models import CrawlResult
from app.crawler.rate_limiter import DomainRateLimiter


def test_mark_and_is_forbidden_with_cooldown():
    limiter = DomainRateLimiter(interval_seconds=0.0, forbidden_cooldown_seconds=60)
    assert limiter.is_forbidden("https://fcupdate.nl/clanek") is False
    limiter.mark_forbidden("https://fcupdate.nl/clanek")
    assert limiter.is_forbidden("https://fcupdate.nl/jiny-clanek") is True
    assert limiter.is_forbidden("https://example.com/clanek") is False


def test_forbidden_cooldown_expires():
    import time
    limiter = DomainRateLimiter(interval_seconds=0.0, forbidden_cooldown_seconds=0.05)
    limiter.mark_forbidden("https://fcupdate.nl/a")
    time.sleep(0.06)
    assert limiter.is_forbidden("https://fcupdate.nl/a") is False


def test_domain_metrics_count_requests_and_forbidden():
    limiter = DomainRateLimiter(interval_seconds=0.0)
    limiter.wait_for_domain("https://example.com/a")
    limiter.wait_for_domain("https://example.com/b")
    limiter.mark_forbidden("https://example.com/c")
    report = limiter.report()
    assert report["example.com"] == {"requests": 2, "forbidden": 1}


def test_crawler_skips_forbidden_domain_without_http_call(monkeypatch):
    crawler = EngineCrawler.__new__(EngineCrawler)
    crawler.rate_limiter = DomainRateLimiter(interval_seconds=0.0)
    crawler.rate_limiter.mark_forbidden("https://coolblue.be/stranka")

    calls = []

    async def fake_fetch(url):
        calls.append(url)
        return CrawlResult(url=url, status_code=200, success=True, html="<html>x</html>")

    crawler.http_client = type("C", (), {"fetch": staticmethod(fake_fetch)})()

    result, doc = asyncio.run(crawler.crawl_and_parse("https://coolblue.be/stranka"))
    assert calls == []
    assert result.success is False
    assert "403" in result.error
    assert doc is None


def test_crawler_marks_domain_forbidden_on_403(monkeypatch):
    crawler = EngineCrawler.__new__(EngineCrawler)
    crawler.rate_limiter = DomainRateLimiter(interval_seconds=0.0, forbidden_cooldown_seconds=300)

    calls = []

    async def fake_fetch(url):
        calls.append(url)
        return CrawlResult(url=url, status_code=403, success=False, error="HTTP 403")

    crawler.http_client = type("C", (), {"fetch": staticmethod(fake_fetch)})()

    result, doc = asyncio.run(crawler.crawl_and_parse("https://fcupdate.nl/a"))
    assert calls == ["https://fcupdate.nl/a"]
    assert result.success is False
    assert doc is None
    assert crawler.rate_limiter.is_forbidden("https://fcupdate.nl/b") is True
    assert crawler.rate_limiter.report()["fcupdate.nl"]["forbidden"] == 1


def test_crawler_does_not_mark_on_other_failures(monkeypatch):
    crawler = EngineCrawler.__new__(EngineCrawler)
    crawler.rate_limiter = DomainRateLimiter(interval_seconds=0.0)

    async def fake_fetch(url):
        return CrawlResult(url=url, status_code=500, success=False, error="HTTP 500")

    crawler.http_client = type("C", (), {"fetch": staticmethod(fake_fetch)})()
    asyncio.run(crawler.crawl_and_parse("https://example.com/a"))
    assert crawler.rate_limiter.is_forbidden("https://example.com/b") is False
