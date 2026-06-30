# PDF to Audio — Improvements Backlog

_Last updated: 2026-06-30_

---

## Bugs

| # | Item | Status |
|---|------|--------|
| B1 | **Hardcoded `.mp3` in download fallback** — `/download` re-fetch uses `f"{job_id}.mp3"` regardless of `TTS_OUTPUT_FORMAT`; breaks WAV format. Fix: derive ext from format name same as `_poll_tts_job`. | `TODO` |
| B2 | **LLM empty-string passthrough** — if `_llm_clean_sync` returns `""` (e.g. model returns `None`), empty text is submitted to TTS and fails confusingly. Add guard: `if not text.strip(): raise ValueError(...)` after LLM call. | `TODO` |
| B3 | **Stale `jobs` state comment** — top-of-file comment documents `"extracting \| synthesizing \| done \| failed"` but omits `"cleaning"`. | `TODO` |

---

## Robustness

| # | Item | Status |
|---|------|--------|
| R1 | **LLM context window — no chunking** — GPT-4o's 128k token limit (~96k words) can be exceeded by 200+ page PDFs, causing an API error. Need to split text on paragraph boundaries into ~60k-token chunks, clean each chunk, then rejoin. Most important robustness gap. | `TODO` |
| R2 | **`audio_cache` grows indefinitely** — every completed job's audio bytes stay in memory forever. Cap at N most-recent entries (simple LRU dict or `collections.OrderedDict`). | `TODO` |
| R3 | **Azure Speech text size limit** — Batch Synthesis API has a ~2 MB plain-text limit per input. Very long PDFs hit this with a cryptic failure. Add upfront check with a clear error message before submitting. | `TODO` |
| R4 | **`jobs.json` and temp files accumulate forever** — `*_text.txt`, `*_text_clean.txt`, and job records for old done/failed jobs are never pruned. Add automatic or manual cleanup. | `TODO` |

---

## Code Quality

| # | Item | Status |
|---|------|--------|
| Q1 | **OpenAI `api_version` is dated** — using `"2024-02-01"`; current GA is `"2024-10-21"`. Update in `_llm_clean_sync`. | `TODO` |
| Q2 | **`/debug` only shows raw text** — reads `{job_id}_text.txt` but not `{job_id}_text_clean.txt`. Add cleaned-text section + char-count comparison so LLM cleaning can be verified. | `TODO` |
| Q3 | **`LLM_CLEANING_ENABLED` is a module-level constant** — cannot toggle per-request or without restarting the server. Consider accepting an `X-Skip-LLM-Cleaning: true` header on `/upload` for debug convenience. | `TODO` |

---

## Feature Ideas

| # | Item | Status |
|---|------|--------|
| F1 | **Chunked LLM cleaning for large PDFs** — split on paragraph boundaries into ~60k-token segments, clean each, rejoin. Enables full-length books. (Overlaps with R1.) | `TODO` |
| F2 | **`GET /jobs` endpoint** — returns list of all job IDs with status/filename/timestamp. Useful when browser tab is lost or for a history view. | `TODO` |
| F3 | **Automatic job + file cleanup** — background task or `/cleanup` endpoint that deletes jobs older than N days, their temp `.txt` files, and the Azure Speech job (Speech API has a DELETE endpoint). | `TODO` |
| F4 | **Per-upload voice selection** — accept `voice_id` as a form field on `/upload` instead of a global env var. Lets you compare voices without restarting the server. | `TODO` |
| F5 | **`GET /download/{job_id}/text`** — serve the cleaned text file directly from the browser, so you can inspect exactly what was sent to TTS. | `TODO` |

---

## Status Values
`TODO` · `IN PROGRESS` · `DONE` · `WONT FIX`
