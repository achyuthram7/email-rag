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

The same 18 questions were run twice: a baseline, and a final run after the fixes described below (the list-question fallback and the attachment extensions). Full reports: [baseline](evaluation_results_baseline.md), [final](evaluation_results_final.md).

| Metric | Baseline | Final |
|---|---|---|
| Retrieval hit rate (an expected email was retrieved) | 94% | **100%** |
| Retrieval recall (share of expected emails retrieved) | 91% | **96%** |
| Answer fact score (share of expected facts in the answer) | 86% | **92%** |
| Fully correct answers (every expected fact present) | 78% (14 of 18) | **83% (15 of 18)** |
| Planner chose the right question type | 100% | 100% |
| End-to-end time per question, median | 2.3 s | 3.0 s |

In the final run, every list, "latest" and summary question was fully correct. The three remaining misses are specific answers that are correct but leave out one detail (described below). The only retrieval gap left is Bob's rate-limit question, where the answer is right but comes from the PDF alone (33% recall).

### Baseline details

| Metric | Result |
|---|---|
| Retrieval hit rate (an expected email was retrieved) | 94% (17 of 18) |
| Retrieval recall (share of expected emails retrieved) | 91% |
| Answer fact score (share of expected facts in the answer) | 86% |
| Fully correct answers (every expected fact present) | 78% (14 of 18) |
| Planner chose the right question type | 100% (18 of 18) |

| Question type | Questions | Retrieval recall | Fact score |
|---|---|---|---|
| Specific answer (incl. attachment and secret-project questions) | 9 | 93% | 83% |
| List ("Show me emails...") | 3 | 67% | 67% |
| Latest ("When did I last hear from...") | 3 | 100% | 100% |
| Summary ("Summarize all conversations...") | 3 | 100% | 100% |

### What the four misses show

- **Three answers were correct but incomplete or phrased differently.** Alice's budget answer gave the requested $15,000 cut and the final $224,000 but left out the $10,000 actually cut. Her Project Falcon answer named SkyPerch but not the $1.2M. Bob's budget answer said the budget went "from $1.8M to $1.71M", which *is* the expected $90,000 saving, just not written as that number. These reflect the strictness of exact fact matching more than errors: none of them states anything false.
- **One was a real retrieval failure.** For Bob, "Show me emails discussing the API integration project" found nothing. His emails describe a Payflow API *migration*; the small reranker scored them below the relevance cutoff, and every candidate was dropped.
  - *First fix, which did not work:* giving list questions the gentler summary cutoff (0.001). A second evaluation run still found nothing, so the reranker rates those emails at essentially zero for "integration".
  - *Second fix:* when a list or summary question finds nothing above the cutoff, it falls back to the closest matches from semantic and keyword search, in their combined order, and Mistral judges relevance. Specific questions keep the strict behavior, so a question about something absent still gets "not found".
  - The debug output now also shows the best reranker score, so this kind of miss is visible immediately.
  - *Result:* in the final run, the reranker again rejected every candidate (best score 0.000), the fallback supplied eight, and Mistral listed exactly the three Payflow emails. Recall for this question went from 0% to 100%. Bob's rate-limit question shows the same vocabulary effect: the answer was correct, but only the PDF attachment was retrieved (33% recall), not the two emails around it.
- **Run-to-run variation.** A second full run, after re-importing every mailbox, scored 83% on facts with 72% fully correct, against 86% and 78%. The difference came from single answers omitting one detail (for example the $350,000 in Bob's Project Nightjar answer) after re-importing changed the order of sources. With 18 questions, one missing fact moves the fact score by about 3 points, so differences of that size are noise rather than real changes.
- **Latest and summary questions scored 100%.** The date-sorted database query answers "when did I last hear from" exactly, and whole-conversation expansion gave every summary all three expected facts.

## Performance

| Measurement | Result |
|---|---|
| Embedding throughput (GPU, 640 chunks of about 99 words) | 215 chunks/s (2.98 s) |
| Retrieval latency without the LLM, median (95th percentile) | 74 ms (86 ms): semantic 31 ms, BM25 3 ms, fusion and rerank 39 ms |
| Answer generation speed | 48 tokens/s on average (45–53 observed) |
| Answer generation, median (95th percentile) | 1.3 s (7.9 s); summaries generate about 350 tokens, so they take 6–9 s |
| End-to-end question time, median (95th percentile), models warm | 2.3 s (8.8 s): planning 0.84 s, retrieval 0.07 s, generation 1.3 s |
| First question after idle (Mistral loading into GPU) | 27–44 s |
| Embedding and reranker model load | 12–24 s with `HF_HUB_OFFLINE=1` (15–32 s before); 23.3 s in the evaluation run |
| Ingestion of one 28-email mailbox (31 chunks) | embedding 0.4 s; parsing 0.3 s; database 0.4 s |
| Gmail incremental sync with nothing new | 0.6 s |
| Synthetic data generation (84 emails, Mistral) | 5.1 minutes |
| OCR of a scanned page or table image | under 1 s per page; 2.6 s for an email with two OCR'd attachments |
| Re-importing the Gmail test mailbox with every extension (8 emails: 2 recordings transcribed, 4 video key frames, 6 images described, 7 attachments read with OCR) | 168 s in total, 141 s of it parsing and media processing; questions afterwards take the usual 2–3 s once Mistral is reloaded |
| Describing one image (vision model), first version | 166 s for a 1400 × 900 chart: the 6 GB vision model shared the 8 GB GPU with the embedding model, so part of it ran on the CPU. Images are now scaled to 896 pixels on their longest side, about a third of the visual tokens |

The final run measured embedding throughput at 149 chunks/s, against 215–218 chunks/s in the two earlier runs. The vision model was still loaded in GPU memory when that benchmark ran, so the 215 chunks/s figure is the representative one. This shows the practical cost of sharing one 8 GB GPU between an LLM, a vision model and the embedding model.

## Multi-user isolation

`scripts/test_isolation.py` passed all checks: 29 of 29 for the three synthetic users, and 43 of 43 once a real Gmail user was connected. Since original attachment files are now stored as well, it also checks those. It checks:

- rows visible with no user identified (zero),
- that each user sees exactly their own emails,
- opening every other user's emails and attachment files by id (none returned),
- writing into other users' accounts (blocked by the database),
- searching for every user's secret project (found only by its owner, even among raw candidates before reranking).

As a negative control, the test was run with row-level security switched off: every check failed. This shows the test genuinely detects leaks. In the web interface, opening another user's email returns 404.

## Attachment extension: OCR, tables and original files

Attachments are now kept as original files (in a row-level-secured `attachments` table) and linked from answers, so a user can open the real document, image or scan. Text extraction was extended:

- **Scanned PDF pages** (no text layer) are rendered at 216 dpi and read with Tesseract OCR.
- **Images** (PNG, JPEG, TIFF and others) are read with OCR. Images containing tables have their grid lines erased first, so rows stay together.
- **Tables in PDFs and Word files** are kept as Markdown tables, preserving rows and columns.

- **Images are also described by a local vision model** (Qwen2.5-VL 7B via Ollama, Apache-2.0): what kind of image it is, a chart's title, axes, key values and which item is largest, or a diagram's parts and connections. This makes photos and charts searchable even when they contain little or no text. Descriptions are written once, at import time, so questions never wait for the vision model. Images under 150 pixels on their shorter side (logos, icons) are skipped.

On a test "scan" with noise, blur and a 0.6° tilt, OCR read every fact correctly (purchase order number, amount, payment terms, signatory, date) in under a second. On a photographed table, every row came back intact once grid lines were erased (see challenge 9). On real Gmail, a bar chart sent with an email that names no category or amount was described correctly (every category, with close estimates: Development about $52,000 down to Security review about $5,000). Both "Which category takes the largest share of the budget?" (Development) and "Which category is smallest?" (Security review) were answered correctly from that description alone. A scanned purchase order and a table image sent the same way were also answered correctly: "Net 45" from the scan, and the load-testing owner from the table. The same chart also showed why descriptions matter: OCR on its own recovered only garbled labels and axis ticks, while the chart's meaning (which category is largest) is in the bar heights, which only a vision model can read. Each attachment records how its text was obtained (`text`, `tables`, `ocr`, `vision`, or why it was skipped). OCR text and descriptions are each labeled, so the LLM knows the first may contain recognition errors and the second is a model's interpretation.

## Media extension: transcripts and key frames

Audio and video attachments (up to 25 MB and 30 minutes) are processed at import time:

- **Speech** is transcribed with faster-whisper into lines with `[mm:ss]` timestamps.
- **Video key frames** are found by sampling one frame per second and keeping it when more than 1% of its pixels changed clearly since the last key frame. Each key frame is stored as an image with its timestamp, and gets OCR plus a vision description.
- **Answers point to the moment.** A transcript source links to the recording with `#t=<seconds>`, taken from the transcript line that best matches the question, so the browser starts playback there. A key-frame source links to the frame image.

Test recording: a 43-second video with four slides and spoken narration, built so some facts are only spoken (who presents the demo) and others only shown (the remaining budget). Key frames were found at exactly the four slide changes (00:00, 00:08, 00:24, 00:32). The slide-only fact "Budget remaining: $61,300 of $92,000" was read from the 00:24 frame. A question about the spoken-only fact was answered from the transcript, with a link that starts playback at the moment it is said.

On real Gmail, the video and a 10-second voice memo were sent with an email that mentions neither fact, and all three kinds of question were answered correctly:

- **Spoken only:** "Who will present the portal demo at the steering meeting?" was answered "Leo Park ... on January 19th" from the video's transcript, with a link that starts playback at 0:16, where it is said.
- **Shown only:** "How much budget is remaining?" was answered "$61,300" from the key frame at 0:24, with a link to that frame image.
- **Voice memo:** "When is the vendor call with Northgate?" was answered "Thursday at 3pm", with a link to 0:02 in the memo.

Whisper transcribed the synthesized narration correctly, including the names Leo Park and Northgate.

## Google Drive bonus

Drive files are imported through the same pipeline as attachments, after converting Google's formats (Docs to Word, Sheets to Excel, Slides to PDF, Drawings to PNG). It was tested against a simulated Drive containing one file of each Google format, an uploaded scanned PDF, a PowerPoint file, a folder and a Google Form:

- **Conversions.** The Doc's table kept its rows and columns; the Sheet's text included both of its sheets; the Drawing was described and read with OCR; and the scan was read with OCR. Folders and Forms were ignored. PowerPoint files were unsupported at first, so slide text and tables were added (`python-pptx`), since decks are common in Drive.
- **On real Google Drive**, three files were imported in one pass: a Word document converted to a Google Doc, an Excel file converted to a Google Sheet, and an uploaded PowerPoint deck. Three questions, each answerable from only one file, were answered correctly, with links that open the file in Google Docs, Sheets or Slides: a renewal date from the Sheet's second row ("June 30, 2027"), an owner from the table in the Doc ("Ana Silva"), and an approver and deadline from a table in the deck ("Priya Raman, by January 22"). A second sync re-imported nothing.
- **Sync behavior (simulated Drive).** First sync: all six files imported. Second sync with no changes: nothing imported. After one file was edited, exactly that file was re-imported. After one was deleted, it was removed from the index. Without the Drive permission, the account reported "sign in again to grant Drive access" while its Gmail sync kept working.

## Challenges and solutions

1. **List answers copied whole emails.** Asked for a one-line-per-email list, Mistral reproduced the full emails (599 tokens, 12.6 s). *Solution:* the model now returns only one-sentence summaries as schema-constrained JSON, and Python builds the list. The same question then took 2.9 s.
2. **Summaries missed the right conversations.** For "Summarize all conversations about the product launch", the reranker scored the real launch emails at 0.01–0.03, similar to unrelated ones. Meanwhile a budget email scored 0.78 because it literally mentions "product team" and "launch events". *Solution:* the reranker reads the short topic instead of the full sentence; summaries use a gentler cutoff and are expanded to whole conversations; and the prompt tells the model to skip unrelated sources.
3. **The planner invented filters.** It treated "LogiTrack" as a sender, which filtered out every relevant email. *Solution:* a sender is kept only if the question names it and an email actually comes from it; dates are kept only if the question mentions time; and an empty filtered search falls back to searching everything, with a note.
4. **Number mix-ups.** One answer said "a surplus of $20,000 due to logistics being $27,000 under plan". Checking the source showed that the *synthetic email itself* said this: Mistral introduced the inconsistency when generating the data, and the answer reported it faithfully. *Lesson:* checking that facts are present does not catch wrong relationships between them. Answers now also use temperature 0 and an instruction to copy numbers exactly.
5. **Brittle checks during data generation.** The generator retried a conversation three times because Mistral wrote "contract a backup supplier" rather than the exact phrase expected. *Solution:* shorter, essential fact phrases.
6. **Slow starts.** The embedding library contacted Hugging Face on every start, and Ollama unloaded Mistral after 5 idle minutes. *Solution:* `HF_HUB_OFFLINE=1`, which also proves the system runs offline; `OLLAMA_KEEP_ALIVE=30m`; and an interactive mode and web server that load the models once.
7. **Row-level security and vector indexes.** An HNSW index proposes candidates before row-level security filters them, which can leave one user with too few results. *Solution:* a wider search (`hnsw.ef_search = 200`) and pgvector's iterative index scan.
8. **Gmail sync timing.** Messages that arrive while a sync runs could be missed. *Solution:* take the history checkpoint before listing (duplicates are skipped by a unique constraint), and fall back to a full listing when the checkpoint expires.
9. **OCR lost a table column.** On a photographed table, Tesseract's layout analysis was confused by the grid lines and dropped the owner column entirely; no page-layout mode recovered it. *Solution:* erase long horizontal and vertical lines before OCR. When lines are found (meaning the image contains a table), read it as one block, row by row. The whole table then came back with every row intact, and ordinary scans are unaffected because they have no grid lines.
10. **Key frames: the first change measure missed slide changes.** Averaging the pixel difference over a whole frame found only one key frame in a four-slide video: the slides shared a white background and layout, so changed text barely moved the average. *Solution:* measure the share of pixels that changed clearly (by more than 40 of 255 levels). New text counts strongly, compression noise does not, and all four slide changes were found.
11. **The grid-line remover wiped out a slide.** It mistook a slide's solid coloured header band for table lines and erased the whole image before OCR. *Solution:* only erase *thin* runs of dark rows or columns (at most 8 pixels), as real table lines are. Solid blocks are left alone, and the table image and the scan still read correctly.
12. **A library version mismatch broke transcription.** faster-whisper's built-in audio decoder passes PyAV an option (`metadata_errors`) that newer PyAV versions removed, so every transcription failed. Worse, the first version of the media code skipped failed transcripts silently, which hid the cause. *Solutions:* failures are now recorded in each attachment's status and printed in the import report. Audio is decoded directly with PyAV into the 16 kHz samples Whisper expects, which avoids the broken function rather than pinning an old library version.
13. **Adding Drive access could have broken Gmail sync.** Stored Google sign-ins were granted Gmail access only. Had credential refreshes requested every configured scope, including the new Drive scope, Google would have refused them, and Gmail sync would have stopped for every existing account. *Solution:* refresh with exactly the scopes that were granted, and let Drive report its missing permission separately.
14. **A one-second clock difference blocked Google sign-in.** Google's ID token was issued one second "in the future" according to the laptop's clock (WSL's clock drifts, especially after sleep), so verification rejected it as "used too early". *Solution:* accept up to 30 seconds of clock difference when verifying the token, the usual practice, rather than requiring perfectly synchronized clocks.
15. **Environment issues on Windows and WSL.** The Ollama installer needed `zstd`; pasting multi-line `sudo` commands swallowed lines into the password prompt; and cron runs only while WSL is running. Each is documented in the setup instructions.

## Limitations

- **Small, synthetic evaluation set.** 18 questions over clean synthetic mail. Real mail is messier: newsletters, long threads, signatures and forwarded chains. Real Gmail was tested with a handful of messages.
- **Strict fact matching.** Correct but differently phrased answers can score lower.
- **7B model behavior.** It occasionally attaches numbers to the wrong thing, omits citations, or adds inferred details (it once added a year a document did not state).
- **Weak reranking for broad topics.** The small reranker does not understand vague references ("the product" meaning Atlas X2).
- **OCR and vision limits.** OCR handles printed scans and images of text and tables, but not handwriting, and its accuracy drops on low-resolution or heavily skewed scans. Vision descriptions can be vague or misread exact values from charts, so a description is an interpretation rather than a quote. Each image adds a few seconds to import, and on an 8 GB GPU the vision model and Mistral take turns in memory, so the first question after an import that described images is a cold start.
- **Context cap on summaries.** Summaries are limited to about 3,500 words of sources; very broad topics would need map-reduce summarization.
- **Media limits.** Whisper's `small` model can misspell names and struggles with heavy accents or noise. There is no speaker separation, so a transcript does not say who said what. Sampling one frame per second can miss very brief scenes, and videos are capped at 10 key frames, 30 minutes and 25 MB. The test narration was machine-synthesized, which is cleaner than real meeting audio.
- **Gmail gaps.** Deleted Gmail messages are not removed locally; sign-ins expire weekly in Google's Testing mode; and cron runs only while WSL is running.
- **Single-user-at-a-time web app.** It answers one question at a time, which is suitable for a local demo but not for many simultaneous users.

## Potential improvements and production considerations

- **Better models:** compare a stronger reranker (`BAAI/bge-reranker-base`) and other LLMs (Qwen2.5 7B, Llama 3.1 8B) with `scripts/evaluate.py`. Model names are settings, so no code changes are needed.
- **Richer content:** image embeddings (SigLIP) for visual similarity search; layout-aware table recognition for scanned tables (Docling); speaker separation for transcripts (who said what); a larger Whisper model for difficult audio.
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
