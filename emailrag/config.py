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

# Links for emails that only exist locally (not in Gmail) point to this app.
APP_BASE_URL = os.getenv("APP_BASE_URL", "http://localhost:8000")

# Timing results are appended here for the evaluation report.
METRICS_DIR = PROJECT_DIR / "data" / "metrics"
