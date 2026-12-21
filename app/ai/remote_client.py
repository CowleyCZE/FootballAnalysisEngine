"""Volitelný vzdálený LLM poskytovatel (TODO 11.17) – pouze jako záloha za lokální Ollamou.

Používá OpenAI-kompatibilní endpoint `/chat/completions` (výchozí Groq). Na rozdíl od
Ollamy odchází kontext zápasu (veřejná, citovaná data) mimo stroj, proto se klient
vytváří jen při výslovném zapnutí `FAE_LLM_PROVIDER=groq` (resp. `FAE_LLM_ORDER`)
a nastaveném `GROQ_API_KEY`. API klíč se nikdy neloguje ani neukládá do výsledků/chyb.

Groq (ověřeno 21. 12. 2026): výchozí model `openai/gpt-oss-120b` (původní
`llama-3.3-70b-versatile` Groq vypnul), free plán 10 požadavků/min, 100/den,
8 000 tokenů/min a 200 000 tokenů/den na organizaci. Klient proto pro Groq
používá strict Structured Outputs (jen modely gpt-oss), strop
`max_completion_tokens`, kontrolu velikosti promptu vůči 8K TPM, serializaci
volání (jeden zápas naráz), respektování `retry-after` při HTTP 429 a lehký
denní čítač volání v SQLite. Při vyčerpání denního limitu se neopakuje –
řízení se vrací dalšímu providerovi v řetězu / `insufficient_data`.
"""
from __future__ import annotations

import logging
import math
import re
import sqlite3
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import httpx

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_MODEL = "openai/gpt-oss-120b"
_RETRY_STATUS = {408, 429, 500, 502, 503, 504}

# Groq free plán pro gpt-oss-120b (oficiální Rate Limits, kontrola 21. 12. 2026).
GROQ_FREE_RPM = 10
GROQ_FREE_RPD = 100
GROQ_FREE_TPM = 8_000
GROQ_FREE_TPD = 200_000
# Strict Structured Outputs (constrained decoding) Groq podporuje jen pro gpt-oss.
GROQ_STRICT_MODELS = {"openai/gpt-oss-120b", "openai/gpt-oss-20b"}
DEFAULT_MAX_COMPLETION_TOKENS = 1024
# Retry-after delší než tohle považujeme za vyčerpaný denní limit – pipeline
# nesmí blokovat čekáním v řádu hodin, další provider má přednost.
_DAILY_LIMIT_RETRY_AFTER_S = 120.0
_MAX_RETRY_WAIT_S = 60.0

# Výchozí konfigurace vzdálených providerů (TODO bod AI/NVIDIA): všichni
# speak OpenAI Chat Completions; liší se jen base_url, modelem a env klíčem.
# NVIDIA NIM (build.nvidia.com): free tier ~40 RPM; kontext zápasu je veřejná
# citovaná data (stejné odůvodnění jako u Groq zálohy, TODO 11.17).
PROVIDER_DEFAULTS: Dict[str, Dict[str, str]] = {
    "groq": {"base_url": DEFAULT_BASE_URL, "model": DEFAULT_MODEL},
    "nvidia": {"base_url": "https://integrate.api.nvidia.com/v1", "model": "deepseek-ai/deepseek-v3.1"},
}
PROVIDER_KEY_ENV: Dict[str, str] = {
    "groq": "GROQ_API_KEY",
    "nvidia": "NVIDIA_API_KEY",
}

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)
_DURATION_RE = re.compile(r"(\d+(?:\.\d+)?)(ms|h|m|s)")

# Serializace Groq volání: jeden zápas naráz, aby paralelní workery
# nevyčerpaly minutový rozpočet (10 RPM / 8K TPM) najednou.
_GROQ_LOCK = threading.Lock()


def extract_json_payload(text: str) -> str:
    """Očistí odpověď reasoning modelů před JSON parse (bod AI/Reasoning):

    - odstraní bloky think.../think (DeepSeek R/V, Nemotron thinking),
    - zahodí neterminované think bloky (vše až po posledním uzavřením),
    - pokud odpověď nezačíná “{“, vrátí podřetězec od první “{“ do poslední “}“
      (modely občas obalí JSON krátkým prose).
    Text bez složených závorek projde beze změny.
    """
    OPEN = "<think>"
    CLOSE = "</think>"
    cleaned = _THINK_RE.sub("", text or "")
    if OPEN in cleaned:
        closing = cleaned.rfind(CLOSE)
        cleaned = cleaned[closing + len(CLOSE):] if closing != -1 else ""
    cleaned = cleaned.strip()
    if cleaned.startswith("{"):
        return cleaned
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        return cleaned[start:end + 1]
    return cleaned


def _strict_schema(schema: Dict[str, Any]) -> Dict[str, Any]:
    """Převede Pydantic JSON schéma na tvar pro Groq strict Structured Outputs:
    všechny vlastnosti jsou `required`, objekty mají `additionalProperties: false`,
    `$ref`/`$defs` se inlinují a `title`/`default` se zahazují."""
    defs = schema.get("$defs") or schema.get("definitions") or {}

    def convert(node: Any) -> Any:
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str):
                target = defs.get(ref.rsplit("/", 1)[-1])
                if isinstance(target, dict):
                    merged = dict(target)
                    merged.update({k: v for k, v in node.items() if k != "$ref"})
                    return convert(merged)
            out: Dict[str, Any] = {}
            for key, value in node.items():
                if key in ("title", "default", "$defs", "definitions"):
                    continue
                out[key] = convert(value)
            if out.get("type") == "object" or "properties" in out:
                props = out.get("properties") or {}
                out["properties"] = props
                out["required"] = list(props.keys())
                out["additionalProperties"] = False
            return out
        if isinstance(node, list):
            return [convert(item) for item in node]
        return node

    converted = convert(schema)
    return converted if isinstance(converted, dict) else {}


def _parse_duration_s(value: Optional[str]) -> Optional[float]:
    """Parsuje `retry-after` (sekundy) i Groq `x-ratelimit-reset-*` (např. `2m59.56s`)."""
    if not value:
        return None
    text = str(value).strip()
    try:
        return float(text)
    except ValueError:
        pass
    total = 0.0
    matched = False
    for amount, unit in _DURATION_RE.findall(text):
        matched = True
        factor = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}[unit]
        total += float(amount) * factor
    return total if matched else None


def _retry_after_s(headers: Any) -> Optional[float]:
    for name in ("retry-after", "x-ratelimit-reset-requests", "x-ratelimit-reset-tokens"):
        parsed = _parse_duration_s(headers.get(name))
        if parsed is not None:
            return parsed
    return None


class RemoteLLMClient:
    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        model: str = DEFAULT_MODEL,
        temperature: float = 0.1,
        timeout: float = 60.0,
        max_retries: int = 2,
        transport: Optional[httpx.BaseTransport] = None,
        provider: Optional[str] = None,
        max_completion_tokens: Optional[int] = None,
        usage_db_path: Optional[str] = None,
        daily_limit: int = GROQ_FREE_RPD,
    ):
        if not str(api_key or "").strip():
            raise ValueError("Chybí API klíč vzdáleného LLM.")
        self._api_key = str(api_key).strip()
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.temperature = temperature
        self.timeout = timeout
        self.max_retries = max(1, int(max_retries))
        self.transport = transport  # pouze pro testy
        self.json_schema: Optional[Dict[str, Any]] = None  # kompatibilita s OllamaClient
        self.provider = (provider or ("groq" if "api.groq.com" in self.base_url else "remote")).lower()
        if max_completion_tokens is not None:
            self.max_completion_tokens: Optional[int] = max(1, int(max_completion_tokens))
        elif self.provider == "groq":
            self.max_completion_tokens = DEFAULT_MAX_COMPLETION_TOKENS
        else:
            self.max_completion_tokens = None
        self.usage_db_path = usage_db_path
        self.daily_limit = max(1, int(daily_limit))

    @property
    def _is_groq(self) -> bool:
        return self.provider == "groq"

    def _sanitize(self, text: str) -> str:
        return str(text).replace(self._api_key, "[REDACTED_KEY]")[:300]

    def _check_and_record_daily_usage(self) -> None:
        """Denní čítač Groq volání (SQLite tabulka `llm_usage_daily` v aplikační DB).

        Počítá každý HTTP pokus. Při dosažení denního limitu volání vůbec
        neodešle (RuntimeError -> další provider), od 80 % limitu varuje v logu.
        Chyba čítače je fail-open: nesmí shodit pipeline."""
        if not self._is_groq or not self.usage_db_path:
            return
        day = datetime.now(timezone.utc).date().isoformat()
        try:
            with sqlite3.connect(self.usage_db_path, timeout=5) as conn:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS llm_usage_daily ("
                    "provider TEXT NOT NULL, day TEXT NOT NULL, calls INTEGER NOT NULL DEFAULT 0, "
                    "PRIMARY KEY (provider, day))"
                )
                row = conn.execute(
                    "SELECT calls FROM llm_usage_daily WHERE provider = ? AND day = ?",
                    (self.provider, day),
                ).fetchone()
                calls = int(row[0]) if row else 0
                if calls >= self.daily_limit:
                    raise RuntimeError(
                        f"Groq denní limit {self.daily_limit} požadavků/den je podle lokálního "
                        "čítače vyčerpán – volání přeskočeno, pokračuje další provider."
                    )
                conn.execute(
                    "INSERT INTO llm_usage_daily (provider, day, calls) VALUES (?, ?, 1) "
                    "ON CONFLICT(provider, day) DO UPDATE SET calls = calls + 1",
                    (self.provider, day),
                )
                calls += 1
        except RuntimeError:
            raise
        except Exception as exc:  # čítač nesmí blokovat analýzu
            logger.warning("Groq denní čítač selhal (fail-open): %s", self._sanitize(exc))
            return
        if calls >= math.ceil(self.daily_limit * 0.8):
            logger.warning(
                "Groq free limit: dnes už %d/%d požadavků – blíží se denní strop.",
                calls, self.daily_limit,
            )

    def generate(self, prompt: str, system_prompt: Optional[str] = None, require_json: bool = True) -> str:
        if self._is_groq:
            with _GROQ_LOCK:  # jeden zápas naráz (8K TPM rozpočet)
                return self._generate(prompt, system_prompt, require_json)
        return self._generate(prompt, system_prompt, require_json)

    def _generate(self, prompt: str, system_prompt: Optional[str], require_json: bool) -> str:
        if self._is_groq:
            # Odhad ~4 znaky/token (JSON kontext + čeština): jeden požadavek
            # nesmí sám vyčerpat minutový rozpočet 8K TPM.
            estimated = (len(prompt or "") + len(system_prompt or "")) // 4 + 1
            budget = estimated + (self.max_completion_tokens or 0)
            if budget > GROQ_FREE_TPM:
                raise RuntimeError(
                    f"Prompt pro Groq je příliš velký (~{estimated} tokenů + strop výstupu "
                    f"{self.max_completion_tokens or 0} > {GROQ_FREE_TPM} tokenů/min) – "
                    "volání přeskočeno, pokračuje další provider."
                )
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        body: Dict[str, Any] = {"model": self.model, "messages": messages, "temperature": self.temperature}
        if self.max_completion_tokens is not None:
            body["max_completion_tokens"] = self.max_completion_tokens
        if self._is_groq and self.model in GROQ_STRICT_MODELS:
            # Krátká syntéza kontextu nepotřebuje hluboké reasoning a šetří TPM rozpočet.
            body["reasoning_effort"] = "low"
        if require_json:
            if self._is_groq and self.model in GROQ_STRICT_MODELS and self.json_schema:
                body["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {
                        "name": "ai_output",
                        "strict": True,
                        "schema": _strict_schema(self.json_schema),
                    },
                }
            else:
                body["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}

        last_error = "neznámá chyba"
        for attempt in range(1, self.max_retries + 1):
            retry = True
            retry_after: Optional[float] = None
            try:
                self._check_and_record_daily_usage()
                with httpx.Client(timeout=self.timeout, transport=self.transport) as client:
                    resp = client.post(f"{self.base_url}/chat/completions", json=body, headers=headers)
                remaining = resp.headers.get("x-ratelimit-remaining-requests")
                if remaining is not None:
                    logger.info(
                        "Vzdálený LLM (%s): zbývá požadavků %s, tokenů %s.",
                        self.provider, remaining,
                        resp.headers.get("x-ratelimit-remaining-tokens", "?"),
                    )
                if resp.status_code >= 400:
                    # Tělo odpovědi ani URL se nevypisují – jen stavový kód.
                    last_error = f"HTTP {resp.status_code}"
                    retry = resp.status_code in _RETRY_STATUS
                    if resp.status_code == 429:
                        retry_after = _retry_after_s(resp.headers)
                        # Tělo čteme jen interně pro rozlišení denního limitu; neloguje se.
                        text = (resp.text or "").lower()
                        daily = any(marker in text for marker in (
                            "per day", "daily", "rpd", "tpd",
                            "requests per day", "tokens per day",
                        )) or (retry_after is not None and retry_after > _DAILY_LIMIT_RETRY_AFTER_S)
                        if daily:
                            retry = False
                            last_error = "HTTP 429 (vyčerpán denní limit free plánu)"
                else:
                    data = resp.json()
                    message = ((data.get("choices") or [{}])[0]).get("message") or {}
                    content = message.get("content")
                    # Reasoning modely (DeepSeek, Nemotron thinking) vrací úvahy zvlášť
                    # v reasoning_content — JSON je vždy jen v content; ignorujeme je.
                    if not isinstance(content, str) or not content.strip():
                        content = message.get("reasoning_content")
                    if isinstance(content, str) and content.strip():
                        cleaned = extract_json_payload(content)
                        if cleaned.strip():
                            return cleaned
                    last_error = "odpověď neobsahuje text"
            except RuntimeError:
                raise  # denní čítač: řízení patří dalšímu providerovi, ne retry smyčce
            except (httpx.HTTPError, ValueError) as exc:
                last_error = f"{type(exc).__name__}: {self._sanitize(exc)}"
            logger.warning("Vzdálený LLM, pokus %d/%d selhal: %s", attempt, self.max_retries, last_error)
            if not retry:
                break
            if attempt < self.max_retries:
                wait = retry_after if retry_after is not None else min(2 ** (attempt - 1), 4)
                time.sleep(min(max(wait, 0.0), _MAX_RETRY_WAIT_S))
        raise RuntimeError(f"Vzdálený LLM selhal: {last_error}")
