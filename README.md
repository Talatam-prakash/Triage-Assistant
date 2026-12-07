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

The runtime dependencies are PyYAML (configuration loading) and Pydantic
(declared project requirement); pytest is used for the test suite. Run tests
with:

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
# Compare prompt v2 against v1 over several deterministic seeds
python run_eval.py --versions v1,v2 --seeds 42,43,44,45,46

# Exercise fallback more often and save to a separate report file
python run_eval.py \
  --seeds 42,43 \
  --max-primary-attempts 1 \
  --report reports/fallback_eval.json

# Evaluate a different labeled JSON dataset
python run_eval.py --cases data/my_cases.json
```

The evaluation input is a JSON list. Every item must include a case ID
(`case_id` or `id`), note (`case_note` or `note`), and `gold_tier` matching one
of `Low`, `Medium`, `High`, or `Critical`.

The command prints metrics and the regression gate to the terminal, then writes
the detailed JSON report. Metrics include tier agreement, under/over-triage,
critical false negatives and review coverage, weighted cost, estimated provider
cost/tokens, reliability counts, confusion matrices, and disagreements. The
regression gate returns `NO-GO` if Critical false negatives rise or accuracy
drops by more than five percentage points.

## Where outputs are written

- **Triage result:** printed to the terminal.
- **Triage audit trail:** `logs/audit.jsonl` by default, or the path passed to
  `--audit-path`. It appends one JSON object per case, including validated
  output, raw attempts, retries, guardrail results, provider, tokens, and
  estimated cost.
- **Evaluation report:** `reports/eval_report.json` by default, or the path
  passed to `--report`. It contains run settings, metrics and per-case
  predictions/results for each version, and regression gate outcomes.
- **Evaluation audit trails:** `logs/eval/audit_<version>_seed<seed>.jsonl`,
  one file for each version/seed pair. Each evaluation run replaces the
  matching audit file with fresh records.

The checked-in `reports/eval_report.json` is a prior example, not a guarantee of
the next run's values. With the current sample report, both versions show 50%
agreement, 0% critical false-negative rate, and the `v1->v2` gate is `GO`.
Rerunning evaluation rewrites that report by default. Each completed evaluation
also replaces matching `logs/eval/audit_*.jsonl` files.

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
