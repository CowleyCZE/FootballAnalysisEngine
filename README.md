# Football Analysis Engine

Automated, evidence-first football match research and AI analysis system built on an orchestrator-worker architecture with SQLite.

## Quick Start (checklist)

Ordered setup for a fresh machine — each step links to the detailed runbook:

1. **Database init** — `python3 scripts/init_database.py` (creates SQLite schema in `database/`).
2. **Import history** — `python3 scripts/import_czech_league_dataset.py` (or `scripts/import_history_csv.py`); then `python3 scripts/backtest.py` to fit `config/model_params.yaml`.
3. **SearXNG** — `python3 scripts/configure_searxng.py <runtime-config-dir>` then `docker compose restart core` in `services/searxng/` (see `scripts/network_setup.sh` and `docs/Linux_Mint_Network_Setup.md`).
4. **Ollama** — `ollama pull qwen2.5:3b` (or any tool-capable model).
5. **Preflight** — `python3 scripts/preflight.py` (checks DB, SearXNG, Ollama).
6. **Worker** — `python3 scripts/run_worker.py --worker-id worker-1` (research + statistics + AI in one daemon; recovery of stale jobs runs automatically).
7. **Start analysis** — `python3 menu.py` (option 4) or `POST /api/analysis/start`.
8. **Results** — `python3 menu.py` (option 6) or `GET /api/analysis/{run_id}/result`.

Detailed walkthroughs: `docs/COMPLETE_SETUP_RUNBOOK.md`, `docs/NOTEBOOK_SETUP.md`.

## Architecture & Canonical Execution Flow

The system strictly follows an **evidence-first** paradigm with **mandatory data cutoff enforcement** (`data_cutoff_at`) and **zero-hallucination fallback**:

```
API Request (POST /api/analysis/start)
   │
   ▼
MasterOrchestrator (Single canonical orchestrator; zápas zadaný uživatelem je
   │                  důvěryhodný => auto-RESOLVED, MatchResolver v toku není)
   │
   ├─► ResearchPlanner (Generates domain-specific ResearchTasks)
   ├─► JobStore (SQLite job queue & state machine)
   │
   ├─► ResearchWorker (SearXNG -> Source Selection -> Crawl -> Parse)
   │      └─► EvidenceExtractor (Extracts domain evidence & metadata)
   │      └─► ClaimBuilder & ClaimValidator (Cutoff & source validation)
   │      └─► ConflictDetector (Resolves temporal/authority conflicts)
   │
   ├─► StatisticsWorker (Normalizes & validates match statistics)
   │
   ├─► AIWorker (DB-backed ContextBuilder -> Ollama AI Synthesis)
   │      └─► Returns insufficient_data if claims are absent
   │
   └─► AdversarialAuditor (Validates citations, cutoff & consistency)
          ├─► Passes: State -> FINALIZING -> COMPLETED
          └─► Fails: RepairQueue -> ResearchRequest -> Self-Correction Loop
```

## Key Architectural Principles

1. **Evidence-First & Zero-Hallucination**: AI operates purely as a synthesizer over database-verified claims. If no verified evidence is available, AI returns an explicit `insufficient_data` response instead of fabricating facts.
2. **Canonical Orchestration**: `MasterOrchestrator` is the single execution authority. `MatchOrchestrator` is a lightweight facade delegating directly to `MasterOrchestrator` (no `MatchResolver` in the production flow; a user-entered match is trusted and marked `RESOLVED`).
3. **Cutoff Enforcement**: All search queries, crawler documents, evidence items, claims, AI prompts, and audit checks strictly enforce `data_cutoff_at`. Information published after the cutoff is rejected.
4. **Resilient Recovery & Self-Correction**: Orphaned jobs with stale heartbeats are automatically recovered to `RETRY` status. Audit violations trigger repair research tasks up to `MAX_RETRIES`.

## API Endpoints

- `GET /health` or `GET /api/health`: Health status.
- `POST /api/analysis/start`: Start a new match analysis run (`match_id` or `home_team`, `away_team`, `competition`, `scheduled_at`).
- `GET /api/analysis/{run_id}`: Track execution state, current cycle, and job breakdown.
- `GET /api/analysis/{run_id}/result`: Retrieve final audited analysis result, key factors, claims, and audit report.
- `POST /api/workers/register`: Register worker instance capabilities.
- `POST /api/jobs/claim`: Atomically claim queued job.
- `POST /api/jobs/{job_id}/result`: Submit job completion or failure result.

## Running Workers

To start a worker processing all background job capabilities (RESEARCH, SEARCH, CRAWL, STATISTICS, AI_ANALYSIS, AUDIT), run from the repository root:

```bash
python3 scripts/run_worker.py --worker-id worker-1
```

### Query Lab (ladění research dotazů, přidáno 10. 12. 2026)

Offline render a živý test šablon z `config/research_queries.yaml` proti lokálnímu SearXNG,
bez čekání na nové kolo a bez zápisu do databáze:

```bash
python scripts/query_lab.py --teams "Sigma Olomouc,FK Teplice" --competition "Chance Liga"
python scripts/query_lab.py --teams "Sigma Olomouc,FK Teplice" --competition "Chance Liga" \
    --domains ABSENCES_HOME,TEAM_PROFILE_HOME --execute --json /tmp/query_lab.json
```

## AI Context Limits & Security Configuration

**AI context limits** (ContextBuilder trims the prompt for 8GB notebooks; every trim is logged at INFO by the AI worker):

| Env variable | Default | Meaning |
|---|---|---|
| `FAE_AI_MAX_CLAIMS` | 16 | Max claims in the AI prompt (balanced per predicate). |
| `FAE_AI_MAX_EVIDENCE_PER_CLAIM` | 2 | Max evidence records per claim. |
| `FAE_AI_MAX_EXCERPT_CHARS` | 320 | Max excerpt length per evidence record. |
| `FAE_AI_MAX_TEAM_PROFILE_CHARS` | 3000 | Max JSON length of team profile snapshots. |
| `FAE_AI_MAX_MATCH_CONTEXT_CHARS` | 2000 | Max JSON length of match context snapshot. |
| `FAE_AI_MAX_EVIDENCE_AGE_DAYS` | 730 | Older evidence is dropped (stale). |

**API security**:

- Auth token via `WORKER_API_TOKEN`; the placeholder token is always rejected.
- **Rate limit** on `POST /api/analysis/start`: default 10 starts per 60 s per key (in-memory); override with `FAE_API_RATE_LIMIT` / `FAE_API_RATE_WINDOW_S`. Exceeded requests get HTTP 429 `{"code": "RATE_LIMITED"}`.
- **Error format**: all endpoints return structured errors — HTTP 400 `{"error", "code": "INVALID_INPUT"}` for bad input, HTTP 503 `{"code": "DB_ERROR"}` for transient DB problems.
- **CORS**: disabled by default (same-origin only, safe for LAN). To expose a web UI, set `FAE_API_CORS_ORIGINS=http://localhost:3000,https://fae.local` (comma-separated allowlist; only GET/POST and `X-Worker-Token`/`Content-Type` headers are allowed).
- **LAN vs. public**: for LAN-only use bind the server to the LAN interface with a strong `WORKER_API_TOKEN`; for public access put the API behind a reverse proxy with TLS and keep `FAE_API_CORS_ORIGINS` restrictive.

## Remote LLM Providers (NVIDIA NIM / Groq) – optional

**Added 13. 12. 2026.** The AI worker chains local Ollama with optional OpenAI-compatible remote providers (`app/ai/remote_client.py`). Default: local only.

| Env variable | Default | Meaning |
|---|---|---|
| `FAE_LLM_ORDER` | *(unset)* | Comma-separated provider chain, e.g. `ollama,nvidia` (local primary, remote fallback) or `nvidia,ollama` (strong cloud model primary, no local RAM load). |
| `FAE_LLM_PROVIDER` | `ollama` | Legacy switch: `groq` or `nvidia` appends the remote provider as fallback behind local Ollama. |
| `NVIDIA_API_KEY` / `GROQ_API_KEY` | *(unset)* | API key for the provider (NVIDIA keys start with `nvapi-`, created at build.nvidia.com). Never logged; keys are redacted from errors. |
| `FAE_REMOTE_LLM_URL` / `FAE_REMOTE_LLM_MODEL` | per provider | Override base URL / model. NVIDIA defaults: `https://integrate.api.nvidia.com/v1`, `deepseek-ai/deepseek-v3.1` (choice A, 13. 12. 2026). Groq defaults (21. 12. 2026): `https://api.groq.com/openai/v1`, `openai/gpt-oss-120b` (the previous `llama-3.3-70b-versatile` was shut down by Groq). |
| `FAE_REMOTE_LLM_TIMEOUT` / `FAE_REMOTE_LLM_RETRIES` | `60` / `2` | Remote call timeout (s) and retry count. HTTP 429 honours the `retry-after` header; a daily-limit 429 is not retried. |
| `FAE_REMOTE_LLM_MAX_TOKENS` | `1024` (Groq) | Cap on `max_completion_tokens` for the remote call. |
| `FAE_GROQ_DAILY_LIMIT` | `100` | Local daily counter cap for Groq calls (SQLite `llm_usage_daily`, warns from 80 %); matches the Groq free plan checked 21. 12. 2026: 10 req/min, 100 req/day, 8K tokens/min, 200K tokens/day per organization. |
| `FAE_AUDIT_LLM` | `0` | When `1`, the adversarial auditor adds an optional LLM cross-check (default NVIDIA model) of the AI conclusion against claim/evidence texts. Fail-open: findings are WARNING issues only and never change `audit_score`, status, or research jobs. |


Reasoning-model output (<think>...thought</think> blocks, `reasoning_content`) is stripped before JSON parsing. For Groq gpt-oss models the worker sends strict Structured Outputs (`response_format: json_schema`, `strict: true`) from the `AIOutput` schema, checks prompt size against the 8K tokens/min budget before sending, and serializes Groq calls (one match at a time); other providers keep `json_object` mode. See `docs/VZDALENY_LLM.md`.
**Privacy & rate limits**: with a remote provider enabled, match context (public, cited research data) leaves the machine — same rationale as the original Groq fallback (TODO 11.17). NVIDIA free tier allows ~40 requests/min; run keys are never written to results or logs.

## Running Tests

Execute unit, integration, recovery, and E2E tests:

```bash
python -m pytest
```

Aktuální stav (13. 12. 2026): **1098 passed, 1 skipped, 0 failed** – dřívější známé selhání `test_ewma_weights_recent_matches_higher` bylo opraveno normalizací EWMA váh (commit `388bd6b`); crawler testy vyžadují balíček `tqdm` (~40 s).

## Exact-score prediction

The statistical phase now produces an explainable exact-score distribution with
model version `poisson-dc-context-v8` (suffixed `+tuned` when parameters from
`config/model_params.yaml` are applied; v8 removed the EWMA form multiplier —
see the ablation note below). It combines:

- recent form and goals/xG with exponential recency weighting,
- a venue split that shrinks toward all matches when the split sample is small,
- opponent-strength normalization with bounded, sample-shrunk team ratings,
- low-weight, recency-aware head-to-head history,
- bounded context adjustments for fatigue, absences/multipliers, rivalry,
  and style matchup,
- normalized probabilities for the complete 0–7 goal grid and the most likely score.

Form-signal ablation (13.–15. 12. 2026, `docs/form_signal_ablation.md`): on 654 Chance Liga
matches the EWMA form multiplier showed no measurable benefit (paired ΔBrier −0.00009,
95% CI [−0.0033, +0.0031]) and duplicated the recency weighting already applied by
`FORM_DECAY` in `_team_rates` — it was therefore removed from production on
15. 12. 2026 (user decision A, model bumped v7 → v8). EWMA form stays reported
in `factors.ewma_form` for transparency. `FORM_DECAY` and `xg_elo` remain active.

Experimental Dixon-Coles MLE ratings (16. 12. 2026, `docs/form_signal_ablation.md` §9):
`compute_dc_mle_ratings` in `app/statistics/team_rating.py` fits time-weighted
attack/defence ratings by maximum likelihood (exponential decay, `xi = 0.0030/day`).
It is off by default — production still uses the heuristic ratings — and can be
enabled per run via the `dc_mle` rating engine or evaluated with
`python -m app.statistics.backtest --ablation` (variants `dc_mle`, `core_dc_mle`).
Local evidence is inconclusive (test n=15); do not enable in production without
held-out results.

Every prediction contains `factors`, `sample_size`, the expected goals and the
three 1X2 probabilities so the result can be reviewed rather than treated as a
black box. Missing optional context is ignored; it is never invented.

**Rule for missing history (one rule):** if either team has no historical
matches (zero sample, or history for one team only => `prior_only`), the
statistics result has status `INSUFFICIENT_DATA` and the pipeline ends
`UNRESOLVED`; the neutral league prior is only shown as a low-confidence
prediction, never treated as a usable result. The legacy status
`COMPLETED_WITH_PRIOR` is not produced and not accepted.

The autonomous research plan also collects recent form and last matches,
home/away performance, goals, xG and xGA, fixture congestion and travel,
motivation, expected lineups, referee profile, rivalry and tactical
style matchup. Recent observations use recency weighting, venue splits shrink
when the sample is small, and H2H is capped at a maximum 15% influence. Valid
research snapshots are converted into bounded fatigue, motivation, rivalry,
and style corrections; explicit numeric context supplied by a caller
overrides these derived corrections.

### CLI – direct JSON mode

```bash
python run_analysis.py --rows-file recent_matches.json \
  --home-team-id 10 --away-team-id 20 --context-file context.json
```

`context.json` may contain `home_context`, `away_context`, `match_context` and
`h2h_rows`. In worker/SQLite mode use `--db`, `--match-id`, `--run-id`, the two
team IDs and a mandatory `--cutoff`. The cutoff is applied to both team history
and H2H data to prevent leakage.

## Autonomous free/local operation

The project contains the complete autonomous queue flow: `ResearchWorker`
performs search → source selection → crawl → evidence → claims, while the
SQLite worker handles statistics, Ollama synthesis, audit, retries and
recovery. No paid API is required. Live team information still needs an
internet connection and a local SearXNG instance; without it the system reports
missing evidence instead of inventing facts.

For live sports pages without publication metadata, the cutoff layer retains
the result as `UNVERIFIED_DATE`, applies a confidence penalty to derived claims,
and records an audit warning. Sources explicitly published after the cutoff are
still rejected. This avoids turning ordinary official club pages into a false
`UNRESOLVED` result.

For the supplied 8GB Linux Mint notebook, run `./scripts/run_local.sh` for the
local API and worker, and `python scripts/preflight.py` to inspect optional
SearXNG/Ollama availability. Ollama defaults to `qwen2.5:3b` and can be changed
with `OLLAMA_MODEL`; the heavier 7B model is not the default. See
`docs/NOTEBOOK_SETUP.md` for the Note 9 Termux worker and LAN setup.
The default Ollama timeout is 60 seconds with one attempt; if Ollama is
offline, the AI layer is reported as `insufficient_data` while the statistical
exact-score prediction and audit still complete. The AI prompt is bounded by
`FAE_AI_MAX_CLAIMS`, `FAE_AI_MAX_EVIDENCE_PER_CLAIM` and
`FAE_AI_MAX_EXCERPT_CHARS` for 8GB notebooks.

For a clean installation, follow `docs/COMPLETE_SETUP_RUNBOOK.md` from top to
bottom. It also documents the required historical-results bootstrap using
`scripts/import_history_csv.py`; a clean database cannot calculate form or an
exact score until historical results have been imported.

With `FAE_AUTO_HISTORY=1` the statistics worker automatically discovers and
caches structured public seasons from the openfootball catalogue when a team
has fewer than five historical matches. Tipsport remains a research/current-
results source; its public dynamic results page is not treated as a stable
multi-season historical API. Unsupported competitions can provide direct JSON
sources through `FAE_HISTORY_SOURCE_URLS` or use the CSV importer.

### Score model accuracy: backtest and tuned parameters

The exact-score model is deterministic. Its parameters are tuned on real history
with a time-separated three-way split (56% development for parameter selection,
14% validation that decides the write, 30% untouched test never used for
selection). `config/model_params.yaml` is written only when the validation part
confirms a Brier improvement:

```
python -m app.statistics.backtest --write-config      # backtest + tuning, report in docs/backtest_report.json
python -m app.statistics.backtest --fit-calibration   # fit the 1X2 Platt calibrator from live out-of-sample predictions
python -m app.statistics.backtest --validate-xg-weight  # compare goals-only vs blended vs xG-only weight on the validation period (test stays untouched)
python -m app.statistics.xg_import soubor.csv --source NAZEV --dry-run   # xG import
python -m app.statistics.xg_audit --db database/football.db            # audit pokrytí, definic a zdrojů xG (read-only, volitelně --cutoff)
```

`config/model_params.yaml` is versioned in git (reproducibility): commit it
together with `docs/backtest_report.json`. The report contains a walk-forward
evaluation with period boundaries, an expanding league baseline, calibration
curves, bootstrap uncertainty intervals and per-season results. Predictions
made with tuned parameters carry `model_version` suffixed with `+tuned`; when
`config/calibration_params.json` exists, 1X2 probabilities are Platt-calibrated
and the prediction factors state `probability_calibration: platt`. Set
`FAE_TUNED_PARAMS=0` to use the built-in defaults. Re-run the backtest after
every ~50 new finished matches.

Every prediction also reports its data basis: match sample (per team, period
covered, level none/small/limited/adequate), xG coverage, missing metrics
(`xg_history`, `opponent_ratings`, `head_to_head`, `venue_split`,
`league_stats`), a `prior_only` flag and a confidence level. The `uncertainty`
block adds the tip score probability, the 1X2 margin and an 80% goal interval
per team; a low sample explicitly states the tip is not a confident point
estimate. The same factors are stored in `factors_json` and returned by the
API prediction endpoint (together with `data_cutoff_at`).

## Dokumentace a model

- Sjednocená dokumentace je v `docs/` (dřívější `DOC/*.docx` byly 26. 12. 2026
  převedeny do Markdownu v `docs/`, audit FOO-02).
- Rozdíl produkčního modelu v8 a experimentálních Dixon-Coles MLE ratingů
  včetně výsledků ablace: `docs/model-v8-vs-dixon-coles.md`
  (detailně `docs/form_signal_ablation.md`).
