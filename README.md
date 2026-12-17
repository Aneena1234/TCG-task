# AI Energy Exploration Reel Pipeline

This repository contains a pipeline prototype for generating short-form (9:16) video content about AI in energy exploration.

## Demo (Works Now ? No API Keys, No `.env`)

This demo produces a local sample video using a bundled sample story, a placeholder presenter image, Windows built-in text-to-speech (free, no key), and FFmpeg.

```powershell
python demo.py
```

**Output:** `output/demo_reel.mp4` (9:16 MP4 with burned-in captions)

**What the demo does:**
- Uses a bundled sample news story (local static text)
- Uses the bundled presenter image (`assets/presenter.jpg`), scaled to fill the 9:16 frame (no stretching)
- Generates narration audio with Windows built-in SAPI voice (no API key)
- Renders a 1080x1920 MP4 with wrapped title text and lower-third captions (max 2 lines) using FFmpeg

## What Is Not Working Yet / Not Included in Demo

- **Live news ingestion** (RSS fetching, filtering, deduplication) ? implemented in code, not wired into the demo
- **Fact-checking / claim verification (Gemini)** ? requires API key and live integration testing
- **Script generation / translation (Gemini)** ? requires API key and live integration testing
- **Gemini TTS** ? requires API key; demo uses local Windows SAPI voice instead
- **Lip-sync (MuseTalk on Kaggle GPU)** ? not implemented in demo; requires Kaggle credentials, model weights, and GPU run validation
- **B-roll retrieval (Pexels)** ? requires API key
- **Cloudinary upload / hosting** ? requires credentials
- **Instagram publishing** ? requires Meta/Instagram credentials and live validation
- **End-to-end live run** ? not verified with real credentials in this environment
- **Production scheduling/monitoring** ? GitHub Actions workflow exists, but live secrets and runtime validation are still required

## Repository Contents (Prototype)

- `demo.py` ? one-command local demo (no keys, no `.env`)
- `assets/presenter.jpg` - presenter image used by the demo (replace with a licensed asset for production)
- `pipeline.py` / `stages/` / `common/` ? pipeline implementation (live integrations require configuration)
- `tests/` ? automated tests for pipeline modules
- `.env.example` ? environment variable template for live configuration
- `.github/workflows/daily-reel.yml` ? scheduled workflow (requires secrets/vars)

## Notes

- The demo output is a placeholder sample to show the video assembly concept.
- No secrets are included. `.env` is ignored by git.
- For production use, replace the placeholder presenter image with a licensed asset and configure live credentials.
