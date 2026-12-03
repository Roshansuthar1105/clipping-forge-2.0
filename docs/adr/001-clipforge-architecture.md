# ADR-001: ClipForge Local Windows Architecture

**Status:** Accepted
**Date:** 2026-12-03
**Deciders:** User Specification & ClipForge Engineering

## Context
ClipForge is a local-only Windows desktop/web application (CPU-only, no GPU) that turns YouTube videos into vertical short-form clips with Hindi-to-Hinglish word-level subtitles (strictly suppressing subtitles during silent gaps > 0.4s), auto-generated part labels and LLM copy, and direct local-file publishing to YouTube Shorts, Instagram Reels, and Facebook Reels.

Key constraints:
- Windows PC (16 logical CPU cores, no GPU).
- Must support parallel background processing of multiple videos simultaneously without blocking the UI.
- Must persist job state across restarts.
- Must handle Groq free-tier rate limits (`429`) gracefully via exponential backoff and RQ requeue.

## Decision
1. **Web & API Layer**: **FastAPI + Uvicorn** serving a modern single-page UI (Tailwind CSS + Alpine.js) and JSON REST endpoints (`/api/jobs`, `/api/publish`, `/api/accounts`, `/api/health`).
2. **Task Queue**: **RQ (Redis Queue) + Memurai/Redis**. Because Windows lacks POSIX `os.fork()`, we run multiple `rq.SimpleWorker` OS processes (default 3–4 workers for 16 logical cores, configurable via `RQ_WORKER_COUNT`) against Redis, avoiding `fork()` crashes while achieving true multi-video parallelism.
3. **Task State**: **SQLite** in WAL mode (`data/clipforge.db`) storing `jobs`, `clips`, and `publish_logs` tables. UI polls every 5s.
4. **Video Processing**: **FFmpeg** invoked via `subprocess` and parallelized across clip parts using `concurrent.futures.ProcessPoolExecutor` capped by `FFMPEG_MAX_WORKERS` (3–4 on 8+ core CPUs) so FFmpeg's internal multi-threading does not thrash CPU cores.
5. **Subtitle Pipeline**:
   - Extract 16kHz mono audio via FFmpeg -> transcribe with Groq `whisper-large-v3-turbo` (`timestamp_granularities=["word"]`).
   - Transliterate Devanagari words to Roman Hinglish using `indic-transliteration` with readable Hinglish normalization.
   - Group words into 2–5 word blocks (max 84 chars), breaking immediately whenever `next_word.start - prev_word.end > 0.4s` so silent intervals render zero subtitles.
   - Render `.ass` subtitle files using Windows built-in `Nirmala UI` with 3 style presets (`yellow_bold`, `cyan_modern`, `white_minimal`).
   - Save both uncaptioned backup (`_raw.mp4`) and captioned clip (`_captioned.mp4`).
6. **Copy & Highlight Selection**: Groq LLM (`gpt-oss-120b` with configurable model fallback) generates titles, hashtags, and highlight timestamps; both `auto_highlight` and `equal_split` clip modes are supported.
7. **Publishing**: Direct local binary resumable uploads:
   - YouTube Data API v3 (`uploadType=resumable`).
   - Instagram Reels via Meta Graph API (`upload_type=resumable` -> `rupload.facebook.com/ig-api-upload/<CONTAINER_ID>` -> `media_publish`).
   - Facebook Reels via Meta Graph API (`upload_phase=start` -> `rupload.facebook.com/video-upload/<video_id>` -> `upload_phase=finish`).

## Consequences
- **Easier**: True parallel background processing on Windows without Streamlit rerun issues; durable SQLite job tracking; zero temporary public URLs needed for Meta uploads; high testability via isolated service boundaries.
- **Harder**: Windows requires running `SimpleWorker` processes (plus a Windows-compatible Redis server such as Memurai) instead of `rq`'s default Unix fork worker.
- **Follow-ups**: Verify `async-yt-dlp` package API and `indic-transliteration` Hinglish readability during TDD implementation.
