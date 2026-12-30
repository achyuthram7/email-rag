# Architecture

The system answers questions about a user's email and Google Drive files. It runs on one machine: Postgres with pgvector stores the data, a local embedding model and reranker find relevant passages, and Mistral 7B, served by Ollama, writes the answers. Every answer cites its sources and links to the original email or file. No data leaves the machine, and no external AI service is called.

![Architecture diagram](images/architecture.png)

*Figure 1. Emails and Drive files flow through one pipeline into Postgres (top). A question is planned, searched, reranked and answered with citations (bottom). Every search sees only the asking user's rows.*

## How data comes in

Emails arrive from `.mbox` files (the synthetic test data) or the Gmail API, and both go through one parser. It extracts the sender, recipients, subject, date and body, converts HTML to text, and removes quoted replies. Drive files and email attachments share one pipeline, which handles each file by type:

- PDF, Word, Excel and PowerPoint files are read as text, with tables kept as Markdown tables.
- Scans and images are read with Tesseract OCR, after erasing table grid lines so rows stay together.
- A local vision model describes images and charts, so a chart with no text on its bars is still searchable.
- Whisper transcribes audio and video with timestamps. Videos also yield key frames wherever the picture changes, each stored with OCR and a description.

Text is split into chunks of up to 250 words, each starting with a short header (sender, date, subject) so it makes sense on its own. Original files are stored too, so answers can link to the real document or recording. Each email is stored in one transaction, and a unique message ID means a repeated import never duplicates anything.

## How a question is answered

1. Plan: Mistral reads the question and returns a small JSON plan: the type of question (a specific answer, a list of emails, the latest email from someone, or a summary), the sender, the topic and any dates. Invented filters are discarded: a sender must be named in the question and exist, and dates need a time period in the question.
2. Retrieve: Semantic search (pgvector) finds similar meaning, and BM25 finds exact terms such as names or amounts. Reciprocal rank fusion merges the two lists, and a cross-encoder rescores them, dropping unrelated candidates so a question about something absent gets "not found" instead of a guess. "When did I last hear from..." questions skip similarity search and use a date-sorted database query. Summaries pull in whole conversations.
3. Answer: Mistral writes the answer from numbered sources only, at temperature 0, and cites them like [2]. For lists, it returns one-sentence summaries as JSON and Python lays out the list. Anyone can send an email containing instructions, so the prompt marks sources as untrusted, and the model has no tools that can act.

## Components and models

| Component | Choice | Reason |
|---|---|---|
| LLM | Mistral 7B Instruct, Q4_K_M, via Ollama | Suggested by the assignment; Apache-2.0; good instruction following for its size; fits fully in 8 GB of VRAM |
| Embeddings | BAAI/bge-base-en-v1.5 (768 dimensions) | Strong retrieval quality for a 110M-parameter model; MIT license; fast on a GPU |
| Reranker | cross-encoder/ms-marco-MiniLM-L-6-v2 | A large precision gain for about 90 MB, which leaves GPU memory for Mistral |
| Keyword search | BM25 (rank-bm25), one index per user | Catches exact names, codes and numbers that embeddings blur |
| Vector database | Postgres 17 with pgvector | Preferred by the assignment; vectors, metadata and access control in one transactional database |
| Vision | Qwen2.5-VL 7B via Ollama | Apache-2.0; reads chart values that OCR cannot see |
| Speech | faster-whisper, small model | MIT license; accurate for its size; runs on the GPU or the CPU |
| OCR | Tesseract 5 | Mature, Apache-2.0, runs on the CPU |

### LLM and quantization

The development laptop has an RTX 4070 Laptop GPU with 8 GB of memory. At Q4_K_M quantization, Mistral's weights take about 4.4 GB. Flash attention and an 8-bit context cache roughly halve the context's memory, so an 8192-token context fits and the model runs entirely on the GPU at about 48 tokens per second. Q5_K_M would also fit but leaves less room for the other models; Q8 does not fit. Ollama keeps Mistral loaded for 30 minutes, so only the first question after an idle period waits for loading.

### Embedding model

bge-base reads up to 512 tokens, and a 250-word chunk is about 330, which leaves room for the header. On the GPU it embeds about 215 chunks per second. bge-small is faster, but at this scale the larger model costs almost nothing extra.

### Vector database configuration

Three tables hold the data: `emails` (one row per message or Drive file), `chunks` (text plus a 768-number embedding) and `attachments` (the original files). An HNSW index with cosine distance serves similarity search. Row-level security filters rows after the index proposes candidates, so each search widens the index search (`hnsw.ef_search = 200`) and uses pgvector's iterative scan to avoid running short. Postgres was chosen over a dedicated vector store for its row-level security, SQL for date-sorted questions, and transactions.

## Multi-user isolation

Isolation does not depend on application code remembering to filter. Four layers enforce it:

1. Row-level security on `emails`, `chunks` and `attachments` allows a row only when its owner matches the session's user, for reading and writing, even for the table owner.
2. The application connects as `app_user`, which cannot bypass the policies. Each transaction sets the user with `set_config(..., true)`, like `SET LOCAL`, so it never leaks into the next one. With no user set, every query returns zero rows.
3. Foreign keys tie each chunk and file to its email's owner, and each user's BM25 index is built only from that user's rows.
4. Authentication has two paths. Synthetic test users log in with a user ID and an scrypt-hashed password. Real accounts sign in with Google OAuth2 (PKCE, a state check, a verified Google identity, and a Fernet-encrypted refresh token), which proves the user owns the mailbox being synced. The command-line tools take a `--user` parameter, as operator tools for someone with access to the machine.

`scripts/test_isolation.py` checks every pair of users, in the database and in search, and the web interface returns 404 for another user's email or file.

## Gmail and Drive sync

Gmail sync imports the newest 500 messages, then fetches only new ones through Gmail's history API. Drive sync converts Google formats (Docs to Word, Sheets to Excel, Slides to PDF) and tracks new, changed and deleted files. Cron runs both every 10 minutes.
