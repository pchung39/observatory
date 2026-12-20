# Milestone 3 · Model selection

Status: done 2026-12-20 · SPEC §11, milestone 3

**Done when** given a workload and constraints, Observatory proposes three pinned,
probed candidates with sourced reasons, or explains the shortfall.

## Principles

- **A candidate is an endpoint, not a model:** model × host × precision × service tier.
  The same model on two hosts can differ in precision (fp8 vs bf16), features, limits and
  price. The first live run was silently split across two hosts.
- **Every fact has a provenance:** `fetched` (an API, with URL and time), `verified` (a
  person, with who and when), or `measured` (our probe or run, with its id). Measured beats
  verified beats fetched.
- **No blended score.** Three picks, each a stated hypothesis, from different families.
- **Quality evidence is labelled by source.** Your own results first. Then independent
  scores (Artificial Analysis indices, as published through OpenRouter's model list). Then
  self-reported model-card scores. Size and recency are a last-resort proxy, labelled as such.

## Sources (public, no key, nothing of the user's sent)

| Source | Gives |
| --- | --- |
| OpenRouter `/api/v1/models` | open-weight flag, Hugging Face id, context, modalities, reasoning (mandatory or optional), expiry, knowledge cutoff, Artificial Analysis indices |
| OpenRouter `/api/v1/models/{id}/endpoints` | per host: precision, service tier, price, context, max output, supported parameters (structured outputs, tools), status, uptime, latency, throughput |
| Hugging Face `/api/models/{id}` | license, exact parameter count, base model, gated |

## Tasks

| # | Task | Test proves |
| --- | --- | --- |
| 1 | Catalog contracts: Fact provenance, Model, Endpoint, License rule, Overrides | Strict validation; every fact needs a source and a date |
| 2 | Source parsers: OpenRouter models and endpoints, Hugging Face model → catalog entries; variants (`:batch`, `:tee`, `:free`) grouped under their model | Recorded API responses parse; nothing is invented when a field is missing |
| 3 | `observatory catalog sync`: fetch, build a snapshot, show a diff, write only on approval | Mocked HTTP; the diff names added, removed and changed facts |
| 4 | Licenses table and hand overrides, merged with measured facts by precedence | Measured beats verified beats fetched; unknown licenses are flagged |
| 5 | Workload profile from confirmed cases: input p95, output cap, required features, current cost per call and per month, critical errors, prior findings | Computed from the support-logs cases |
| 6 | Eligibility filter on endpoints, with one reason per exclusion; constraints in workloads.yaml | Each rule excludes exactly what it should, with its reason |
| 7 | Picks: cheapest viable, best evidence per dollar, strongest under the ceiling; diversity; targeting from prior findings; the case for each | Deterministic picks on a fixed snapshot; shortfall explained |
| 8 | Pinning: deployments pinned to one host and precision, no fallbacks; report flags served mismatches | The request body carries the pin; a mismatch is reported |
| 9 | Probes: strict JSON, tools, a near-longest input, served host and precision; failures rule out | Mocked HTTP; a failed probe gives Rule out with the reason |
| 10 | `observatory candidates` (and `--add` after confirmation) | CLI output on a fixed snapshot |
| 11 | Live: sync, pick, probe, and screen three against Claude Sonnet 5.5 | The milestone's done-when |

Live run (2026-12-20): sync, then three picks (DeepSeek V4.1 Flash 1214 on Pareto
Inference, Mistral Small 3.2 on DeepInfra, Ling 3.0 Flash on Ant Digital, all fp8), all
three probes passed, then a screen against Claude Sonnet 5.5 for $0.0093. Every candidate
call was served by its pinned host with no reasoning tokens. Schema-enforced JSON took
Mistral from 0/9 to 8/9. All four scored 8/9 with different misses.

Notes from building it:
- Model-card scores are almost never machine-readable on Hugging Face, so the
  self-reported tier is usually empty. The Artificial Analysis intelligence index covers
  about 36 of 152 open-weight models; for the rest, size is the labelled proxy.
- Pins use OpenRouter's documented `provider.order` with the endpoint tag,
  `allow_fallbacks: false`, `quantizations` and `require_parameters`. Reasoning is turned
  off with `reasoning.effort: "none"`. Strict JSON uses a copy of the case schema with
  closed objects.
- The licenses table is not yet reviewed by a person: picks say so as a risk.

Decisions: OpenRouter is the only host route for now, and the contracts allow more.
Freshness: endpoint facts older than 7 days, or prices older than 30, warn before
selection. Defaults for support-logs: licenses that allow commercial use, any region,
precision fp8 or better, standard tier, up to $1 per million output tokens.
