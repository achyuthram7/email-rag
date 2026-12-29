# Evaluation report

## Test setup

- **Hardware:** ASUS ROG Zephyrus M16, Intel Core i9, 16 GB RAM, NVIDIA RTX 4070 Laptop GPU (8 GB), on AC power in performance mode.
- **Software:** Windows 11 with WSL2 (Ubuntu 24.04); Ollama; Postgres 17 + pgvector in Docker.
- **Models:** Mistral 7B Instruct Q4_K_M (8192-token context, flash attention, 8-bit KV cache), `BAAI/bge-base-en-v1.5`, `cross-encoder/ms-marco-MiniLM-L-6-v2`.
- **Data:** three synthetic mailboxes (28 emails each, 9 attachments in total), plus a real Gmail test account.

## Method

The synthetic data was generated from written scenarios (`scripts/scenarios.py`), so the correct answers are known in advance. `answer_key.json` holds 18 questions, six per user: the assignment's four example queries, one question answered only by a PDF attachment, and one about the user's secret project. `scripts/evaluate.py` runs every question through the full pipeline and measures:

- **Retrieval hit rate and recall:** did the expected emails appear among the sources? For "What did X say" questions, only X's own emails count as expected.
- **Fact score:** the share of the answer key's facts (amounts, dates, names) that appear in the answer. This is a strict exact-match measure: a correct answer phrased differently can lose points, while it never rewards a fact that is absent.
- **Planner accuracy:** whether the planner chose the right question type.
- **Latency per stage** (median and 95th percentile, models warm), **retrieval latency** without the LLM, and **embedding throughput** on a batch of 640 stored chunks.

Full results, including every answer that missed a fact, are in [evaluation_results_baseline.md](evaluation_results_baseline.md).

## Results

> **To fill in from the evaluation run** (`docs/evaluation_results_baseline.md`).

| Metric | Result |
|---|---|
| Retrieval hit rate | _ |
| Retrieval recall | _ |
| Answer fact score | _ |
| Fully correct answers | _ |
| Planner accuracy | _ |

## Performance

| Measurement | Result |
|---|---|
| Embedding throughput (GPU, batch of 640 chunks) | _ chunks/s |
| Retrieval latency, median (semantic + BM25 + rerank) | _ ms |
| Answer generation speed | about 50 tokens/s (46–53 observed) |
| Typical answer time, models warm | 1–3 s for specific questions; 3–8 s for summaries |
| End-to-end question time, median (models warm) | _ s |
| First question after idle (Mistral loading into GPU) | 27–44 s |
| Embedding and reranker model load | 12–24 s with `HF_HUB_OFFLINE=1` (15–32 s before) |
| Ingestion of one 28-email mailbox (31 chunks) | embedding 0.4 s; parsing 0.3 s; database 0.4 s |
| Gmail incremental sync with nothing new | 0.6 s |
| Synthetic data generation (84 emails, Mistral) | 5.1 minutes |

## Multi-user isolation

`scripts/test_isolation.py` passed all checks: 29 of 29 for the three synthetic users, and more once Gmail users are included. It checks:

- rows visible with no user identified (zero),
- that each user sees exactly their own emails,
- opening every other user's emails by id (none returned),
- writing into other users' accounts (blocked by the database),
- searching for every user's secret project (found only by its owner, even among raw candidates before reranking).

As a negative control, the test was run with row-level security switched off: every check failed. This shows the test genuinely detects leaks. In the web interface, opening another user's email returns 404.

## Challenges and solutions

1. **List answers copied whole emails.** Asked for a one-line-per-email list, Mistral reproduced the full emails (599 tokens, 12.6 s). *Solution:* the model now returns only one-sentence summaries as schema-constrained JSON, and Python builds the list. The same question then took 2.9 s.
2. **Summaries missed the right conversations.** For "Summarize all conversations about the product launch", the reranker scored the real launch emails at 0.01–0.03, similar to unrelated ones. Meanwhile a budget email scored 0.78 because it literally mentions "product team" and "launch events". *Solution:* the reranker reads the short topic instead of the full sentence; summaries use a gentler cutoff and are expanded to whole conversations; and the prompt tells the model to skip unrelated sources.
3. **The planner invented filters.** It treated "LogiTrack" as a sender, which filtered out every relevant email. *Solution:* a sender is kept only if the question names it and an email actually comes from it; dates are kept only if the question mentions time; and an empty filtered search falls back to searching everything, with a note.
4. **Number mix-ups.** One answer said "a surplus of $20,000 due to logistics being $27,000 under plan". Checking the source showed that the *synthetic email itself* said this: Mistral introduced the inconsistency when generating the data, and the answer reported it faithfully. *Lesson:* checking that facts are present does not catch wrong relationships between them. Answers now also use temperature 0 and an instruction to copy numbers exactly.
5. **Brittle checks during data generation.** The generator retried a conversation three times because Mistral wrote "contract a backup supplier" rather than the exact phrase expected. *Solution:* shorter, essential fact phrases.
6. **Slow starts.** The embedding library contacted Hugging Face on every start, and Ollama unloaded Mistral after 5 idle minutes. *Solution:* `HF_HUB_OFFLINE=1`, which also proves the system runs offline; `OLLAMA_KEEP_ALIVE=30m`; and an interactive mode and web server that load the models once.
7. **Row-level security and vector indexes.** An HNSW index proposes candidates before row-level security filters them, which can leave one user with too few results. *Solution:* a wider search (`hnsw.ef_search = 200`) and pgvector's iterative index scan.
8. **Gmail sync timing.** Messages that arrive while a sync runs could be missed. *Solution:* take the history checkpoint before listing (duplicates are skipped by a unique constraint), and fall back to a full listing when the checkpoint expires.
9. **Environment issues on Windows and WSL.** The Ollama installer needed `zstd`; pasting multi-line `sudo` commands swallowed lines into the password prompt; and cron runs only while WSL is running. Each is documented in the setup instructions.

## Limitations

- **Small, synthetic evaluation set.** 18 questions over clean synthetic mail. Real mail is messier: newsletters, long threads, signatures and forwarded chains. Real Gmail was tested with a handful of messages.
- **Strict fact matching.** Correct but differently phrased answers can score lower.
- **7B model behavior.** It occasionally attaches numbers to the wrong thing, omits citations, or adds inferred details (it once added a year a document did not state).
- **Weak reranking for broad topics.** The small reranker does not understand vague references ("the product" meaning Atlas X2).
- **No OCR yet.** Scanned PDFs and images are skipped, and reported as skipped.
- **Context cap on summaries.** Summaries are limited to about 3,500 words of sources; very broad topics would need map-reduce summarization.
- **Gmail gaps.** Deleted Gmail messages are not removed locally; sign-ins expire weekly in Google's Testing mode; and cron runs only while WSL is running.
- **Single-user-at-a-time web app.** It answers one question at a time, which is suitable for a local demo but not for many simultaneous users.

## Potential improvements and production considerations

- **Better models:** compare a stronger reranker (`BAAI/bge-reranker-base`) and other LLMs (Qwen2.5 7B, Llama 3.1 8B) with `scripts/evaluate.py`. Model names are settings, so no code changes are needed.
- **Richer content:** OCR for scanned documents (Tesseract), table structure (Docling), image descriptions and image embeddings, and audio and video transcripts with timestamps.
- **Better summaries and recall:** map-reduce summarization for large topics, and LLM query expansion for vague references.
- **Scale:**
  - a vLLM server for concurrent users;
  - a job queue (for example Redis + RQ) for syncing;
  - Gmail push notifications instead of polling;
  - connection pooling;
  - a database-side BM25 index (such as ParadeDB's `pg_search`) instead of in-memory indexes;
  - table partitioning per user.
- **Security and compliance:**
  - Google's app verification and security assessment before opening Gmail access to the public;
  - a secrets manager instead of `.env`, and HTTPS;
  - audit logging;
  - propagating Gmail deletions, with data-retention rules;
  - automated prompt-injection tests, since emails are untrusted input.
