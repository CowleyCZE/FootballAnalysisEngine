# Volitelná vzdálená AI záloha (TODO 11.17)

Výchozí je lokální Ollama. Vzdálený poskytovatel (Groq, OpenAI-kompatibilní API)
se zkusí **jen když lokální model selže** (timeout, nedostupnost, nevalidní výstup),
resp. podle pořadí v `FAE_LLM_ORDER`. Kontext zápasu (veřejná, citovaná data
s cutoffem) pak odchází mimo stroj.

Zapnutí v `.env` (klíč nikdy nedávejte do gitu ani do logu; klíč vytvoříte
v konzoli GroqCloud a vložíte jen lokálně):

```env
FAE_LLM_ORDER=ollama,groq
GROQ_API_KEY=...
# volitelné
FAE_REMOTE_LLM_MODEL=openai/gpt-oss-120b
FAE_REMOTE_LLM_URL=https://api.groq.com/openai/v1
FAE_REMOTE_LLM_TIMEOUT=60
FAE_REMOTE_LLM_RETRIES=2
FAE_REMOTE_LLM_MAX_TOKENS=1024
FAE_GROQ_DAILY_LIMIT=100
```

Vypnutí: `FAE_LLM_PROVIDER=ollama` (výchozí) nebo prázdný/chybějící klíč.

## Groq model a limity (ověřeno 21. 12. 2026)

- Výchozí model je `openai/gpt-oss-120b`; původní `llama-3.3-70b-versatile`
  Groq vypnul. Přepsání přes `FAE_REMOTE_LLM_MODEL` zůstává.
- Free plán (oficiální stránka Rate Limits, kontrola 21. 12. 2026):
  **10 požadavků/min, 100 požadavků/den, 8 000 tokenů/min, 200 000 tokenů/den**
  na organizaci. Přesné limity své organizace ověřte v konzoli
  (Settings → Limits); veřejná tabulka je jen souhrn. Žádný placený plán ani
  platební metoda nejsou potřeba (rozpočet 0 €).
- Pro modely gpt-oss klient posílá strict Structured Outputs
  (`response_format: json_schema`, `strict: true`) podle schématu `AIOutput`;
  ostatní provideři/modely používají `json_object` jako dřív.
- Ochrana limitů: strop `max_completion_tokens` (výchozí 1024, env
  `FAE_REMOTE_LLM_MAX_TOKENS`), kontrola velikosti promptu vůči 8K TPM před
  odesláním, serializace volání (jeden zápas naráz), při HTTP 429 respektování
  hlavičky `retry-after` a při vyčerpání denního limitu žádné opakování –
  řízení přejde na dalšího providera / `insufficient_data`. Denní čítač volání
  je v aplikační SQLite (`llm_usage_daily`), od 80 % limitu varuje v logu a po
  dosažení `FAE_GROQ_DAILY_LIMIT` další volání ten den neodešle.

Řetěz: Ollama → vzdálený poskytovatel → `insufficient_data`. Validace výstupu
(platná `evidence_ids`, žádný závěr bez podloženého faktoru) i zákaz měnit tip
skóre platí stejně. Výsledek obsahuje `llm_provider` a `llm_model`; chyby
obsahují jen stavový kód, nikdy klíč.

Upozornění: název modelu a limity free tarifu se mění; klient zatím nebyl
ověřen proti živému API (jen testy s `httpx.MockTransport`). Po vložení klíče
proveďte jeden živý smoke test (jeden zápas, dočasně `FAE_LLM_ORDER=groq,ollama`),
ověřte `llm_provider=groq`, platný JSON a hlavičky `x-ratelimit-*` v logu,
pak vraťte pořadí na `ollama,groq`.
