# Model costs (2026-12-08)

Estimated cost of one audit and of a full Harbor comparison run (76 tasks: 50 fixtures and 26
real-world, three trials each = 228 audits) per OpenAI model. Prices are from LiteLLM's model
table (`litellm.model_cost`, litellm 1.112.3, pinned in `uv.lock`), the same table the Harbor agent
uses to record `cost_usd`; models are the ones `GET /v1/models` listed for our key on 2026-12-08.

The estimate uses the tokens of one measured audit (`spd_android_max_clean`, `platform` auditor,
`gpt-5.6-luna`): 40,144 input tokens of which 29,730 cached, and 919 output tokens. Stronger
models often take more turns and spend more on reasoning (billed as output), so treat the larger
numbers as lower bounds; each Harbor trial records its actual tokens and `cost_usd`.

| Model | Released | Role | Input / output per M tokens | Per audit | 228 audits |
| --- | --- | --- | --- | --- | --- |
| `gpt-5-nano` | 2025-08 | weakest small reasoning model | $0.05 / $0.40 | $0.0010 | $0.24 |
| `gpt-4o-mini` | 2024-07 | weakest overall, no reasoning | $0.15 / $0.60 | $0.0043 | $0.99 |
| `gpt-6-luna` | 2026-09 | newest small model | $0.10 / $0.50 | $0.0018 | $0.41 |
| `gpt-5.6-luna` | 2026-06 | current default (openai-agents) | $0.20 / $1.20 | $0.0038 | $0.86 |
| `gpt-6.2-sol` | 2026-11 | newest mid-tier model | $2.00 / $10.00 | $0.0330 | $7.52 |
| `gpt-6.2-astra` | 2026-10 | newest flagship | $8.00 / $40.00 | $0.1320 | $30.09 |

`gpt-4o-mini` has not been tried with the auditor's forced first tool call and structured output;
run one task on it before a full run.

## Measured runs

Real-world suite only (26 Android tasks, three trials each = 78 audits), `platform` auditor,
`-n 6`. Tokens are means per audit.

| Model | Date | Input (cached) / output tokens | Per audit (estimate) | 78 audits | Wall time | Passed | Reward | Job |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `gpt-5-nano` | 2026-12-08 | 172,185 (158,989) / 12,801 | $0.0066 ($0.0010) | $0.51 | 23 min | 0.282 | 0.391 | `android-platform-gpt-5-nano` |
| `gpt-6.2-astra` | 2026-12-08 | 48,144 (22,447) / 1,466 | $0.2732 ($0.1320) | $21.31 | 16 min | 0.244 | 0.575 | `android-platform-gpt-6.2-astra` |

Both overran the estimate: nano took many more turns (one trial hit the 30-turn limit), and astra
read more and cached less. Astra missed no expected finding; 56 of its 77 false positives are the
fork's sample AdMob app ID (`ca-app-pub-3940256099942544~3347511713`), which is real but unlisted
in every case.

## Commands

Export the tasks first (`uv run python -m tests.harbor_eval export --suite <suite>
--out harbor-tasks/<suite>`), then per suite and model:

```bash
PYTHONPATH=. uv run --group harbor harbor run -p harbor-tasks/real-world \
  -a tests.harbor_eval.agent:CorvintAgent --ak auditor=platform -m openai/gpt-5-nano -k 3 -n 6 \
  --job-name android-platform-gpt-5-nano
```

Not run yet: `-p harbor-tasks/fixtures`, other models, and `--ak auditor=consolidated` to compare
auditors.
