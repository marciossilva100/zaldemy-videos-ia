# Zaldemy: daily AI-generated short videos

*[Versão em português](README.md)*

A Python system that creates a daily English quiz about false cognates using AI. It renders the banners and narrates them with a synthetic voice. English words are recorded with an English voice and checked by speech recognition. It then builds the videos, sends them for approval on Telegram and publishes them to **TikTok, Facebook, Instagram and YouTube Shorts**, in Portuguese and Spanish.

Built almost entirely through prompts with Claude Code — the AI wrote the code. My role: designing the product and architecture, defining the business and safety rules, writing the prompts, setting up the accounts and APIs, and testing in production to find failures and decide the fixes.

## Features

- **AI content generation:** Claude writes a false-cognate quiz as JSON, with separate rules for Brazilian and Latin American audiences. The JSON is validated before anything is rendered.
- **Banners:** HTML/CSS templates rendered to 1080×1920 PNG with Playwright.
- **Narration:** ElevenLabs, with Google Cloud Text-to-Speech as a fallback.
  - English segments are recorded separately with the language locked to English.
  - Each segment is checked with Google Speech-to-Text and re-recorded if it was not spoken in English.
  - When the ElevenLabs quota runs out, the system pauses ElevenLabs until it renews and uses Google.
- **Video:** ffmpeg puts the banners, voice and background music together, with a different ending for each network.
- **Human approval:** nothing is published until it is approved on Telegram.
- **Publishing:**
  - Meta Graph API for Instagram, YouTube Data API v3 (OAuth 2.0) for YouTube Shorts.
  - Browser automation (Playwright) for TikTok and Facebook.
  - Every publication has a `--dry-run` mode.
- **Safety:**
  - Target accounts are verified before publishing, and the run stops if they don't match.
  - SHA-256 registry so the same video is never published twice.
  - Link allow-list in captions.
  - AI-generated content labels.
  - Secrets kept out of the repository and out of logs.
- **Scheduling:** Windows Task Scheduler (it can wake the PC), plus a Tkinter control panel for non-technical use.

## Documentation (Portuguese)

- [ESCOPO_DO_PROJETO.md](ESCOPO_DO_PROJETO.md): full scope (architecture, flow, decisions and problems solved).
- [LEIA-ME.md](LEIA-ME.md): installation and usage on Windows.

## Tech stack

Python · Claude Code · ElevenLabs · Google Cloud Text-to-Speech & Speech-to-Text · Playwright · ffmpeg · Meta Graph API · YouTube Data API v3 (OAuth 2.0) · Telegram Bot API · Tkinter · Windows Task Scheduler

## Getting started

```bat
instalar.bat            :: creates .venv and installs dependencies
copy .env.example .env  :: fill in the keys
"Abrir Painel.bat"      :: control panel with all actions
```

Tests: `.venv\Scripts\python -m pytest tests`

## Not in this repository

Keys and tokens (`.env`, `secrets/`), the bot's Chrome profile, logs, generated content (`output/`) and publication records.

## Credits

- Emojis: [Twemoji](https://github.com/jdecked/twemoji) (CC-BY 4.0).
- Font: Plus Jakarta Sans (SIL Open Font License).
