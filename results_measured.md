# Results (measured)

Written by `harness/records.py`. Each table names its source file.

## Time per build stage
Source: `ledger/<product>.jsonl` (one line per graph step).

| Stage | Runs | Median s | Max s |
|---|---|---|---|
| (no build steps recorded for these runs) | | | |

## Model calls by stage and model (all runs, tests included)
Source: `var/ledger/llm_calls.jsonl` (one line per attempt). Cost: the free tiers were used, so money cost is $0; tokens are given for planning paid use.

| Stage | Model | Attempts | OK | Tokens in | Tokens out | Total s |
|---|---|---|---|---|---|---|
| app | gemini:gemini-3.1-flash-lite | 559 | 488 | 1061358 | 205760 | 2374 |
| discovery | groq:openai/gpt-oss-120b | 230 | 109 | 167285 | 54583 | 243 |
| discovery | gemini:gemini-3.1-flash-lite | 208 | 173 | 636127 | 71632 | 1271 |
| app | groq:openai/gpt-oss-20b | 137 | 47 | 34720 | 5672 | 68 |
| app | groq:openai/gpt-oss-120b | 117 | 14 | 25066 | 4957 | 60 |
| discovery | gemini:gemini-3.5-flash-lite | 85 | 52 | 61528 | 18980 | 320 |
| app | gemini:gemini-3.5-flash-lite | 56 | 52 | 31405 | 4752 | 266 |
| discovery | groq:openai/gpt-oss-20b | 45 | 31 | 47246 | 21596 | 86 |
| change | gemini:gemini-3.1-flash-lite | 28 | 27 | 11777 | 3346 | 147 |
| model-speed-test | gemini:gemini-3.6-flash | 8 | 1 | 82 | 13 | 134 |
| discovery | groq2:openai/gpt-oss-120b | 8 | 0 | 0 | 0 | 2 |
| discovery | groq3:openai/gpt-oss-120b | 8 | 0 | 0 | 0 | 2 |
| discovery | groq4:openai/gpt-oss-120b | 8 | 0 | 0 | 0 | 2 |
| discovery | groq5:openai/gpt-oss-120b | 8 | 0 | 0 | 0 | 2 |
| discovery | groq:qwen/qwen3.8-27b | 7 | 4 | 18621 | 1270 | 7 |
| selftest | groq:openai/gpt-oss-120b | 5 | 4 | 516 | 312 | 4 |
| model-speed-test | gemini:gemini-3.5-flash | 4 | 1 | 82 | 10 | 174 |
| selftest-gemini | gemini:gemini-3.8-flash | 3 | 2 | 17 | 9 | 108 |
| model-speed-test | gemini:gemini-3.1-flash-lite | 3 | 3 | 252 | 59 | 9 |
| app | groq2:openai/gpt-oss-120b | 3 | 0 | 0 | 0 | 1 |
| app | groq3:openai/gpt-oss-120b | 3 | 0 | 0 | 0 | 1 |
| app | groq4:openai/gpt-oss-120b | 3 | 0 | 0 | 0 | 1 |
| discovery | groq2:qwen/qwen3.8-27b | 3 | 0 | 0 | 0 | 1 |
| discovery | groq3:qwen/qwen3.8-27b | 3 | 0 | 0 | 0 | 1 |
| discovery | groq4:qwen/qwen3.8-27b | 3 | 0 | 0 | 0 | 1 |
| discovery | groq5:qwen/qwen3.8-27b | 3 | 0 | 0 | 0 | 1 |
| probe | gemini:gemini-3.1-flash-lite | 3 | 3 | 30 | 15 | 47 |
| discovery | groq6:openai/gpt-oss-120b | 3 | 0 | 0 | 0 | 1 |
| examiner | groq:qwen/qwen3.8-27b | 3 | 2 | 1227 | 4738 | 9 |
| selftest-gemini | gemini:gemini-3.5-flash-lite | 2 | 2 | 17 | 9 | 8 |
| change | groq:openai/gpt-oss-120b | 2 | 1 | 460 | 192 | 2 |
| app | groq5:openai/gpt-oss-120b | 2 | 0 | 0 | 0 | 1 |
| quota | groq:openai/gpt-oss-120b | 2 | 1 | 103 | 91 | 2 |
| selftest | gemini:gemini-2.5-flash | 1 | 0 | 0 | 0 | 1 |
| selftest | groq:qwen/qwen3.8-27b | 1 | 1 | 20 | 5 | 0 |
| selftest | gemini:gemini-3.5-flash-lite | 1 | 1 | 9 | 4 | 2 |
| model-speed-test | gemini:gemini-3.7-flash | 1 | 0 | 0 | 0 | 60 |
| model-speed-test | gemini:gemini-3.5-flash-lite | 1 | 1 | 82 | 13 | 5 |
| quota | gemini:gemini-3.1-flash-lite | 1 | 1 | 9 | 9 | 2 |
| quota | gemini:gemini-3.5-flash-lite | 1 | 1 | 9 | 5 | 2 |
| quota | groq:qwen/qwen3.8-27b | 1 | 1 | 20 | 6 | 1 |
| quota | groq:openai/gpt-oss-20b | 1 | 1 | 103 | 39 | 1 |
| discovery | groq2:openai/gpt-oss-20b | 1 | 0 | 0 | 0 | 0 |
| discovery | groq3:openai/gpt-oss-20b | 1 | 0 | 0 | 0 | 0 |
| discovery | groq4:openai/gpt-oss-20b | 1 | 0 | 0 | 0 | 0 |
| discovery | groq5:openai/gpt-oss-20b | 1 | 0 | 0 | 0 | 0 |
| key-check | gemini:gemini-3.5-flash-lite | 1 | 1 | 7 | 1 | 2 |
| test | groq:openai/gpt-oss-120b | 1 | 0 | 0 | 0 | 1 |
| test | groq2:openai/gpt-oss-120b | 1 | 0 | 0 | 0 | 0 |
| test | groq3:openai/gpt-oss-120b | 1 | 1 | 6733 | 3724 | 9 |
| change | groq2:openai/gpt-oss-120b | 1 | 0 | 0 | 0 | 0 |
| change | groq3:openai/gpt-oss-120b | 1 | 0 | 0 | 0 | 0 |
| change | groq4:openai/gpt-oss-120b | 1 | 0 | 0 | 0 | 0 |
| change | groq5:openai/gpt-oss-120b | 1 | 0 | 0 | 0 | 0 |
| probe | groq:openai/gpt-oss-120b | 1 | 0 | 0 | 0 | 0 |
| probe | groq2:openai/gpt-oss-120b | 1 | 0 | 0 | 0 | 0 |
| probe | groq3:openai/gpt-oss-120b | 1 | 0 | 0 | 0 | 0 |
| probe | groq4:openai/gpt-oss-120b | 1 | 0 | 0 | 0 | 0 |
| probe | groq5:openai/gpt-oss-120b | 1 | 0 | 0 | 0 | 0 |

## Deliveries per product
Source: var/harness.db, table deliveries (answered_at - received_at).

| Product | Deliveries | Median s | Max s | Repeats seen | Versions serving |
|---|---|---|---|---|---|
| halden-trail-rder-1 | 27 | 9.7 | 31.3 | 0 | v1, v2 |
| contract-check-shop-rder-1 | 3 | 10.0 | 11.2 | 1 | v1, v2 |
| halden-trail-82372b | 47 | 46.2 | 90.4 | 0 | v1, v2 |
| halden-trail-a99a66 | 47 | 11.9 | 39.3 | 0 | v1, v2 |
| contract-check-shop-319b61 | 3 | 31.9 | 33.6 | 1 | v1, v2 |
| halden-trail-ba4fe4 | 47 | 10.8 | 58.7 | 0 | v1, v2 |

## Accepted changes: time from change order to live
Source: `var/products/<pid>/changeover.jsonl`.

| Product | Change order | Received | Live (switched) | Seconds |
|---|---|---|---|---|
| contract-check-shop-319b61 | check-change-1 | 2026-12-16 17:15 UTC | 2026-12-16 17:15 UTC | 2 |
| contract-check-shop-rder-1 | check-change-1 | 2026-12-16 15:03 UTC | 2026-12-16 15:03 UTC | 4 |
| halden-trail-82372b | halden-change-1 | 2026-12-16 15:25 UTC | 2026-12-16 15:25 UTC | 2 |
| halden-trail-a99a66 | halden-change-1 | 2026-12-16 16:08 UTC | 2026-12-16 16:08 UTC | 3 |
| halden-trail-ba4fe4 | halden-change-1 | 2026-12-16 17:32 UTC | 2026-12-16 17:33 UTC | 66 |
| halden-trail-rder-1 | halden-change-1 | 2026-12-16 13:20 UTC | 2026-12-16 13:20 UTC | 4 |
