# Local Email RAG

Ask questions about your email in plain English and get answers with links to the source emails. Everything runs on your own machine: an open-source LLM (Mistral 7B via Ollama), local embedding and reranking models, and Postgres with pgvector. No data leaves the machine, and no external AI APIs are called.

Several users share one system, and each can only ever reach their own emails. This is enforced by Postgres row-level security, not by application code alone.

**Demo video:** [an 8-minute walkthrough](https://drive.google.com/file/d/1Zdgf3BO6XoFnYCGyYkhIdh4xwcB2IPEx/view?usp=sharing) with voice-over and captions, covering the example queries, multi-user isolation, Gmail and Google Drive sync, and attachments read with OCR, image descriptions and transcripts.

## Features

- **Email ingestion** from standard `.mbox` files and directly from **Gmail** (Google sign-in, read-only access), including **attachments** (PDF, Word, Excel, text, HTML). Bodies and attachments are parsed, chunked and embedded.
- **Original attachments kept, with OCR, tables and image descriptions**: each attachment is stored as the original file, which answers link to. Scanned PDFs and images are read with Tesseract OCR (grid lines are erased first, so tables keep their rows); tables in PDFs and Word files are kept as Markdown tables; and a local vision model (Qwen2.5-VL 7B) describes images and charts, so they are searchable even without text.
- **Google Drive**: Drive files are imported as searchable documents through the same pipeline. Google Docs, Sheets, Slides and Drawings are converted to Word, Excel, PDF and PNG first; uploaded PDFs, Office files (including PowerPoint), scans, images and recordings are read as they are. Each sync imports new files, re-imports changed ones, and removes deleted ones. Answers link to the file in Drive.
- **Audio and video**: speech in recordings is transcribed with timestamps (faster-whisper), and videos are split into key frames where the picture changes (new slides, new scenes). Each key frame is stored as an image with OCR and a description. Answers link to the exact moment in the recording.
- **Hybrid retrieval**: semantic search (pgvector, HNSW) combined with BM25 keyword search through reciprocal rank fusion, then a cross-encoder reranker with a relevance cutoff.
- **Query planning**: Mistral classifies each question (specific answer, list, latest email, summary) and extracts the sender and dates. "When did I last hear from..." becomes a date-sorted database query rather than a similarity search.
- **Cited answers**: every claim cites a numbered source, with a link to the original email (in Gmail, or in the local web viewer).
- **Multi-user isolation**: row-level security, a limited database role, encrypted Gmail tokens, and an automated test that checks every pair of users.
- **Web interface** with password login and "Sign in with Google", plus a command-line interface.
- **Automatic Gmail sync** with cron: incremental, via Gmail's history API.
- **Metrics**: ingestion, retrieval and generation timings are recorded, and an evaluation script measures accuracy against an answer key.

## Architecture

```mermaid
flowchart LR
    subgraph Sources
        M[".mbox files<br/>(synthetic data)"]
        G["Gmail API<br/>(OAuth, read-only)"]
    end
    subgraph Ingestion
        P["Parse email<br/>+ attachment text"] --> C["Chunk<br/>(250 words + header)"] --> E["Embed<br/>bge-base-en-v1.5 (GPU)"]
    end
    M --> P
    G --> P
    E --> DB[("Postgres + pgvector<br/>row-level security")]
    subgraph Question
        Q["Question"] --> PL["Plan<br/>(Mistral, JSON)"]
        PL --> S1["Semantic search<br/>(pgvector HNSW)"]
        PL --> S2["BM25 keyword search"]
        S1 --> F["Fusion (RRF)<br/>+ rerank (cross-encoder)"]
        S2 --> F
        F --> A["Answer with citations<br/>(Mistral 7B via Ollama)"]
    end
    DB --- S1
    DB --- S2
```

Design decisions and their reasons are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) ([PDF](docs/ARCHITECTURE.pdf)). Measured accuracy and performance are in [docs/EVALUATION.md](docs/EVALUATION.md) ([PDF](docs/EVALUATION.pdf)). Step-by-step demo commands are in [docs/DEMO.md](docs/DEMO.md).

## Requirements

- Linux, or Windows 11 with WSL2 (developed on Ubuntu 24.04 under WSL2)
- An NVIDIA GPU with 8 GB of memory is recommended (developed on an RTX 4070 Laptop GPU); a CPU works, but slowly
- 16 GB RAM, about 15 GB of free disk space
- Docker, Python 3.12, [Ollama](https://ollama.com), and Tesseract OCR (`sudo apt install tesseract-ocr`)

## Setup

```bash
# 1. Get the code and create the configuration file
git clone <this repository> email-rag && cd email-rag
cp .env.example .env        # then edit .env: set both passwords to your own values

# 2. Start Postgres with pgvector (tables and security policies are created automatically)
docker compose up -d

# 3. Python environment
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 4. The local LLM, and OCR for scanned attachments
ollama pull mistral
ollama pull qwen2.5vl:7b          # describes image attachments (optional: set VISION_ENABLED=0 to skip)
sudo apt install -y tesseract-ocr
# Speech recognition model for audio and video (one-time download, about 500 MB)
HF_HUB_OFFLINE=0 python -c "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu')"
```

The embedding and reranking models download automatically on first use (about 530 MB). After that, set `HF_HUB_OFFLINE=1` in `.env` to run fully offline.

Recommended Ollama settings (memory-saving, and keeping Mistral loaded between questions) are in [docs/DEMO.md](docs/DEMO.md#1-set-up-the-environment).

## Usage

```bash
# Load the synthetic mailboxes (3 users, 28 emails each, with attachments)
python -m emailrag.ingest --user alice data/synthetic/alice.mbox
python -m emailrag.ingest --user bob data/synthetic/bob.mbox
python -m emailrag.ingest --user carol data/synthetic/carol.mbox

# Re-import with the latest attachment handling (OCR, tables, original files)
python -m emailrag.ingest --user alice data/synthetic/alice.mbox --replace
python -m emailrag.gmail_sync --user alice.test --rebuild

# Ask questions (add --debug to see the plan and every retrieved source)
python -m emailrag.ask --user alice "What did Sarah say about the Q4 budget?"
python -m emailrag.ask --user alice          # interactive: many questions, models load once

# Open a source email by the number in its link
python -m emailrag.show --user alice 13

# Guided demo, isolation test and evaluation
python scripts/demo.py
python scripts/test_isolation.py
python scripts/evaluate.py

# Web interface (set passwords first with: python -m emailrag.users set-password alice)
uvicorn emailrag.web:app --port 8000        # then open http://localhost:8000
```

### Gmail and Google Drive (optional)

1. Create a Google Cloud project, enable the **Gmail API** and the **Google Drive API**, add the `gmail.readonly` and `drive.readonly` scopes under Data Access, add yourself as a test user, and create a **Web application** OAuth client with the redirect URI `http://localhost:8000/auth/google/callback`. Save its JSON as `client_secret.json` in the project folder.
2. Add `TOKEN_ENCRYPTION_KEY` to `.env`. Generate one with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.
3. Start the web interface and click **Sign in with Google**. The first sync starts automatically.
4. Sync on demand with `python -m emailrag.gmail_sync --all` and `python -m emailrag.drive_sync --all`, or both every 10 minutes with cron:
   `(crontab -l; echo "*/10 * * * * $HOME/email-rag/scripts/sync.sh") | crontab -`

## Configuration

All settings live in `.env` (see `.env.example`):

| Setting | Purpose |
|---|---|
| `POSTGRES_PASSWORD` | Database admin account (setup and admin tools only) |
| `APP_DB_PASSWORD` | The limited `app_user` account the application uses |
| `SESSION_SECRET` | Signs web login cookies |
| `TOKEN_ENCRYPTION_KEY` | Encrypts stored Gmail refresh tokens |
| `HF_HUB_OFFLINE` | Set to `1` once the models are downloaded |
| `LLM_MODEL`, `EMBEDDING_MODEL`, `RERANK_MODEL` | Swap models (defaults: `mistral`, `BAAI/bge-base-en-v1.5`, `cross-encoder/ms-marco-MiniLM-L-6-v2`) |
| `RERANK_MIN_SCORE` | Relevance cutoff for sources (default 0.01; lists and summaries use 0.001) |
| `OCR_ENABLED`, `OCR_LANGUAGE` | OCR for scanned PDFs and images (defaults: on, `eng`) |
| `WHISPER_MODEL`, `WHISPER_DEVICE` | Speech recognition (defaults: `small`, `auto`: the GPU if Whisper's GPU libraries work, otherwise the CPU) |
| `SCENE_CHANGE_THRESHOLD`, `MAX_KEY_FRAMES` | Key-frame detection: percent of pixels that must change (default 1.0), and a cap per video (default 10) |
| `VISION_ENABLED`, `VISION_MODEL` | Image descriptions (defaults: on, `qwen2.5vl:7b`; `moondream` is a smaller, faster alternative) |
| `GMAIL_QUERY`, `GMAIL_MAX_MESSAGES` | Which Gmail messages to import, and a cap for the first sync |
| `DRIVE_QUERY`, `DRIVE_MAX_FILES` | Which Drive files to import (default: everything except folders and trash), and a cap (default 200) |

## Project structure

```
emailrag/            the application package
  config.py          settings (from .env)
  db.py              connections; user_transaction() sets the user for row-level security
  parsing.py         raw email to clean fields (shared by mbox and Gmail)
  extract_text.py    attachment and HTML text extraction
  chunking.py        splitting into chunks with a context header
  embeddings.py      embedding model and reranker
  vision.py          image descriptions with a local vision model
  media.py           audio and video: timestamped transcripts and key frames
  ingest.py          mbox ingestion pipeline (also used by Gmail sync)
  retrieval.py       semantic + BM25 search, fusion, reranking, thread expansion
  answering.py       planning, source selection, prompts, cited answers
  llm.py             Ollama client with timing
  ask.py, show.py    command-line tools
  web.py             web interface (FastAPI)
  auth.py, users.py  password hashing and user management
  google_auth.py     Google sign-in, encrypted tokens
  gmail_sync.py      Gmail import and incremental sync
  drive_sync.py      Google Drive import: format conversion, change and deletion tracking
scripts/             data generation, demo, isolation test, evaluation, cron wrapper
db/init/             database schema and security policies
data/synthetic/      example dataset (3 mailboxes) and answer key
data/metrics/        recorded timings and evaluation results
docs/                architecture, evaluation and demo documentation
```

## Troubleshooting

- **`Connection refused` from the database:** check that Docker Desktop is running and `docker compose ps` shows `healthy`.
- **The first question is slow (30 s or more):** Ollama is loading Mistral into GPU memory. With `OLLAMA_KEEP_ALIVE=30m`, later questions are fast.
- **`Could not reach the Hub ... offline mode is enabled`:** this is informational. The models are loaded from the local cache.
- **Gmail shows "needs reconnect":** Google sign-ins for apps in Testing mode expire after 7 days. Sign in with Google again.
