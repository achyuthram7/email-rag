"""Settings shared by the whole project.

Secrets (the database password) come from the .env file in the project
folder. Everything else has a sensible default that .env can override.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_DIR / ".env")

# Database: the app always connects as the limited app_user account,
# so row-level security applies to every query it makes.
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = int(os.getenv("DB_PORT", "5432"))
DB_NAME = os.getenv("DB_NAME", "emailrag")
APP_DB_USER = os.getenv("APP_DB_USER", "app_user")
APP_DB_PASSWORD = os.getenv("APP_DB_PASSWORD")
if not APP_DB_PASSWORD:
    raise RuntimeError("APP_DB_PASSWORD is missing. Add it to the .env file in the project folder.")

# The admin account is used only by admin tools (managing users, the
# isolation test), never by the app itself.
ADMIN_DB_USER = os.getenv("ADMIN_DB_USER", "postgres")
ADMIN_DB_PASSWORD = os.getenv("POSTGRES_PASSWORD")

# Signs the web login cookie. Set it in .env so logins survive a restart;
# without it, a random key is used and everyone is logged out on restart.
SESSION_SECRET = os.getenv("SESSION_SECRET") or os.urandom(32).hex()

# Embeddings: bge-base produces 768 numbers per text, matching vector(768)
# in the database schema. Queries get an instruction prefix; stored passages
# do not, as the model's authors recommend.
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "BAAI/bge-base-en-v1.5")
EMBEDDING_DEVICE = os.getenv("EMBEDDING_DEVICE", "cuda")  # falls back to cpu if no GPU
QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "

# Chunking: bge-base reads at most 512 tokens. 250 words is roughly 330
# tokens, which leaves room for the header line added to every chunk.
CHUNK_WORDS = 250
CHUNK_OVERLAP_WORDS = 40

# Reranker: a small cross-encoder that rescores the best search results by
# reading the question and each chunk together. MiniLM is about 90 MB, which
# leaves almost all GPU memory to Mistral.
RERANK_MODEL = os.getenv("RERANK_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2")
RERANK_DEVICE = os.getenv("RERANK_DEVICE", "cuda")  # falls back to cpu if no GPU

# Local LLM served by Ollama. 8192 tokens leaves room for the sources,
# the instructions and the answer.
LLM_MODEL = os.getenv("LLM_MODEL", "mistral")
LLM_CONTEXT_TOKENS = int(os.getenv("LLM_CONTEXT_TOKENS", "8192"))

# Retrieval: how many results each search method returns before fusion, how
# many sources the LLM gets for each kind of question, and a cap on the
# total size of those sources (3,500 words is roughly 4,700 tokens).
SEARCH_CANDIDATES = 20
SOURCES_PER_INTENT = {"answer": 5, "list": 8, "latest": 3, "summarize": 12}
CONTEXT_WORD_BUDGET = 3500

# Sources the reranker rates below this relevance (0 to 1) are dropped, so an
# unrelated question gets "not found" instead of an answer built on noise.
RERANK_MIN_SCORE = float(os.getenv("RERANK_MIN_SCORE", "0.01"))
# Lists and summaries cover a broad topic ("the product launch", "the API
# integration project"), which a search-trained reranker scores low even for
# relevant emails, so they use a gentler cutoff. Mistral then leaves out
# anything unrelated.
RERANK_MIN_SCORE_SUMMARY = float(os.getenv("RERANK_MIN_SCORE_SUMMARY", "0.001"))

# OCR for scanned PDF pages and images (needs the tesseract program installed).
# OCR_SCALE renders PDF pages at 72 x scale dpi; 3 (216 dpi) reads small print well.
OCR_ENABLED = os.getenv("OCR_ENABLED", "1") == "1"
OCR_LANGUAGE = os.getenv("OCR_LANGUAGE", "eng")
OCR_SCALE = float(os.getenv("OCR_SCALE", "3"))
MAX_PDF_PAGES = int(os.getenv("MAX_PDF_PAGES", "30"))

# Image descriptions: a local vision model (through Ollama) describes image
# attachments (photos, charts, diagrams), so they are searchable even without
# text. Images smaller than VISION_MIN_SIDE pixels (logos, icons) are skipped.
VISION_ENABLED = os.getenv("VISION_ENABLED", "1") == "1"
VISION_MODEL = os.getenv("VISION_MODEL", "qwen2.5vl:7b")
VISION_MIN_SIDE = int(os.getenv("VISION_MIN_SIDE", "150"))
# Larger images are scaled down before description: fewer visual tokens, much faster
VISION_MAX_SIDE = int(os.getenv("VISION_MAX_SIDE", "896"))

# Audio and video attachments: speech is transcribed with faster-whisper; for
# videos, a frame is sampled every FRAME_SAMPLE_SECONDS and kept as a key frame
# when more than SCENE_CHANGE_THRESHOLD percent of its pixels changed clearly
# since the last key frame. Key frames get OCR and a vision description.
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "small")
WHISPER_DEVICE = os.getenv("WHISPER_DEVICE", "auto")  # auto: GPU if its libraries work, else CPU
FRAME_SAMPLE_SECONDS = float(os.getenv("FRAME_SAMPLE_SECONDS", "1"))
SCENE_CHANGE_THRESHOLD = float(os.getenv("SCENE_CHANGE_THRESHOLD", "1.0"))
MAX_KEY_FRAMES = int(os.getenv("MAX_KEY_FRAMES", "10"))
MAX_MEDIA_MINUTES = int(os.getenv("MAX_MEDIA_MINUTES", "30"))
MAX_MEDIA_BYTES = 25 * 1024 * 1024  # Gmail's attachment limit

# Links for emails that only exist locally (not in Gmail) point to this app.
APP_BASE_URL = os.getenv("APP_BASE_URL", "http://localhost:8000")

# Gmail: the OAuth client file downloaded from Google Cloud, where Google
# sends the browser back after sign-in, and the key that encrypts stored tokens.
GOOGLE_CLIENT_SECRETS = PROJECT_DIR / os.getenv("GOOGLE_CLIENT_SECRETS", "client_secret.json")
GOOGLE_REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI", f"{APP_BASE_URL}/auth/google/callback")
GOOGLE_SCOPES = ["openid", "https://www.googleapis.com/auth/userinfo.email",
                 "https://www.googleapis.com/auth/userinfo.profile",
                 "https://www.googleapis.com/auth/gmail.readonly",
                 "https://www.googleapis.com/auth/drive.readonly"]
TOKEN_ENCRYPTION_KEY = os.getenv("TOKEN_ENCRYPTION_KEY")
# Which Gmail messages to import, and a cap on the first sync of a big mailbox
GMAIL_QUERY = os.getenv("GMAIL_QUERY", "-in:spam -in:trash -in:drafts newer_than:2y")
GMAIL_MAX_MESSAGES = int(os.getenv("GMAIL_MAX_MESSAGES", "500"))
# Google Drive: which files to import (folders and trashed files never), and a cap
DRIVE_QUERY = os.getenv("DRIVE_QUERY", "trashed = false and mimeType != 'application/vnd.google-apps.folder'")
DRIVE_MAX_FILES = int(os.getenv("DRIVE_MAX_FILES", "200"))

# Timing results are appended here for the evaluation report.
METRICS_DIR = PROJECT_DIR / "data" / "metrics"
