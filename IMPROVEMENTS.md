# PDF to Audio — Improvements Backlog

_Last updated: 2026-06-30_

---

## Bugs

| # | Item | Status |
|---|------|--------|
| B1 | **Hardcoded `.mp3` in download fallback** — `/download` re-fetch uses `f"{job_id}.mp3"` regardless of `TTS_OUTPUT_FORMAT`; breaks WAV format. Fix: derive ext from format name same as `_poll_tts_job`. | `DONE` |
| B2 | **LLM empty-string passthrough** — if `_llm_clean_sync` returns `""` (e.g. model returns `None`), empty text is submitted to TTS and fails confusingly. Add guard: `if not text.strip(): raise ValueError(...)` after LLM call. | `DONE` |
| B3 | **Stale `jobs` state comment** — top-of-file comment documents `"extracting \| synthesizing \| done \| failed"` but omits `"cleaning"`. | `DONE` |

---

## Robustness

| # | Item | Status | Decisions & Open Questions |
|---|------|--------|---------------------------|
| R1 | **LLM chunking** — split text into chunks before sending to LLM for cleaning. | `TODO` | **Model:** gpt-5.4 (128k output / 1M input) — chunking still preferred for focus and accuracy. **Token counting:** `len(text) // 4`, no extra deps, leave generous buffer. **Chunk size:** aim for even distribution — compute `n_chunks = ceil(total_chars / TARGET_SIZE)` then set actual chunk size to `ceil(total_chars / n_chunks)` so all chunks are equal-sized (no tiny tail). **TARGET_SIZE** should be a named constant (e.g. `LLM_CHUNK_TARGET_CHARS = 200_000`) so it's easy to tune. **Split boundary:** split on `"\n\n"` — ⚠️ open question: what if the doc has no `"\n\n"` (e.g. a scanned/reflowed PDF)? Need fallback: if no paragraph breaks found, fall back to splitting on `"\n"`, then on whitespace at nearest word boundary. **Cross-chunk context:** prepend each chunk with a brief system note: `"[Chunk {i} of {n}. Clean this chunk as instructed. Do not add any preamble or commentary.]"` **Rejoin separator:** define a module-level constant `LLM_CHUNK_JOIN = "\n\n"` so it can be changed in one place. |
| R2 | **`audio_cache` grows indefinitely** | `DONE` | **Decision: remove the cache entirely.** Local tool, latency on re-fetch from blob is acceptable. Simplifies the code. |
| R3 | **Azure Speech text size limit (100k chars/input item)** — split text into ≤90k-char items in the `inputs` array; `concatenateResult: true` stitches them. No change to polling or download. | `TODO` | No open questions. |
| R4 | **`jobs.json` and temp file accumulation** — two separate concerns: (a) local file pruning (safe, can be automatic), (b) blob + Azure Speech job deletion (destructive, keep manual). | `ON HOLD` | **Decision:** separation of safe vs. destructive cleanup makes sense. **On hold** because the UX for "preview what will be cleaned before confirming" adds UI/backend complexity. Revisit after F2 and F6 are done. |

---

## Code Quality

| # | Item | Status | Decisions & Open Questions |
|---|------|--------|---------------------------|
| Q1 | **OpenAI `api_version` is dated** — update `"2024-02-01"` → `"2024-10-21"` in `_llm_clean_sync`. | `DONE` | No open questions. |
| Q2 | **`/debug` endpoint improvements** — add cleaned-text stats alongside raw stats for a quick comparison. | `DONE` | **Decision: stats only** (char counts, paragraph counts for raw and clean, first ~200 chars preview of each). No full text inline. Keep it lightweight. |
| Q3 | **Per-request LLM cleaning toggle** | `DONE` | **Decision: yes to all.** Add `skip_llm_cleaning: bool = Form(False)` to `/upload`. Store in `jobs[job_id]`. Show in UI (checkbox pre-upload, status badge post-upload). |

---

## Feature Ideas

| # | Item | Status | Decisions & Open Questions |
|---|------|--------|---------------------------|
| F1 | **Chunked LLM cleaning** — see R1, same implementation. | `TODO` | Merged with R1 decisions above. |
| F2 | **`GET /jobs` endpoint + `created_at` field** — list all jobs with status/filename/timestamp, newest first. | `DONE` | **Decision:** add `"created_at": datetime.utcnow().isoformat()` when job is created in `/upload`. **Migration:** populate existing jobs in `jobs.json` with today's date at a reasonable AM time (e.g. `2026-06-30T09:00:00`) on first load if field is missing. |
| F3 | **Automatic job + file cleanup** | `ON HOLD` | Blocked on R4 design. See R4 notes. |
| F4 | **Per-upload voice selection** | `DONE` | **Decision: hardcoded list.** Passed as `voice_id: str = Form(TTS_VOICE_ID)` on `/upload`. **Voice list (default = Ava):** `en-US-Ava:DragonHDLatestNeural`, `en-US-Andrew:DragonHDLatestNeural`, `en-US-Adam:DragonHDLatestNeural`, `en-US-Alloy:DragonHDLatestNeural`, `en-US-Aria:DragonHDLatestNeural`, `en-US-Nova:DragonHDLatestNeural`. Store as a module-level list constant in `main.py` so new entries are a one-liner. |
| F5 | **`GET /download/{job_id}/text`** — serve cleaned text (or raw if no cleaned version) as plain-text download. | `DONE` | No open questions. |
| F6 | **Full UI overhaul — tab layout** — "Convert" / "History" / "Debug" tabs. | `TODO` | **Decision: CSS tabs, vanilla JS, no framework.** Dependencies: F2 (history tab), F4 (voice selector), Q2 (debug stats), Q3 (cleaning toggle). Implement F2/F4/Q2/Q3 first, then wire into tabs. |

---

## Status Values
`TODO` · `IN PROGRESS` · `DONE` · `WONT FIX` · `ON HOLD`

