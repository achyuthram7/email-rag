# Demo script

Step-by-step commands to set up the environment, ingest the sample emails, run the example queries, and demonstrate user switching and isolation. Run everything from the project folder with the virtual environment active (`source .venv/bin/activate`).

## 1. Set up the environment

```bash
cp .env.example .env            # set POSTGRES_PASSWORD and APP_DB_PASSWORD to your own values
docker compose up -d            # Postgres 17 + pgvector; the schema and security policies are created automatically
docker compose ps               # wait for "healthy"

python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
ollama pull mistral
```

### Ollama settings

These let Mistral share the GPU with the embedding models and stay loaded between questions:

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

## 2. Ingest the sample emails

Three synthetic users (Alice, Bob and Carol, at three different companies), each with 28 emails including PDF, Word and Excel attachments. The data was generated locally with Mistral by `scripts/generate_synthetic.py`.

```bash
python -m emailrag.ingest --user alice data/synthetic/alice.mbox
python -m emailrag.ingest --user bob data/synthetic/bob.mbox
python -m emailrag.ingest --user carol data/synthetic/carol.mbox
```

Each run prints its timings: parsing, embedding (chunks per second) and database writes. Running a command again stores nothing new: `0 new emails stored, 28 already stored`.

## 3. Run the example queries and switch users

The guided demo loads the models once, asks the four example queries as Alice, asks the same question as Bob, and tests isolation:

```bash
python scripts/demo.py
```

Or ask questions yourself:

```bash
python -m emailrag.ask --user alice "What did Sarah say about the Q4 budget?"
python -m emailrag.ask --user alice "Show me emails discussing the API integration project"
python -m emailrag.ask --user alice "When did I last hear from the marketing team?"
python -m emailrag.ask --user alice "Summarize all conversations about the product launch"
python -m emailrag.ask --user alice "What is the rate limit for the LogiTrack API?"   # answered from a PDF attachment

python -m emailrag.ask --user bob "What did Sarah say about the Q4 budget?"         # switching users: Bob's own Sarah
```

Add `--debug` to see the search plan and every retrieved source with its relevance score. Each answer cites numbered sources with links. Open one with `python -m emailrag.show --user alice <number at the end of the link>`.

## 4. Demonstrate isolation

```bash
python -m emailrag.ask --user bob "What is Project Falcon?"     # Alice's secret: "I could not find any emails..."
python -m emailrag.show --user bob 13                           # one of Alice's emails: "not found for user bob"
python scripts/test_isolation.py                                # every pair of users, database and search level
```

The isolation test ends with a table showing that each user finds only their own secret project, and a count of passed checks. Results are saved to `data/metrics/isolation_results.json`.

## 5. Web interface

```bash
python -m emailrag.users set-password alice      # repeat for bob and carol
uvicorn emailrag.web:app --port 8000
```

Open http://localhost:8000, log in as Alice, ask a question, and click a source to open the email. Log out, log in as Bob, and open the same email address (for example `/emails/13`): the server answers **404 Not Found**.

## 6. Gmail (optional)

With `client_secret.json` and `TOKEN_ENCRYPTION_KEY` in place (see the README):

1. Click **Sign in with Google** on the login page. The first sync starts automatically, and its status appears on the page.
2. Send the account a new email, then run `python -m emailrag.gmail_sync --all`. It reports `Mode: incremental` and `1 new emails stored`.
3. Ask about an attachment's content to show attachment search on real Gmail data.
4. Automatic sync every 10 minutes:

```bash
(crontab -l 2>/dev/null; echo "*/10 * * * * $HOME/email-rag/scripts/sync.sh") | crontab -
tail -f logs/sync.log
```

## 7. Evaluation

```bash
python scripts/evaluate.py
```

This runs the 18 answer-key questions for all three users. It measures retrieval recall, answer accuracy, planner accuracy, latency per stage, and embedding throughput, and writes `docs/evaluation_results_baseline.md`.
