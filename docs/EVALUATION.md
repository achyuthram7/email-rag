# Evaluation report

## Test setup

- Hardware: ASUS ROG Zephyrus M16 with an Intel Core i9, 16 GB of RAM and an NVIDIA RTX 4070 Laptop GPU (8 GB), on AC power in performance mode.
- Software: Windows 11 with WSL2 (Ubuntu 24.04), Ollama, and Postgres 17 with pgvector in Docker.
- Models: Mistral 7B Instruct at Q4_K_M quantization (8192-token context), BAAI/bge-base-en-v1.5 for embeddings, and cross-encoder/ms-marco-MiniLM-L-6-v2 for reranking. The extensions add Qwen2.5-VL 7B, faster-whisper and Tesseract.
- Data: three synthetic mailboxes with 28 emails each and 9 attachments in total, plus real Gmail and Google Drive test accounts.

## Method

The synthetic emails were generated from written scenarios (`scripts/scenarios.py`), so the correct answers were known before any question was asked. The answer key holds 18 questions, six per user: the assignment's four example queries, one question that only a PDF attachment can answer, and one about the user's secret project. `scripts/evaluate.py` runs each question through the full pipeline and measures:

- Retrieval hit rate and recall: whether the expected emails appear among the sources. For "What did X say" questions, only X's own emails count as expected.
- Fact score: the share of the answer key's facts (amounts, dates, names) that appear in the answer. The match is exact, so a correct answer worded differently can lose points, but an absent fact never earns any.
- Planner accuracy: whether the planner chose the right type of question.
- Time per stage with the models loaded, retrieval time without the LLM, and embedding speed on 640 stored chunks.

## Results

The 18 questions were run before and after the fixes described below. The full reports are [evaluation_results_baseline.md](evaluation_results_baseline.md) and [evaluation_results_final.md](evaluation_results_final.md).

| Metric | Baseline | Final |
|---|---|---|
| Retrieval hit rate | 94% | 100% |
| Retrieval recall | 91% | 96% |
| Fact score | 86% | 92% |
| Fully correct answers | 78% (14 of 18) | 83% (15 of 18) |
| Planner accuracy | 100% | 100% |
| Time per question, median | 2.3 s | 3.0 s |

| Question type (final run) | Questions | Retrieval recall | Fact score |
|---|---|---|---|
| Specific answer | 9 | 93% | 83% |
| List ("Show me emails...") | 3 | 100% | 100% |
| Latest ("When did I last hear from...") | 3 | 100% | 100% |
| Summary ("Summarize all conversations...") | 3 | 100% | 100% |

![Accuracy, baseline and final](images/accuracy.png)

*Figure 1. The same 18 questions in the baseline and final runs. The final run adds the list-question fallback and the attachment extensions.*

### What the misses show

Three answers in the final run were correct but left out one detail. Alice's budget answer gave the requested $15,000 cut and the final $224,000, but not the $10,000 actually cut. Her Project Falcon answer named SkyPerch but not the $1.2M. Bob's budget answer said the budget went "from $1.8M to $1.71M", which is the expected $90,000 saving, written another way. None of the three states anything false.

The baseline also had one real retrieval failure. For Bob, "Show me emails discussing the API integration project" found nothing. His emails describe a Payflow API migration, and the small reranker scored them below the relevance cutoff, so every candidate was dropped. The first fix, a gentler cutoff for list questions, did not help: the second run still found nothing. The second fix worked. When a list or summary question finds nothing above the cutoff, it now falls back to the closest matches from semantic and keyword search, and Mistral decides which are relevant. In the final run the reranker again rejected every candidate, the fallback supplied eight, and Mistral listed exactly the three Payflow emails. Specific questions keep the strict cutoff, so a question about something absent still gets "not found". Bob's rate-limit question shows the same vocabulary gap: the answer was right, but it came from the PDF alone (33% recall).

Results vary a little between runs. A run made after re-importing every mailbox scored 83% on facts, against 86% before, because one answer left out a detail once the order of sources changed. With 18 questions, one missing fact moves the fact score by about 3 points, so differences of that size are noise.

## Performance

| Measurement | Result |
|---|---|
| Embedding speed on the GPU (640 chunks of about 99 words) | 215 chunks/s |
| Retrieval without the LLM, median (95th percentile) | 74 ms (86 ms): semantic 31 ms, BM25 3 ms, fusion and reranking 39 ms |
| Answer generation speed | 48 tokens/s on average (45–53 observed) |
| Answer generation time, median (95th percentile) | 1.3 s (7.9 s); summaries produce about 350 tokens and take 6–9 s |
| Time per question, median (95th percentile) | 2.3 s (8.8 s): planning 0.84 s, retrieval 0.07 s, generation 1.3 s |
| First question after an idle period | 27–44 s, while Mistral loads into GPU memory |
| Loading the embedding model and reranker | 12–24 s in offline mode (15–32 s before) |
| Importing one 28-email mailbox (31 chunks) | parsing 0.3 s, embedding 0.4 s, saving 0.4 s |
| Gmail sync with nothing new | 0.6 s |
| Generating the synthetic data (84 emails with Mistral) | 5.1 minutes |
| OCR | under 1 s per page |
| Re-importing the Gmail test account with every extension (8 emails: 2 recordings, 4 key frames, 6 images, 7 OCR'd attachments) | 168 s, of which 141 s was media processing |

![Time per stage](images/latency.png)

*Figure 2. Median time per stage with the models loaded. The median total, 2.3 s, also includes small overheads. Summaries take 6–9 s because they generate about 350 tokens.*

The final run measured embedding speed at 149 chunks/s instead of 215. The vision model was still in GPU memory during that benchmark, so 215 is the representative figure. The gap shows what sharing one 8 GB GPU between an LLM, a vision model and an embedding model costs.

## Multi-user isolation

`scripts/test_isolation.py` passed every check in every run: 29 of 29 for the three synthetic users, and 56 of 56 after a real Gmail account was connected and checks for stored attachment files were added. It checks that:

- with no user identified, no rows are visible;
- each user sees exactly their own emails;
- no user can open another user's emails or attachment files by ID;
- writes into another user's account are blocked by the database;
- a search for each user's secret project finds it only for its owner, even among the raw candidates before reranking.

As a negative control, the test was run once with row-level security switched off, and every check failed. This shows the test detects leaks. In the web interface, opening another user's email or file returns 404.

## Attachments, images and recordings

Attachments are kept as original files, and answers link to them. On a test scan with noise, blur and a slight tilt, OCR read every fact correctly: the purchase order number, amount, payment terms, signatory and date. On an image of a table, every row came back intact once the grid lines were erased.

Images are described by Qwen2.5-VL when they are imported. A bar chart with no numbers on its bars was described correctly, with close estimates for every category. OCR alone recovered only garbled labels from the same chart, because the chart's meaning is in the bar heights.

Recordings are transcribed with timestamps, and videos are split into key frames. A 43-second test video with four slides and spoken narration produced key frames at exactly the four slide changes (0:00, 0:08, 0:24 and 0:32). Some facts were only spoken and others only shown.

All three kinds of content were tested on real Gmail, attached to emails that did not mention the facts:

- "What are the payment terms on purchase order PO-7731?" was answered "Net 45" from the scan.
- "Which category takes the largest share of the budget?" was answered "Development" from the chart's description.
- "Who will present the portal demo at the steering meeting?" was answered "Leo Park" from the video's transcript, with a link that starts playback at 0:16, where it is said.
- "How much budget is remaining?" was answered "$61,300" from the key frame at 0:24.
- "When is the vendor call with Northgate?" was answered "Thursday at 3pm" from a voice memo.

Whisper transcribed the synthesized narration correctly, including the names.

## Google Drive bonus

Drive files go through the same pipeline after Google's formats are converted: Docs to Word, Sheets to Excel, Slides to PDF and Drawings to PNG. On a real Drive, a Google Doc, a Google Sheet and an uploaded PowerPoint deck were imported in one pass. Three questions, each answerable from one file only, were answered correctly, with links that open the file in Google Docs, Sheets or Slides: a renewal date from the Sheet, an owner from a table in the Doc, and an approver and deadline from a table in the deck.

Sync behavior was tested against a simulated Drive. The first sync imported all six files. A second sync with no changes imported nothing. After one file was edited, only that file was re-imported, and a deleted file was removed from the index. An account without the Drive permission reported "sign in again to grant Drive access" while its Gmail sync kept working.

## Challenges and solutions

1. List answers copied whole emails. Asked for one line per email, Mistral reproduced each email in full (599 tokens, 12.6 s). Fix: the model now returns one-sentence summaries as JSON, and Python builds the list. The same question then took 2.9 s.
2. Summaries missed the right conversations. For "Summarize all conversations about the product launch", the reranker scored the real launch emails at 0.01–0.03, while a budget email scored 0.78 because it contains "product team" and "launch events". Fix: the reranker reads the short topic instead of the whole sentence, summaries use a gentler cutoff and pull in whole conversations, and the prompt tells Mistral to skip unrelated sources.
3. The planner invented filters. It treated "LogiTrack" as a sender, which filtered out every relevant email. Fix: a sender must be named in the question and exist in the mailbox, dates need a time period in the question, and a search that filters everything out runs again without filters.
4. An answer mixed up numbers. It said "a surplus of $20,000 due to logistics being $27,000 under plan". The synthetic email itself said this: Mistral introduced the error while generating the data, and the answer reported it faithfully. Checking that facts are present does not catch wrong relationships between them. Answers now also use temperature 0 and an instruction to copy numbers exactly.
5. Data generation rejected good emails. The generator retried a conversation three times because Mistral wrote "contract a backup supplier" instead of the exact phrase expected. Fix: shorter fact phrases.
6. Every start was slow. The embedding library contacted Hugging Face on each start, and Ollama unloaded Mistral after 5 idle minutes. Fix: offline mode (`HF_HUB_OFFLINE=1`), which also proves the system runs without the internet, a 30-minute keep-alive, and an interactive mode and web server that load the models once.
7. Row-level security could starve vector search. The HNSW index proposes candidates before row-level security filters them, which can leave one user with too few results. Fix: a wider index search (`hnsw.ef_search = 200`) and pgvector's iterative scan.
8. Gmail sync could miss mail that arrived mid-sync. Fix: the checkpoint is taken before listing, a unique constraint skips duplicates, and an expired checkpoint falls back to a full listing.
9. OCR dropped a table column. Tesseract's layout analysis was confused by grid lines and lost the owner column; no layout mode recovered it. Fix: erase long thin lines before OCR, and read images that contained them row by row.
10. Key-frame detection missed slide changes. Averaging pixel differences over a whole frame found one key frame in a four-slide video, because the slides shared a white background. Fix: count the share of pixels that changed clearly, so new text counts and compression noise does not.
11. The grid-line remover erased a slide. It took a slide's solid header band for table lines and blanked the whole image. Fix: only erase runs of at most 8 pixels, as real table lines are.
12. A library mismatch broke transcription. faster-whisper's audio decoder passes PyAV an option that newer PyAV versions removed, and the first version of the media code skipped failed transcripts without saying why. Fix: failures are recorded and reported, and audio is decoded directly with PyAV.
13. Adding Drive access could have broken Gmail sync. Existing sign-ins had Gmail access only, and requesting the new Drive scope during a token refresh would have made Google refuse it. Fix: credentials refresh with exactly the permissions the user granted.
14. A one-second clock difference blocked Google sign-in. WSL's clock ran a second behind Google's, so the sign-in token looked like it came from the future. Fix: accept up to 30 seconds of clock difference, the usual practice.
15. Windows and WSL caused setup problems. The Ollama installer needed `zstd`, pasted `sudo` commands lost lines to the password prompt, and cron runs only while WSL runs. The setup instructions cover each one.

## Limitations

- The evaluation set is small: 18 questions over clean synthetic mail. Real mail has newsletters, long threads, signatures and forwarded chains. Real Gmail and Drive were tested with a handful of messages and files.
- Exact fact matching marks down correct answers that use different wording.
- Mistral 7B sometimes attaches a number to the wrong thing, leaves out citations, or adds a detail the source does not state, such as a year.
- The small reranker struggles with broad topics and vague references, such as "the product" meaning Atlas X2.
- OCR does not read handwriting and gets worse on low-resolution or tilted scans. Vision descriptions can misjudge exact chart values.
- Whisper's small model can misspell names and struggles with heavy accents or noise, and transcripts do not say who is speaking. Videos are capped at 10 key frames, 30 minutes and 25 MB.
- Summaries can use up to about 3,500 words of sources, which is not enough for very broad topics.
- Emails deleted in Gmail stay in the index. In Google's Testing mode, sign-ins expire after 7 days. Cron runs only while WSL runs.
- The web interface answers one question at a time, which suits a local demo but not many users at once.
- The command-line tools accept any `--user` value. They are operator tools for someone who already has access to the machine and its database; user authentication applies to the web interface. In production, those tools would be limited to administrators.

## Improvements and production considerations

- Compare a stronger reranker (BAAI/bge-reranker-base) and other LLMs (Qwen2.5 7B, Llama 3.1 8B) with `scripts/evaluate.py`. Model names are settings, so no code changes are needed.
- Add image embeddings (SigLIP) for visual search, layout-aware table recognition for scans (Docling), speaker labels in transcripts, and a larger Whisper model for difficult audio.
- Summarize large topics in stages (map-reduce), and let the LLM expand vague queries before searching.
- For more users: a vLLM server for concurrent questions, a job queue for syncing, Gmail push notifications instead of polling, connection pooling, and a BM25 index inside the database.
- Before a public release: Google's app verification and security assessment, a secrets manager instead of `.env`, HTTPS, audit logging, deleting emails that were deleted in Gmail, and automated tests against prompt injection.
