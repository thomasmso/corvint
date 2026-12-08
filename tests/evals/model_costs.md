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

## Planned runs

Not run yet. Export the tasks first (`uv run python -m tests.harbor_eval export --suite <suite>
--out harbor-tasks/<suite>`), then per suite:

```bash
# 1. gpt-5-nano, the weakest model (about $0.24 for both suites)
PYTHONPATH=. uv run --group harbor harbor run -p harbor-tasks/real-world \
  -a tests.harbor_eval.agent:CorvintAgent --ak auditor=platform -m openai/gpt-5-nano -k 3 -n 4

# 2. Later: gpt-6.2-astra, the newest flagship (about $30 for both suites, likely more)
PYTHONPATH=. uv run --group harbor harbor run -p harbor-tasks/real-world \
  -a tests.harbor_eval.agent:CorvintAgent --ak auditor=platform -m openai/gpt-6.2-astra -k 3 -n 4
```

Repeat with `-p harbor-tasks/fixtures`, and with `--ak auditor=consolidated` to compare auditors.
