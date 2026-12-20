# Milestone 5 · Recommendation

Status: done 2026-12-20 (live verify: insufficient evidence, leaning keep Claude Sonnet 5.5) · SPEC §7 and §11, milestone 5. Milestone 4 (investigations)
moves to just before the pilots; finalists here are deployments as they are, and the
finalist contract leaves room for an investigation variant later.

**Done when** a finalist and the current model run on the untouched holdout, and the
report gives one of four dispositions with intervals, cost per successful task and the
conditions that would change it. The golden runs produce all four, including an apparent
winner rejected for weak evidence.

## Principles

- **The bar comes first.** Acceptance criteria live in `workloads.yaml` and are frozen into
  the verify plan. `verify` refuses to run without them. Changing them afterwards makes a
  new plan; the report shows which criteria it judged against.
- **Three answers per requirement, not two:** *meets* (the whole interval is inside the
  limit), *fails* (the whole interval is outside it), *uncertain* (the interval crosses
  it). Uncertain is never rounded to a pass.
- **No blended score.** Each requirement is reported on its own; fixed rules turn them into
  a disposition.
- **Honest intervals at small sizes.** The quality difference uses the wider of two 95%
  intervals: a grouped bootstrap (related cases resampled together, as SPEC asks) and
  Newcombe's paired score interval, which stays honest when there are few disagreements.
  Absolute quality uses the Wilson interval. A critical rate with zero failures still gets
  an exact upper bound (8 clean cases: up to 31%).
- **Deterministic.** Seeded resampling; the same runs always give the same report.
- **The holdout is spent once.** If a finalist's settings changed after an earlier holdout
  run of the same workload, the holdout may have influenced the change: the disposition
  cannot be a pilot, and the report asks for a fresh holdout.

## Acceptance criteria (example: the SPEC's own numbers)

```yaml
acceptance:
  min_quality: 0.95        # pass rate on the holdout
  max_loss: 0.02           # at most 2 points worse than the current model
  max_critical_rate: 0.05  # critical failures: none seen, and the upper bound under 5%
  max_p95_ms: 3000         # client total time, sequential calls
  goal: cost               # cost | latency | quality: what a switch must improve
  min_improvement: 0.20    # by at least 20%
hybrid:                    # optional routing rules, declared before verify
  - name: payments-to-open
    send_to: cand-b
    when: {service: [payments, checkout]}   # request inputs only; never tags or answers
```

## Dispositions (first rule wins)

| Disposition | Rule |
| --- | --- |
| Insufficient evidence | A data gate fails: unpriced, too many infrastructure errors, unstable repeats, or a spent holdout |
| Pilot open weights | A finalist meets every requirement and the goal |
| Pilot a hybrid | A declared routing rule meets every requirement and the goal |
| Insufficient evidence | Nothing fails outright but something is uncertain; says how many cases would settle it |
| Keep the current model | Every finalist and rule fails a requirement or the goal |

The report names the best tested deployment, the runner-up, each rejection reason, and
what would change the answer.

## Tasks

| # | Task | Test proves |
| --- | --- | --- |
| 1 | This plan | — |
| 2 | Acceptance and hybrid contracts in `workloads.yaml` | Strict validation; a routing rule may use only request inputs |
| 3 | Statistics: Wilson, Newcombe paired, grouped bootstrap, exact binomial bound, cases needed | Published reference values; seeded and deterministic |
| 4 | Measures per deployment: quality, paired difference, critical bound, cost per successful task (retries and failed attempts included), p95 latency, error rate | Computed from scripted runs |
| 5 | `observatory verify --run SCREEN --finalist X`: holdout plan with the current model, criteria frozen, holdout hygiene | Refuses without criteria; a changed finalist after a holdout run is flagged |
| 6 | Hybrid simulation from the same holdout results | Routed results equal the chosen side per case |
| 7 | Disposition engine: requirement states, rules, best and runner-up, what would change it | One test per rule |
| 8 | Recommendation report, plain and pretty, linking workload, settings, cases, grader and prices | Golden output |
| 9 | Golden scenarios on a larger synthetic project: all four dispositions, including a winner rejected for weak evidence | End to end in CI |
| 10 | Picks: skip a screened model only for a critical error or a loss to the current model | A tie no longer removes a model |
| 11 | Live: verify a finalist against Claude Sonnet 5.5 on the holdout (about 16 calls) | The done-when, live |
