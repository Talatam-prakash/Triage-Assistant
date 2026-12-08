# ORCA AI Layer

ORCA is a small, locally runnable case-triage prototype. Given a free-text case
note, it returns an urgency tier (`Low`, `Medium`, `High`, or `Critical`),
recommended next steps, flags, a confidence value, and whether a human must
review the case. The pipeline validates model-shaped JSON and applies safety
guardrails in code.

The current provider implementation is a seeded **fake LLM**. It simulates
provider errors, malformed replies, token usage, and costs; it does not call an
external model API. The project is intended for development and evaluation, not
as a substitute for caseworker judgment.

## Requirements and setup

- Python 3.12 or newer (the project declares `>=3.12`; `.python-version` is
  currently `3.12`).
- `pip` to install dependencies.

From the repository root:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

On Windows PowerShell, activate with `.venv\Scripts\Activate.ps1`.

`requirements.txt` lists PyYAML, Pydantic, and pytest; configuration loading
uses PyYAML and pytest runs the test suite. Run tests with:

```bash
python -m pytest
```

## Project structure

```text
.
├── app/
│   ├── config/       # YAML config loading and validation
│   ├── evaluation/   # Evaluation orchestration and metric calculations
│   ├── providers/    # Fake provider and retry/fallback client
│   ├── triage/       # Triage workflow, validation schemas, guardrails
│   └── utils/        # Audit log and token/cost tracking
├── data/             # Evaluation input cases
├── logs/             # Triage and per-evaluation audit trails
├── prompts/          # Prompt versions (v1 and v2)
├── reports/          # JSON evaluation reports
├── tests/            # Automated tests
├── main.py           # Minimal placeholder entry point; not the triage CLI
├── run_eval.py       # Evaluation command-line runner
└── run_triage.py     # Single-note or batch triage command-line runner
```

### File responsibilities

| File | Functionality |
|---|---|
| `run_triage.py` | Parses CLI options, loads config and notes, invokes triage, prints predictions/cost summary, and writes audit records. |
| `run_eval.py` | Parses evaluation options, runs cases across prompt versions and seeds, prints metrics/regression gates, and writes a JSON report. |
| `main.py` | Minimal greeting example; it does not run triage or evaluation. |
| `app/config/config_loader.py` | Loads and validates provider YAML settings; supplies defaults for seed and client settings. |
| `app/config/providers.yaml` | Default seed, simulated primary/fallback provider rates, costs, and retry/backoff settings. |
| `app/providers/fake_llm.py` | Deterministic fake provider with simulated transient errors, malformed output, heuristic tiers, and token counts. |
| `app/providers/llm_client.py` | Calls the primary provider, retries transient failures with backoff, then tries fallback; tracks successful provider usage. |
| `app/triage/assistant.py` | Loads a prompt, makes model calls, retries invalid output with a corrective prompt, applies fallback trust policy and guardrails, and records the result. |
| `app/triage/schemas.py` | Defines tiers, flags, result dataclasses, JSON output validation, and a human-review-required fail-safe result. |
| `app/triage/guardrails.py` | Detects disallowed language in next steps and enforces review for disallowed language and Critical urgency. |
| `app/triage/safety_net.py` | Applies the v2 code-side tier floor when configured note phrases match. |
| `app/evaluation/evaluator.py` | Loads and validates labeled evaluation cases, runs each prompt version for each seed, records case results, computes metrics, and compares versions. |
| `app/evaluation/metrics.py` | Calculates agreement, under/over-triage, critical-case, cost, reliability, confusion-matrix, mismatch, and regression-gate metrics. |
| `app/utils/audit.py` | Writes and reads one JSONL audit record per triage call. |
| `app/utils/cost_tracker.py` | Accounts for provider calls, tokens, and configured estimated cost. |
| `prompts/triage_v1.txt` | Original triage instructions and required JSON response shape. |
| `prompts/triage_v2.txt` | Revised cautious triage instructions, tier definitions, and required JSON response shape. |
| `data/eval_cases.json` | Default labeled evaluation set; each case has an ID, note, and gold tier. |
| `reports/eval_report.json` | Checked-in example/latest evaluation output by default, including settings, metrics, gates, and per-case results. |
| `logs/audit.jsonl` | Default append-only audit log for `run_triage.py`. |
| `logs/eval/` | Per-prompt-version, per-seed audit files produced by `run_eval.py`. |
| `tests/test_*.py` | Tests for triage, schemas/guardrails, provider client, fake provider, and audit logging. |
| `requirements.txt` | Python packages installed for the project and tests. |
| `pyproject.toml` | Project metadata and minimum Python version. |
| `pytest.ini` | Adds the repository root to the Python import path for pytest. |
| `.python-version` | Preferred local Python version. |
| `.gitignore` | Ignores Python caches, build artifacts, and virtual environments. |
| `design_decisions.md` | Design rationale and assumptions behind the prototype. |

## Provider configuration

The default values in `app/config/providers.yaml` are:

| Provider | `failure_rate` | `malformed_rate` | Input cost per 1M tokens | Output cost per 1M tokens |
|---|---:|---:|---:|---:|
| `orca-primary` | 0.15 | 0.05 | $3.00 | $15.00 |
| `orca-fallback` | 0.02 | 0.25 | $0.50 | $1.50 |

The client defaults to 3 primary attempts, 1 fallback attempt, a 0.1-second
base backoff, and a 2.0 backoff multiplier. The fallback fake provider uses
`seed + 1`; the primary uses the configured or command-line seed.

## Run triage

Run commands from the repository root after activating the virtual environment.
`--note` and `--cases` are mutually exclusive; one is required.

### One note

```bash
python run_triage.py --note "Client missed two check-ins and has not been seen for five days."
```

The output is a JSON triage record followed by a cost/reliability summary. The
case ID defaults to `adhoc-1`; set it explicitly with `--case-id`:

```bash
python run_triage.py \
  --note "Routine follow-up completed; no immediate concerns." \
  --case-id CASE-101 \
  --prompt-version v2
```

### A JSON file of cases

```bash
python run_triage.py --cases data/eval_cases.json
```

Batch input must be a JSON list. Each item needs `case_id` (or `id`) and `note`
(or `case_note`); `gold_tier` is not required for triage. The command prints a
row per case.

### Useful options

```text
--prompt-version v1|v2       Prompt file to load (default: v1)
--seed INTEGER               Override the configured fake-provider seed
--max-primary-attempts INT   Override primary retry attempts; 1 makes fallback
                             usage more likely for exercising that path
--config PATH                Use a different provider YAML config
--audit-path PATH            Write audit JSONL to this path
--verbose                    Show retry/fallback log messages
--case-id ID                 Set the ID for a single --note (default: adhoc-1)
```

For example, to try the fallback path and keep the audit separate:

```bash
python run_triage.py \
  --note "Client reports immediate danger." \
  --prompt-version v2 \
  --seed 7 \
  --max-primary-attempts 1 \
  --audit-path logs/manual-trial.jsonl \
  --verbose
```

Reducing the primary-attempt limit increases the chance of fallback use; the
simulated provider is seeded and fallback invocation is still determined by
the configured failure behavior. Fallback-served results require human review.

## Run evaluation

Run the default evaluation:

```bash
python run_eval.py
```

By default, this evaluates `data/eval_cases.json` using prompt versions `v1`
and `v2`, seed `42`, and the configured client retry settings. The first
version in `--versions` is the baseline for regression gates.

```text
--cases PATH                  Evaluation JSON input (default: data/eval_cases.json)
--versions v1,v2              Comma-separated prompt versions (default: v1,v2)
--seeds 42,43,44               Comma-separated integer seeds (default: 42)
--max-primary-attempts INT     Override primary retry attempts
--config PATH                  Use a different provider YAML config
--report PATH                  Output JSON path (default: reports/eval_report.json)
```

Examples:

```bash
# Single-seed evaluation (42 is also the default)
python run_eval.py --seeds 42

# Pool multiple seeds and exercise fallback with one primary attempt
python run_eval.py \
  --seeds 42,43,44,45,46 \
  --max-primary-attempts 1 \
  --report reports/fallback_eval.json

# Evaluate a different labeled JSON dataset
python run_eval.py --cases data/my_cases.json
```

The evaluation input is a JSON list. Every item must include a case ID
(`case_id` or `id`), note (`case_note` or `note`), and `gold_tier` matching one
of `Low`, `Medium`, `High`, or `Critical`.

The command prints metrics and the regression gate to the terminal, then writes
the detailed JSON report. It computes tier accuracy; under- and over-triage
rates (any prediction below or above the gold tier); Critical false-negative
rate and review coverage; weighted cost per case; provider cost per case and
tokens; fallback use and savings; reliability counts; confusion matrices; and
disagreements. Weighted cost is an assumption: 1 per tier step over-triaged,
3 per tier step under-triaged, plus 10 for a missed Critical. The regression
gate is a hard NO-GO for any increase in Critical false negatives, or an
accuracy drop greater than five percentage points; otherwise it returns GO.

## Retry and fail-safe behavior

There are two separate retry loops. `app/providers/llm_client.py` retries
transient `LLMError`s with backoff, then tries the fallback provider. The
client returns an `ok=False` result if both providers are exhausted rather
than raising for that failure path. `app/triage/assistant.py` separately
retries invalid content using a corrective prompt: at most 2 corrective
retries (3 content-generation attempts total). Each attempt goes through the
client and can independently include transient-error retries and fallback. If
providers are exhausted or the content is still invalid, triage returns a
High-tier record with `needs_review` and
`triage_failed`, confidence 0.0, and human review required. It never returns
Low as a fail-safe.

## Guardrails

The code always forces human review for a Critical-tier record. If
disallowed-language terms are found in recommended next steps, those steps
pass through unchanged; `needs_review` and `guardrail_flagged` are added and
human review is forced. A result ultimately served by the fallback always
requires human review and carries `served_by_fallback`. For prompt version v2,
the code-side safety net can raise a tier to its rule's minimum tier; it never
lowers a tier.

## Where outputs are written

- **Triage result:** printed to the terminal.
- **Triage audit trail:** `logs/audit.jsonl` by default, or the path passed to
  `--audit-path`. It appends one JSON object per case. Fields include the case
  and prompt version (`case_id`, `prompt_version`), every raw attempt
  (`raw_outputs`), final validated output (`validated_output`), outcome and
  failure reason (`outcome`, `fail_reason`), retry status (`retry_happened`),
  guardrail status/reasons/matches (`guardrail_intervened`,
  `guardrail_reasons`, `guardrail_matches`), provider/fallback details
  (`served_by`, `fallback_used`), call/error counts (`provider_calls`,
  `transient_errors`), token counts (`input_tokens`, `output_tokens`),
  `cost_usd`, and `timestamp`.
- **Evaluation report:** `reports/eval_report.json` by default, or the path
  passed to `--report`. It contains run settings, metrics and per-case
  predictions/results for each version, and regression gate outcomes.
- **Evaluation audit trails:** `logs/eval/audit_<version>_seed<seed>.jsonl`,
  one file for each version/seed pair. Each evaluation run replaces the
  matching audit file with fresh records.

The checked-in `reports/eval_report.json` is a prior pooled run, not a guarantee
of the next run's values: 10 cases over seeds 42–141 (1,000 results per
version), with `max_primary_attempts` set to 1. In that report, v1 accuracy is
50% and v2 is 70%; both have 0/200 Critical false negatives, and the
`v1->v2` gate is `GO`. Under-/over-triage is 20%/30% for v1 and 0%/30% for
v2; weighted cost per case is 1.202 and 0.302, respectively. Average cost per
case is $0.000423908 for v1 and $0.0005985205 for v2. Each version has 2
fail-safes and 82 cases with corrective retries; fallback was involved in 151
cases and served the final result in 117 cases (11.7%). The recorded fallback
savings are $0.057571 for v1 and $0.0815135 for v2. The two fail-safes per
version were provider-exhaustion failures in this run; the report settings
show `max_primary_attempts: 1`. Rerunning evaluation rewrites that report by
default. Each completed evaluation also replaces matching
`logs/eval/audit_*.jsonl` files.

## Triage flow

```mermaid
flowchart TD
    A[Case note and case ID] --> B[Load v1 or v2 prompt]
    B --> C[Primary provider]
    C -->|Transient error: retry with backoff| C
    C -->|Primary exhausted| D[Fallback provider]
    C -->|Response received| E[Validate JSON and fields]
    D -->|Response received| E
    D -->|Fallback exhausted| F[Fail-safe: High, human review]
    E -->|Invalid: corrective prompt, up to retry limit| C
    E -->|Still invalid| F
    E -->|Valid| G[Apply fallback trust policy]
    G --> H[Apply content and Critical guardrails]
    H --> I[Final triage record]
    I --> J[Append audit record and report usage/cost]
    F --> J
```

Provider errors are retried by the client; invalid model-shaped content is
corrected by the triage assistant. If no valid response can be produced, the
fail-safe result is `High` and requires human review—it is not treated as a
low-risk result. A Critical result also always requires human review.

## Honest limitations

The fake LLM does not use prompt text to choose its output; it chooses a tier
from simple case-note keyword rules. Consequently, v1/v2 differences in this
evaluation come from the v2 code-side safety net, not a prompt-following
improvement. That safety net was selected after reading these evaluation notes,
so its gain is in-sample. The 200 gold-Critical results per version are only
two distinct Critical notes repeated across seeds. The disallowed-language
guardrail did not fire in the evaluation; it is covered by unit tests. The
checked-in pooled run's fail-safes came from provider exhaustion with
`--max-primary-attempts 1`, not from invalid-content retries.

## Assumptions

- The flag vocabulary is defined in `app/triage/schemas.py`; model output is
  validated against it, while code adds flags such as `triage_failed`,
  `guardrail_flagged`, and `served_by_fallback`.
- A fail-safe uses the High tier and requires human review because the schema
  has no unknown tier.
- The prompt template does not embed the case note; it is passed separately to
  the provider.
- Failed `LLMError` calls return no token usage and therefore incur no
  token-based cost in the cost tracker.
