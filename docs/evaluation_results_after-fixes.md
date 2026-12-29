# Evaluation results: after-fixes

Run 2026-12-29 08:55 UTC. LLM `mistral`, embeddings `BAAI/bge-base-en-v1.5`, reranker `cross-encoder/ms-marco-MiniLM-L-6-v2`. 18 questions from `data/synthetic/answer_key.json`.

## Summary

| Metric | Result |
|---|---|
| Retrieval hit rate (an expected email was retrieved) | 94% |
| Retrieval recall (share of expected emails retrieved) | 91% |
| Answer fact score (share of expected facts in the answer) | 83% |
| Fully correct answers (all expected facts present) | 72% |
| Planner chose the right question type | 100% |
| Generation speed | 49 tokens/s |

## Accuracy by question type

| Type | Questions | Retrieval recall | Fact score |
|---|---|---|---|
| answer | 9 | 93% | 78% |
| list | 3 | 67% | 67% |
| latest | 3 | 100% | 100% |
| summarize | 3 | 100% | 100% |

## End-to-end latency per question (warm models)

| Stage | Median | 95th percentile | Mean |
|---|---|---|---|
| Planning (LLM) | 0.87 s | 1.08 s | 0.91 s |
| Retrieval | 0.07 s | 0.08 s | 0.06 s |
| Answer generation (LLM) | 1.33 s | 9.38 s | 2.61 s |
| Total | 2.45 s | 10.34 s | 3.58 s |

## Retrieval latency without the LLM

Each test question was searched 3 times.

| Stage | Median | 95th percentile |
|---|---|---|
| Semantic search (pgvector) | 30 ms | 35 ms |
| Keyword search (BM25) | 3 ms | 4 ms |
| Fusion and reranking | 39 ms | 46 ms |
| Total, including query embedding | 73 ms | 85 ms |

## Embedding throughput

640 stored chunks (about 99 words each) embedded in 3.01 s: **212 chunks/s**. Model load and warm-up: 18.0 s.

## Per question

| User | Question | Type (planned) | Recall | Facts found | Total |
|---|---|---|---|---|---|
| alice | What did Sarah say about the Q4 budget? | answer | 100% | 1/2 | 3.0 s |
| alice | Show me emails discussing the API integration project | list | 100% | 1/1 | 3.7 s |
| alice | What is the rate limit for the LogiTrack API? | answer | 100% | 1/1 | 2.1 s |
| alice | Summarize all conversations about the product launch | summarize | 100% | 3/3 | 10.5 s |
| alice | When did I last hear from the marketing team? | latest | 100% | 1/1 | 2.6 s |
| alice | What is Project Falcon? | answer | 100% | 1/2 | 2.1 s |
| bob | What did Sarah say about the Q4 budget? | answer | 100% | 1/2 | 2.5 s |
| bob | Show me emails discussing the API integration project | list | 0% | 0/1 | 0.9 s |
| bob | What is the rate limit for the Payflow API? | answer | 33% | 1/1 | 1.7 s |
| bob | Summarize all conversations about the product launch | summarize | 100% | 3/3 | 10.3 s |
| bob | When did I last hear from the marketing team? | latest | 100% | 1/1 | 2.5 s |
| bob | What is Project Nightjar? | answer | 100% | 1/2 | 2.4 s |
| carol | What did Sarah say about the Q4 budget? | answer | 100% | 2/2 | 3.7 s |
| carol | Show me emails discussing the API integration project | list | 100% | 1/1 | 3.7 s |
| carol | What is the rate limit for the FreshRoute API? | answer | 100% | 1/1 | 1.9 s |
| carol | Summarize all conversations about the product launch | summarize | 100% | 3/3 | 6.6 s |
| carol | When did I last hear from the marketing team? | latest | 100% | 1/1 | 2.3 s |
| carol | What is Project Heron? | answer | 100% | 2/2 | 2.0 s |

## Answers with missing facts

**alice: What did Sarah say about the Q4 budget?** (missing: $10,000)

> Sarah said that the draft Q4 budget for the product team is $240,000, but the launch events are running 12% over the allocated budget. She asked Alice to find $15,000 in cuts by Friday to help them stay within their budget. After the proposed budget adjustments, the final Q4 budget stands at $224,000, which has been approved by the CFO.

**alice: What is Project Falcon?** (missing: $1.2M)

> Project Falcon is a confidential project that involves Northwind Robotics planning to acquire a drone startup called SkyPerch, as stated in the email from Daniel Brooks on November 25, 2026.

**bob: What did Sarah say about the Q4 budget?** (missing: $90,000)

> Sarah approved a revised Q4 engineering budget of $1.71M, which is a reduction from the initial budget of $1.8M. This reduction was made to address an initial 20% overspend on cloud costs. [1]

**bob: Show me emails discussing the API integration project** (missing: Payflow)

> I could not find any emails related to that question.

**bob: What is Project Nightjar?** (missing: $350,000)

> Project Nightjar is a significant initiative that involves relocating all of the servers from the Dallas data center to Frankfurt, with the aim of serving EU customers more efficiently. The timeline for this project is set for completion by March 2027. [1]

