# Configure the project

Goal: valid `.observatory/` files that the engine accepts, with only the business facts the
developer must supply. Validate them with `observatory check`.

## 1. Ask only what the repo cannot answer

Send one short message with a sensible default for each question, and ask only the ones that
matter for this workload:

- **The current model in production**, when the code reads it from the environment or a
  setting. Its provider, endpoint and price (with where the price comes from).
- **Mistakes that must never happen** (critical errors), proposed from the profile.
- **The bar a switch must clear**: minimum pass rate, how much worse than the current model is
  tolerable, the critical-failure limit, and what must improve (cost, latency or quality) by
  how much. Agree it before any holdout result is seen; never adjust it after.
- **Traffic**, if known (calls per day), allowed providers and data-handling limits, and the
  spending cap per run.

## 2. Draft the files, then ask before writing

Write only under `.observatory/` in the repo, and only after the developer has seen what you
will write (the files, or a short summary of each) and said yes.

**`workloads.yaml`**

```yaml
version: 1
workloads:
  - id: workload-name             # the inventory's suggested name
    description: One sentence on what the call does.
    task_type: extraction          # classification, extraction, retrieval_qa or agentic
    sources: [path/to/file:line]
    request:
      system: >-
        The system prompt, copied exactly from the code.
      user: "The user message, with {placeholders} that match the cases' input names"
    required: {json_output: true}  # when the code parses JSON
    critical_errors: [an_error_category]
    traffic: {calls_per_day: 1000}
    acceptance:                    # only once the developer has agreed it
      min_quality: 0.95
      max_loss: 0.02
      max_critical_rate: 0.05
      goal: cost
      min_improvement: 0.2
```

Copy the prompt faithfully. If the code builds it from parts, reproduce the result and cite
each part. If the call passes a JSON schema, put it in `request.response_format`.

**`deployments.yaml`**: the current model only. Candidates come later, from
`observatory candidates`, with the developer's approval.

```yaml
version: 1
deployments:
  - id: current
    name: The model's display name
    role: incumbent
    provider: anthropic            # anthropic, or openai_compat for OpenAI-style APIs
    model: the-model-id
    base_url: https://api.anthropic.com   # OpenAI-style: the URL ending in /v1
    api_key_env: ENV_VAR_NAME              # the variable's name; never a key
    price: {input_per_mtok: 0.0, output_per_mtok: 0.0, source: "where it came from",
            as_of: 2026-01-01}
```

Never write a key, token or other secret into any file.

**`cases/WORKLOAD.yaml`**: see `evidence.md`.

## 3. Validate

Run `observatory check --json`. Fix every error in the files you wrote. Then present each
workload's readiness in plain words: what is ready, what is missing, and the next steps the
check lists. Steps marked for the developer (confirming cases) are theirs to run.
When it is ready to screen apart from candidates, go on to `screen.md`.
