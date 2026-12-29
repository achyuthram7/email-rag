# Architecture

## System overview

The system has two paths that meet in one Postgres database.

**Ingestion.** Emails come from `.mbox` files or the Gmail API (fetched in raw RFC 822 format). Both sources go through the same parser, which extracts the sender, recipients, subject, date, body and attachments. HTML is converted to text, and quoted earlier messages are removed from replies. Attachment text is extracted from PDF, Word, Excel, text, HTML and image files. Scanned PDF pages and images go through Tesseract OCR, with table grid lines erased first so rows stay together. Tables in PDFs and Word files are kept as Markdown tables. Image attachments are also described by a local vision model (Qwen2.5-VL 7B via Ollama), so photos and charts are searchable even without text. Audio and video attachments are transcribed with timestamps. Videos are also split into key frames wherever the picture changes, and each frame is stored as an image with OCR and a description, so a question can be answered from what was said *or* what was shown, with a link to that moment. The original file is stored too, so answers can link to the real document rather than only its extracted text. Bodies and attachments are split into chunks of at most 250 words with a 40-word overlap. Each chunk is prefixed with a header (sender, recipients, date, subject, attachment name), so it remains meaningful on its own. Chunks are embedded on the GPU and stored with their email's metadata, all inside one transaction per email.

**Answering.** A question first goes to a planner, then to retrieval, then to the LLM. The planner is Mistral, constrained to a JSON schema. It returns the question type (specific answer, list, latest email, or summary), the sender, the topic and any dates. Retrieval runs semantic search and BM25 keyword search, merges them with reciprocal rank fusion, and reranks the candidates with a cross-encoder. Sources the reranker rates as unrelated are dropped, so a question about something absent gets "not found" rather than an answer built on noise. The LLM answers only from numbered sources and cites them, and each source carries a link to the original email.

## Component choices

| Component | Choice | Why |
|---|---|---|
| LLM | Mistral 7B Instruct (v0.3), Q4_K_M, via Ollama | Suggested by the assignment; Apache-2.0 license; strong instruction following for its size; fits fully in 8 GB of VRAM with an 8k context |
| Embeddings | `BAAI/bge-base-en-v1.5` (110M parameters, 768 dimensions) | Strong retrieval quality for its size; fast on a GPU; MIT license |
| Reranker | `cross-encoder/ms-marco-MiniLM-L-6-v2` (22M parameters) | Large precision gain for little cost; about 90 MB, leaving GPU memory to Mistral |
| Vision model | Qwen2.5-VL 7B via Ollama | Describes image attachments and charts at import time; Apache-2.0; reads chart values far better than OCR, which only sees the labels |
| Speech recognition | faster-whisper, `small` model | MIT license; accurate for its size; runs on the GPU, or on the CPU when Whisper's GPU libraries are missing; built-in voice-activity filter skips silence |
| Key frames | PyAV, one sampled frame per second | Keeps a frame when more than 1% of its pixels changed clearly since the last key frame: catches slide changes, ignores compression noise; no separate ffmpeg install needed |
| OCR | Tesseract 5 | Mature, Apache-2.0, runs on the CPU; with grid-line removal it keeps table rows together |
| Keyword search | BM25 (`rank-bm25`), one index per user | Catches exact tokens that embeddings blur: names, "Q4", amounts, product codes |
| Vector database | Postgres 17 + pgvector (HNSW, cosine) | Preferred by the assignment; vectors, metadata and access control in one transactional database |
| Interfaces | FastAPI web app; command-line tools | A browser demo with login, plus scriptable commands |

### LLM selection and quantization

The development machine has an RTX 4070 Laptop GPU with 8 GB of VRAM. Mistral 7B at Q4_K_M quantization takes about 4.4 GB for its weights. Two Ollama settings, flash attention and an 8-bit KV cache (`OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`), roughly halve the context memory. With them, an 8192-token context fits, and the model runs 100% on the GPU at about 50 tokens per second. That leaves room for the embedding model and reranker in the same GPU.

Q4_K_M is the usual balance point. Q5_K_M would also fit but leaves less headroom, and Q8 would not fit alongside the context. `OLLAMA_KEEP_ALIVE=30m` keeps the model loaded between questions, so only the first question after an idle period pays the loading cost (about 30–45 s here).

Other models considered:

- **Llama 3.1 8B:** similar quality, but under a community license rather than an open-source one.
- **Qwen2.5 7B:** stronger at structured output.
- **Phi-3 mini:** faster but weaker.

Any Ollama model can be swapped in with `LLM_MODEL`, and `scripts/evaluate.py` compares them on the same answer key.

Answers use temperature 0, and the prompt tells the model to copy numbers exactly. This came out of an observed error where the model attached the right numbers to the wrong things.

### Embedding model

bge-base reads at most 512 tokens. Chunks of 250 words (about 330 tokens) plus the header fit comfortably. Queries get the instruction prefix the model's authors recommend, while stored passages do not. Vectors are normalized, so cosine distance is the natural metric. bge-small (384 dimensions) is the faster alternative. On a GPU, the base model's extra cost is negligible at this scale: a realistic batch embeds at the rate reported in the evaluation.

### Vector database configuration

There are two tables:

- **`emails`:** one row per message: metadata, body, link, and Gmail ids.
- **`chunks`:** text plus `vector(768)` embeddings.

An HNSW index (`vector_cosine_ops`) serves similarity search. Because row-level security filters rows *after* the index proposes candidates, a plain index scan could return too few results for one user. So each search sets `hnsw.ef_search = 200` and enables pgvector's iterative index scan where available. A unique constraint on `(user_id, message_id)` makes ingestion idempotent, so re-running an import or a sync never duplicates anything.

Postgres was chosen over a dedicated vector store for three reasons:

1. **Row-level security** gives isolation enforced by the database.
2. **SQL** answers the "when did I last hear from..." question exactly, with a date sort.
3. **Transactions** keep an email and its chunks consistent.

## Retrieval design

- **Hybrid search.** Semantic search finds paraphrases ("spending plan" for "budget"); BM25 finds exact terms. Reciprocal rank fusion merges the two rankings without needing comparable scores.
- **Reranking.** The cross-encoder reads the question together with each candidate. For specific questions it gets the full question; for lists and summaries it gets the short topic, because a search-trained reranker scores "Summarize all conversations about..." poorly. Summaries use a gentler cutoff and are expanded to whole conversations (all messages sharing a thread id).
- **Planner safeguards.** Small models sometimes invent filters. A sender is kept only if the question names it *and* some email comes from it; dates are kept only if the question mentions a time period. If filters remove everything, the search runs again without them and says so.
- **List answers.** The model returns one-sentence summaries as schema-constrained JSON, and Python lays out the list. Free-form list answers had copied whole emails.
- **Prompt safety.** Email content is untrusted: anyone can send an email containing instructions. The prompt marks sources as untrusted, the model has no tools that act, and answers must cite sources.

## Multi-user implementation

Isolation is enforced at four layers:

1. **Row-level security in Postgres.** Policies on `emails`, `chunks` and `attachments` (the original files) allow a row only when its `user_id` equals the session setting `app.user_id`, for both reading (`USING`) and writing (`WITH CHECK`). `FORCE ROW LEVEL SECURITY` applies the policies even to the table owner.
2. **A limited database role.** The application connects as `app_user`, which is neither a superuser nor allowed to bypass row-level security. Every query runs inside `user_transaction()`, which calls `set_config('app.user_id', ..., true)`, equivalent to `SET LOCAL`. The setting therefore ends with the transaction and can never leak through a pooled connection. With no user set, every query returns zero rows. A composite foreign key guarantees each chunk belongs to the same user as its email.
3. **Per-user derived data.** Each user's BM25 index is built only from rows read under their own identity, so it cannot contain anyone else's text.
4. **Authentication.**
   - **Password logins** store only scrypt hashes, and sessions use signed cookies.
   - **Google sign-in** uses OAuth 2.0 with PKCE and a `state` check against forged callbacks. Identity comes from Google's verified ID token. The read-only Gmail refresh token is stored encrypted (Fernet).
   - **The web interface** returns 404 for another user's email, exactly as if it did not exist.

`scripts/test_isolation.py` verifies all of this for every pair of users. It covers rows visible with no user set, opening others' emails by id, writing into others' accounts, and searching for each user's secret "canary" facts, including the raw candidates before reranking. As a negative control, the test fails loudly when row-level security is switched off.

## Google Drive integration

The same Google sign-in also requests read-only Drive access. Each Drive file becomes one document for its owner, stored like an email (`source = 'drive'`): the file name as its subject, the owner as its sender, the modification time as its date, and its Drive link as the source link. Row-level security, search, citations and the isolation test therefore cover Drive files with no extra code.

- **Conversion.** Google's own formats are exported to formats the attachment pipeline reads: Docs to Word (keeping tables), Sheets to Excel (every sheet), Slides to PDF (slide text, with OCR for image-only slides) and Drawings to PNG (vision description and OCR). Uploaded PDFs, Office files (including PowerPoint), scans, images and recordings are downloaded as they are, so OCR, tables, image descriptions and transcripts all apply.
- **Change tracking.** Each sync lists Drive and compares it with what is stored: new files are imported, files whose modification time changed are re-imported, and files no longer in Drive (deleted or trashed) are removed from the index, original file included.
- **Graceful permission handling.** Credentials refresh with exactly the scopes the user granted. An account that signed in before Drive was added keeps syncing Gmail, and Drive reports "sign in again to grant Drive access" until the user does.

## Gmail integration

Messages are fetched with `format="raw"`, so Gmail and `.mbox` share one parser, and attachments arrive inside the raw message with no extra API calls.

- **First sync:** lists the mailbox (spam, trash and drafts excluded, capped at 500 messages).
- **Later syncs:** use the history API to fetch only messages added since a checkpoint. The checkpoint is taken *before* listing, so mail arriving mid-sync is caught next time.
- **Expired checkpoint:** if the checkpoint is too old (Gmail returns 404), the sync falls back to a full listing that downloads only missing messages.
- **Automatic syncing:** cron runs `scripts/sync.sh` every 10 minutes, and `flock` prevents overlapping runs.
- **Expired sign-ins:** these are reported per account ("needs reconnect") without stopping other accounts. This matters because Google sign-ins for apps in Testing mode expire after 7 days.
