# Evaluation results: final

Run 2026-12-29 09:16 UTC. LLM `mistral`, embeddings `BAAI/bge-base-en-v1.5`, reranker `cross-encoder/ms-marco-MiniLM-L-6-v2`. 18 questions from `data/synthetic/answer_key.json`.

## Summary

| Metric | Result |
|---|---|
| Retrieval hit rate (an expected email was retrieved) | 100% |
| Retrieval recall (share of expected emails retrieved) | 96% |
| Answer fact score (share of expected facts in the answer) | 92% |
| Fully correct answers (all expected facts present) | 83% |
| Planner chose the right question type | 100% |
| Generation speed | 48 tokens/s |

## Accuracy by question type

| Type | Questions | Retrieval recall | Fact score |
|---|---|---|---|
| answer | 9 | 93% | 83% |
| list | 3 | 100% | 100% |
| latest | 3 | 100% | 100% |
| summarize | 3 | 100% | 100% |

## End-to-end latency per question (warm models)

| Stage | Median | 95th percentile | Mean |
|---|---|---|---|
| Planning (LLM) | 0.94 s | 1.72 s | 1.21 s |
| Retrieval | 0.08 s | 0.10 s | 0.07 s |
| Answer generation (LLM) | 1.42 s | 8.55 s | 2.62 s |
| Total | 2.96 s | 9.45 s | 3.90 s |

## Retrieval latency without the LLM

Each test question was searched 3 times.

| Stage | Median | 95th percentile |
|---|---|---|
| Semantic search (pgvector) | 32 ms | 45 ms |
| Keyword search (BM25) | 3 ms | 4 ms |
| Fusion and reranking | 41 ms | 50 ms |
| Total, including query embedding | 76 ms | 89 ms |

## Embedding throughput

640 stored chunks (about 99 words each) embedded in 4.28 s: **149 chunks/s**. Model load and warm-up: 41.8 s.

## Per question

| User | Question | Type (planned) | Recall | Facts found | Total |
|---|---|---|---|---|---|
| alice | What did Sarah say about the Q4 budget? | answer | 100% | 1/2 | 3.1 s |
| alice | Show me emails discussing the API integration project | list | 100% | 1/1 | 3.6 s |
| alice | What is the rate limit for the LogiTrack API? | answer | 100% | 1/1 | 1.9 s |
| alice | Summarize all conversations about the product launch | summarize | 100% | 3/3 | 9.9 s |
| alice | When did I last hear from the marketing team? | latest | 100% | 1/1 | 5.3 s |
| alice | What is Project Falcon? | answer | 100% | 1/2 | 2.3 s |
| bob | What did Sarah say about the Q4 budget? | answer | 100% | 1/2 | 2.4 s |
| bob | Show me emails discussing the API integration project | list | 100% | 1/1 | 4.2 s |
| bob | What is the rate limit for the Payflow API? | answer | 33% | 1/1 | 2.3 s |
| bob | Summarize all conversations about the product launch | summarize | 100% | 3/3 | 9.5 s |
| bob | When did I last hear from the marketing team? | latest | 100% | 1/1 | 3.0 s |
| bob | What is Project Nightjar? | answer | 100% | 2/2 | 2.7 s |
| carol | What did Sarah say about the Q4 budget? | answer | 100% | 2/2 | 3.3 s |
| carol | Show me emails discussing the API integration project | list | 100% | 1/1 | 3.4 s |
| carol | What is the rate limit for the FreshRoute API? | answer | 100% | 1/1 | 1.9 s |
| carol | Summarize all conversations about the product launch | summarize | 100% | 3/3 | 6.6 s |
| carol | When did I last hear from the marketing team? | latest | 100% | 1/1 | 2.7 s |
| carol | What is Project Heron? | answer | 100% | 2/2 | 2.3 s |

## Answers with missing facts

**alice: What did Sarah say about the Q4 budget?** (missing: $10,000)

> Sarah said that the draft Q4 budget for the product team was $240,000, but it was running 12% over the allocated budget for launch events. She asked Alice to find $15,000 in cuts by Friday to help them stay within their budget. After the proposed budget adjustments, the final Q4 budget stood at $224,000, which was approved by the CFO.

**alice: What is Project Falcon?** (missing: $1.2M)

> Project Falcon is a confidential project that involves Northwind Robotics planning to acquire a drone startup called SkyPerch, as stated in the email from Daniel Brooks on November 25, 2026.

**bob: What did Sarah say about the Q4 budget?** (missing: $90,000)

> Sarah approved a revised Q4 engineering budget of $1.71M, which is a reduction from the initial budget of $1.8M. This reduction was made to address an initial 20% overspend on cloud costs. [1]

