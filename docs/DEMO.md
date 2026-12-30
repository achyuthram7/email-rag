# Demo script

These steps set up the environment, load the sample emails, run the example queries, and show that users cannot reach each other's data. Run every command from the project folder with the virtual environment active (`source .venv/bin/activate`).

## 1. Set up the environment

You need Docker, Python 3.12, Ollama and Tesseract OCR. An NVIDIA GPU with 8 GB of memory is recommended; a CPU works, but slowly.

```bash
cp .env.example .env           # then set POSTGRES_PASSWORD and APP_DB_PASSWORD to your own values
docker compose up -d           # Postgres 17 with pgvector; tables and security policies are created automatically
docker compose ps              # wait until the database shows "healthy"

python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
sudo apt install -y tesseract-ocr

ollama pull mistral            # the answering model, about 4.4 GB
ollama pull qwen2.5vl:7b       # optional: describes images and charts, about 6 GB
HF_HUB_OFFLINE=0 python -c "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu')"   # optional: speech model
```

The embedding model and reranker download on first use. After that, add `HF_HUB_OFFLINE=1` to `.env` to run fully offline.

These Ollama settings let Mistral share the GPU with the other models and keep it loaded between questions:

```bash
sudo mkdir -p /etc/systemd/system/ollama.service.d
sudo tee /etc/systemd/system/ollama.service.d/override.conf > /dev/null << 'EOF'
[Service]
Environment="OLLAMA_FLASH_ATTENTION=1"
Environment="OLLAMA_KV_CACHE_TYPE=q8_0"
Environment="OLLAMA_MAX_LOADED_MODELS=1"
Environment="OLLAMA_KEEP_ALIVE=30m"
EOF
sudo systemctl daemon-reload && sudo systemctl restart ollama
```

## 2. Load the sample emails

The synthetic data has three users at three companies, Alice, Bob and Carol, with 28 emails each, including PDF, Word and Excel attachments.

```bash
python -m emailrag.ingest --user alice data/synthetic/alice.mbox
python -m emailrag.ingest --user bob data/synthetic/bob.mbox
python -m emailrag.ingest --user carol data/synthetic/carol.mbox
```

Each import prints how long parsing, embedding and saving took. Running an import again stores nothing new.

## 3. Run the example queries

The guided demo loads the models once and pauses between steps:

```bash
python scripts/demo.py
```

To ask the questions yourself:

```bash
python -m emailrag.ask --user alice "What did Sarah say about the Q4 budget?"
python -m emailrag.ask --user alice "Show me emails discussing the API integration project"
python -m emailrag.ask --user alice "When did I last hear from the marketing team?"
python -m emailrag.ask --user alice "Summarize all conversations about the product launch"
python -m emailrag.ask --user alice "What is the rate limit for the LogiTrack API?"
```

The last question can only be answered from a PDF attachment. Add `--debug` to see the search plan and each source's relevance score. Leave out the question to ask several in a row, which loads the models only once. Every answer lists its sources with links; open one with `python -m emailrag.show --user alice <number at the end of the link>`.

## 4. Switch users and show isolation

Ask the same question as Bob. He gets his own Sarah and his own budget:

```bash
python -m emailrag.ask --user bob "What did Sarah say about the Q4 budget?"
```

Bob cannot reach Alice's data, either by searching or by opening her email directly:

```bash
python -m emailrag.ask --user bob "What is Project Falcon?"   # Alice's secret project: "I could not find any emails..."
python -m emailrag.show --user bob 13                         # use a number from one of Alice's source links: "not found for user bob"
```

The automated test checks every pair of users, in the database and in search:

```bash
python scripts/test_isolation.py
```

It ends with a table showing that each user finds only their own secret project, and saves the results to `data/metrics/isolation_results.json`.

## 5. Web interface

```bash
python -m emailrag.users set-password alice      # repeat for bob and carol
uvicorn emailrag.web:app --port 8000
```

Open http://localhost:8000, log in as Alice and ask a question. Click a source to open the original email or attachment. Then log out, log in as Bob, and open the same email's address: the server answers 404.

## 6. Gmail and Google Drive (optional)

This needs a Google Cloud project with the Gmail and Drive APIs enabled, its `client_secret.json` in the project folder, and a `TOKEN_ENCRYPTION_KEY` in `.env` (see the README).

1. On the login page, click "Sign in with Google". The first sync of Gmail and Drive starts by itself, and the page shows its progress.
2. Send the account a new email, or add a file to its Drive, then sync:

   ```bash
   python -m emailrag.gmail_sync --all
   python -m emailrag.drive_sync --all
   ```

3. To sync both every 10 minutes:

   ```bash
   (crontab -l 2>/dev/null; echo "*/10 * * * * $HOME/email-rag/scripts/sync.sh") | crontab -
   ```

Answers from Gmail link to the message in Gmail, and answers from Drive open the file in Google Docs, Sheets or Slides. Recordings link to the moment where the answer is spoken.

## 7. Evaluation

```bash
python scripts/evaluate.py --tag final
```

This runs the 18 questions in `data/synthetic/answer_key.json` and measures retrieval recall, answer accuracy, planner accuracy, time per stage and embedding speed. It writes the report to `docs/evaluation_results_final.md`.
