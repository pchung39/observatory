# Review and screen

Goal: a development screen the developer approved, run by the engine, explained in plain
words. Screening ranks candidates and finds failures. It does not decide a switch: that needs
verification on the holdout, which comes later.

**Approval rule.** Every command that reaches the network runs only after the developer has
seen what it will send and said yes in this conversation. Ask once per command; an earlier yes
does not cover a new plan. With `--json` the engine never asks, so a command that sends data
needs `--yes`, which you add only after that yes. Never raise a budget yourself.

## 1. Ready?

Run `observatory check --json`. Go on only when the workload is ready to screen apart from
candidates. Otherwise present what is missing and stop.

## 2. Candidates

1. `observatory candidates --workload WORKLOAD --json` needs a catalog snapshot. If it says
   there is none, ask before running `observatory catalog sync`: it downloads the public model
   catalog and sends nothing about the app.
2. Present the engine's three picks (strongest, best value, cheapest). For each one: the model,
   its host, the price and monthly cost against the current model, the hypothesis, the
   reasons, the evidence with its tier (`own` results, `independent` benchmarks,
   `self_reported`, `proxy`), and the risks. Then say what was excluded, by rule, in one line.
   Do not add models of your own, rank them differently or predict their results.
3. Ask to add them. Say what `--add` writes: one pinned deployment per pick in
   `.observatory/deployments.yaml`, and, when the picks send schema-enforced JSON and the
   current model does not, the same setting for the current model so the comparison is fair.
   After a yes: `observatory candidates --workload WORKLOAD --add --yes`.
4. Ask the developer to make sure the API key variable each deployment names is set in the
   shell that runs Observatory. Do not read or print it.

## 3. Probe

A probe sends the two shortest-and-longest dev cases to each new deployment, to check that the
pinned host serves it with the pinned settings. It costs cents.

1. `observatory probe --workload WORKLOAD --deployment ID ... --budget-usd 0.05 --dry-run
   --json`
2. Show the destinations, the number of requests, the worst-case cost and the cap. Ask.
3. After a yes, run the command the dry run lists under `next` (it ends in `--yes`), with
   `--json`.
4. Report each verdict. A deployment marked `rule_out` stays in the file but is ruled out of
   later reports, with the reason; say why in the engine's words.

## 4. Plan the screen

`observatory plan --workload WORKLOAD --split dev --budget-usd CAP --json`, with the cap the
developer gave. Use the dev split only: never plan, run or read holdout cases while screening.

Present the plan before anything is sent:

> **Screen plan** for `WORKLOAD`: N dev cases × M models = R requests.
>
> | Model | Sent to | Requests | Typical | Worst case |
> | --- | --- | --- | --- | --- |
>
> **Total:** typical $X, worst case $Y, cap $CAP. The engine stops at the cap.
>
> **What leaves this machine:** each case's prompt, to the hosts above, including the full
> contents of these files: ... Here is one payload, shortened: ...
>
> **Warnings:** the plan's warnings, if any.
>
> Shall I run this plan?

Show `sample_payload` as it is: a shortened preview, with no keys or headers. If the developer
wants changes (fewer models, a lower cap), make a new plan and present it again.

## 5. Run

After a yes: `observatory run --plan PATH --yes --json`. If it reports `paused_budget` or
`interrupted`, say how many requests were sent, and ask before `observatory resume`.

## 6. Explain

From the run's JSON, for each candidate:

- **Bottom line:** the engine's `takeaway`, in its words.
- **Against the current model:** fixed, broken, net, and any critical failures by case id.
- **What went wrong:** the failure categories with one or two case details each. A
  `format_only` count means the model had the right value in the wrong format.
- **Next tests:** the engine's suggestions, as options, not conclusions.

Then the `evidence_limits`, word for word: the dev split ranks and finds failures; it does not
justify a switch. Point to `run.raw` for every request and response. Do not pick a winner,
change a status, or explain a failure beyond what the cases show.
