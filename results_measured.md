# Results (measured)

Written by `harness/records.py`. Each table names its source file.

## Time per build stage
Source: `ledger/<product>.jsonl` (one line per graph step).

| Stage | Runs | Median s | Max s |
|---|---|---|---|
| start | 4 | 0.0 | 0.0 |
| discover | 4 | 151.7 | 211.1 |
| mold | 4 | 15.3 | 37.3 |
| write_checks | 6 | 3.9 | 7.2 |
| implement | 11 | 75.7 | 1059.0 |
| gate | 11 | 0.8 | 1.5 |
| feedback | 7 | 0.0 | 0.0 |
| release | 4 | 19.9 | 46.1 |
| understand_change | 2 | 7.7 | 10.4 |

## Model calls by stage and model (all runs, tests included)
Source: `var/ledger/llm_calls.jsonl` (one line per attempt). Cost: Gemini and Groq ran on free tiers ($0). OpenRouter (Haiku 5.5, GPT-6 Luna) is paid: total spend $0.61 of the $3 credit, read from OpenRouter into `ledger/openrouter_usage.json` (per-call cost is not logged; tokens are).

| Stage | Model | Attempts | OK | Tokens in | Tokens out | Total s |
|---|---|---|---|---|---|---|
| app | gemini:gemini-3.1-flash-lite | 951 | 802 | 2218625 | 349551 | 4156 |
| app | openrouter:anthropic/claude-haiku-5.5 | 369 | 348 | 1809171 | 751387 | 3841 |
| discovery | groq:openai/gpt-oss-120b | 230 | 109 | 167285 | 54583 | 243 |
| discovery | gemini:gemini-3.1-flash-lite | 225 | 189 | 708894 | 77832 | 1312 |
| app | groq:openai/gpt-oss-20b | 137 | 47 | 34720 | 5672 | 68 |
| app | groq:openai/gpt-oss-120b | 117 | 14 | 25066 | 4957 | 60 |
| discovery | gemini:gemini-3.5-flash-lite | 88 | 55 | 62937 | 19979 | 326 |
| app | gemini:gemini-3.5-flash-lite | 56 | 52 | 31405 | 4752 | 266 |
| try_build | groq:qwen/qwen3.8-27b | 48 | 5 | 3007 | 9592 | 28 |
| discovery | openrouter:anthropic/claude-haiku-5.5 | 47 | 45 | 258345 | 102587 | 554 |
| discovery | groq:openai/gpt-oss-20b | 45 | 31 | 47246 | 21596 | 86 |
| change | gemini:gemini-3.1-flash-lite | 30 | 29 | 12947 | 3827 | 153 |
| try_build | groq2:qwen/qwen3.8-27b | 28 | 5 | 3058 | 9020 | 24 |
| try_build | groq3:qwen/qwen3.8-27b | 20 | 0 | 0 | 0 | 4 |
| try_build | groq4:qwen/qwen3.8-27b | 20 | 0 | 0 | 0 | 5 |
| try_build | groq5:qwen/qwen3.8-27b | 20 | 0 | 0 | 0 | 4 |
| try_build | groq6:qwen/qwen3.8-27b | 20 | 0 | 0 | 0 | 5 |
| try_build | groq:openai/gpt-oss-120b | 11 | 5 | 3180 | 20312 | 132 |
| examiner | groq:openai/gpt-oss-120b | 9 | 9 | 6815 | 25023 | 40 |
| model-speed-test | gemini:gemini-3.6-flash | 8 | 1 | 82 | 13 | 134 |
| discovery | groq2:openai/gpt-oss-120b | 8 | 0 | 0 | 0 | 2 |
| discovery | groq3:openai/gpt-oss-120b | 8 | 0 | 0 | 0 | 2 |
| discovery | groq4:openai/gpt-oss-120b | 8 | 0 | 0 | 0 | 2 |
| discovery | groq5:openai/gpt-oss-120b | 8 | 0 | 0 | 0 | 2 |
| try_build | gemini:gemini-3.1-flash-lite | 8 | 8 | 1428 | 2731 | 13 |
| discovery | groq:qwen/qwen3.8-27b | 7 | 4 | 18621 | 1270 | 7 |
| try_build | groq2:openai/gpt-oss-120b | 6 | 2 | 1272 | 9215 | 89 |
| selftest | groq:openai/gpt-oss-120b | 5 | 4 | 516 | 312 | 4 |
| model-speed-test | gemini:gemini-3.5-flash | 4 | 1 | 82 | 10 | 174 |
| try_build | groq3:openai/gpt-oss-120b | 4 | 0 | 0 | 0 | 88 |
| try_build | groq4:openai/gpt-oss-120b | 4 | 0 | 0 | 0 | 101 |
| try_build | groq5:openai/gpt-oss-120b | 4 | 1 | 636 | 7000 | 102 |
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
| try_build | groq6:openai/gpt-oss-120b | 2 | 0 | 0 | 0 | 54 |
| change | openrouter:anthropic/claude-haiku-5.5 | 2 | 2 | 2425 | 3699 | 22 |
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
| selftest-openrouter | openrouter:anthropic/claude-haiku-5.5 | 1 | 1 | 35 | 20 | 1 |
| app | openrouter:openai/gpt-6-luna | 1 | 1 | 3751 | 2123 | 14 |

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
| larkspur-pantry-cb7a18 | 303 | 11.6 | 55.0 | 4 | v1, v2 |
| larkspur-pantry-897da3 | 309 | 13.9 | 40.0 | 0 | v1, v2 |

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
| larkspur-pantry-897da3 | larkspur-change-1 | 2026-12-19 21:55 UTC | 2026-12-19 21:55 UTC | 17 |
| larkspur-pantry-cb7a18 | larkspur-change-1 | 2026-12-19 16:07 UTC | 2026-12-19 16:11 UTC | 254 |

## Each build stage, Larkspur runs

### larkspur-pantry-cb7a18

Sources: `ledger/larkspur-pantry-cb7a18.jsonl` (stages, seconds, outcome), `ledger/llm_calls.jsonl` (models and tokens, matched to a stage by time),
`ledger/openrouter_prices.json` (OpenRouter list prices; Gemini and Groq keys were free, $0 billed),
`ledger/runs/larkspur-pantry-cb7a18-pi.log` (Pi's rounds). Pi ran on a free Gemini key: billed $0; at list price its rounds cost $0.1553 in total (6 rounds: 29 s exit 0 $0.0194, 56 s exit 0 $0.0343, 70 s exit 0 $0.0377, 33 s exit 0 $0.0246, 45 s exit 0 $0.0213, 30 s exit 0 $0.0180).

| # | Order | Stage | Harness | Model | Outcome | Cost (billed) | Minutes |
|---|---|---|---|---|---|---|---|
| 1 | larkspur-order-1 | discover r0 | direct | gemini:gemini-3.1-flash-lite | not recorded (rebuilt line) | $0.0000 | 3.5 |
| 2 | larkspur-order-1 | mold r0 | direct | gemini:gemini-3.1-flash-lite, gemini:gemini-3.5-flash-lite, groq:openai/gpt-oss-120b | not recorded (rebuilt line) | $0.0000 | 0.1 |
| 3 | larkspur-order-1 | write_checks r0 | direct | gemini:gemini-3.5-flash-lite, groq:openai/gpt-oss-120b | not recorded (rebuilt line) | $0.0000 | 0.1 |
| 4 | larkspur-order-1 | implement r0 | pi | google/gemini-3.1-flash-lite-preview (Pi log) | not recorded (rebuilt line) | $0.0000 | 1.0 |
| 5 | larkspur-order-1 | gate r0 | direct | — | not recorded (rebuilt line) | $0.0000 | 0.0 |
| 7 | larkspur-order-1 | implement r1 | pi | google/gemini-3.1-flash-lite-preview (Pi log) | not recorded (rebuilt line) | $0.0000 | 1.3 |
| 8 | larkspur-order-1 | gate r1 | direct | — | not recorded (rebuilt line) | $0.0000 | 0.0 |
| 10 | larkspur-order-1 | implement r2 | pi | google/gemini-3.1-flash-lite-preview (Pi log) | not recorded (rebuilt line) | $0.0000 | 1.5 |
| 11 | larkspur-order-1 | gate r2 | direct | — | not recorded (rebuilt line) | $0.0000 | 0.0 |
| 12 | larkspur-order-1 | release r2 | direct | — | not recorded (rebuilt line) | $0.0000 | 0.8 |
| 13 | larkspur-change-1 | understand_change r0 | direct | gemini:gemini-3.1-flash-lite, groq:openai/gpt-oss-120b | not recorded (rebuilt line) | $0.0000 | 0.1 |
| 14 | larkspur-change-1 | write_checks r0 | direct | groq:openai/gpt-oss-120b | not recorded (rebuilt line) | $0.0000 | 0.1 |
| 15 | larkspur-change-1 | implement r0 | pi | google/gemini-3.1-flash-lite-preview (Pi log) | not recorded (rebuilt line) | $0.0000 | 1.5 |
| 16 | larkspur-change-1 | gate r0 | direct | — | not recorded (rebuilt line) | $0.0000 | 0.0 |
| 18 | larkspur-change-1 | implement r1 | pi | google/gemini-3.1-flash-lite-preview (Pi log) | not recorded (rebuilt line) | $0.0000 | 1.3 |
| 19 | larkspur-change-1 | gate r1 | direct | — | not recorded (rebuilt line) | $0.0000 | 0.0 |
| 21 | larkspur-change-1 | implement r2 | pi | google/gemini-3.1-flash-lite-preview (Pi log) | not recorded (rebuilt line) | $0.0000 | 1.1 |
| 22 | larkspur-change-1 | gate r2 | direct | — | not recorded (rebuilt line) | $0.0000 | 0.0 |
| 23 | larkspur-change-1 | release r2 | direct | — | not recorded (rebuilt line) | $0.0000 | 0.3 |
| — | all deliveries | serve (app decisions, 369 calls) | app | gemini:gemini-3.1-flash-lite | see deliveries/ | $0.0000 | — |
| | **All** | | | | | **$0.0000** | **12.8** |

### larkspur-pantry-897da3

Sources: `ledger/larkspur-pantry-897da3.jsonl` (stages, seconds, outcome), `ledger/llm_calls.jsonl` (models and tokens, matched to a stage by time),
`ledger/openrouter_prices.json` (OpenRouter list prices; Gemini and Groq keys were free, $0 billed),
`ledger/runs/larkspur-pantry-897da3-pi.log` (Pi's rounds). Pi ran on a free Gemini key: billed $0; at list price its rounds cost $0.1110 in total (5 rounds: 48 s exit 0 $0.0226, 930 s exit 124 $0.0204, 40 s exit 0 $0.0226, 52 s exit 0 $0.0309, 26 s exit 0 $0.0146).

| # | Order | Stage | Harness | Model | Outcome | Cost (billed) | Minutes |
|---|---|---|---|---|---|---|---|
| 2 | larkspur-order-1 | discover r0 | direct | openrouter:anthropic/claude-haiku-5.5 | 19 questions | $0.0094 | 2.0 |
| 3 | larkspur-order-1 | mold r0 | direct | groq:openai/gpt-oss-120b, openrouter:anthropic/claude-haiku-5.5 | 3 rules | $0.0029 | 0.4 |
| 4 | larkspur-order-1 | write_checks r0 | direct | groq:openai/gpt-oss-120b | 7 checks | $0.0000 | 0.0 |
| 5 | larkspur-order-1 | implement r0 | pi | google/gemini-3.1-flash-lite-preview | done | $0.0000 | 1.2 |
| 6 | larkspur-order-1 | gate r0 | direct | — | failed 3/7 | $0.0000 | 0.0 |
| 9 | larkspur-order-1 | discover r0 | direct | openrouter:anthropic/claude-haiku-5.5 | 50 questions | $0.0216 | 3.1 |
| 10 | larkspur-order-1 | mold r0 | direct | openrouter:anthropic/claude-haiku-5.5 | 0 rules | $0.0053 | 0.6 |
| 11 | larkspur-order-1 | write_checks r0 | direct | — | 7 checks | $0.0000 | 0.0 |
| 13 | larkspur-order-1 | discover r0 | direct | openrouter:anthropic/claude-haiku-5.5 | 50 questions | $0.0050 | 0.5 |
| 14 | larkspur-order-1 | mold r0 | direct | — | 20 rules (reused) | $0.0000 | 0.0 |
| 15 | larkspur-order-1 | write_checks r0 | direct | — | 7 checks | $0.0000 | 0.0 |
| 16 | larkspur-order-1 | implement r0 | pi | google/gemini-3.1-flash-lite-preview | done | $0.0000 | 17.6 |
| 17 | larkspur-order-1 | gate r0 | direct | — | failed 2/10 | $0.0000 | 0.0 |
| 19 | larkspur-order-1 | implement r1 | pi | google/gemini-3.1-flash-lite-preview | done | $0.0000 | 1.6 |
| 20 | larkspur-order-1 | gate r1 | direct | — | failed 2/10 | $0.0000 | 0.0 |
| 22 | larkspur-order-1 | implement r2 | pi | google/gemini-3.1-flash-lite-preview | done | $0.0000 | 1.2 |
| 23 | larkspur-order-1 | gate r2 | direct | — | fallback released | $0.0000 | 0.0 |
| 24 | larkspur-order-1 | release r2 | direct | — | done | $0.0000 | 0.1 |
| 26 | larkspur-change-1 | understand_change r0 | direct | groq:openai/gpt-oss-120b, openrouter:anthropic/claude-haiku-5.5 | done | $0.0011 | 0.2 |
| 27 | larkspur-change-1 | write_checks r0 | direct | groq:openai/gpt-oss-120b | 12 checks | $0.0000 | 0.1 |
| 28 | larkspur-change-1 | implement r0 | hand-written app | — | done | $0.0000 | 0.0 |
| 29 | larkspur-change-1 | gate r0 | direct | — | no checks (stand-in) | $0.0000 | 0.0 |
| 30 | larkspur-change-1 | release r0 | direct | — | done | $0.0000 | 0.4 |
| — | all deliveries | serve (app decisions, 348 calls) | app | openrouter:anthropic/claude-haiku-5.5, openrouter:openai/gpt-6-luna | see deliveries/ | $0.5351 | — |
| | **All** | | | | | **$0.5804** | **29.1** |
